"""川越市の町字別の世帯数・男女別人口と、町字別・年齢別人口のダウンロード。

埼玉県オープンデータポータルサイトにある川越市のリソース（公共データ利用規約第1.0版。PDL1.0）を取り込む。
市の公式サイトのファイルは、二次利用が認められていないので取得しない。

- 「町字別・男女別人口と世帯数（平成N年1月1日現在）」（CSV）: 町の行が地区ごとに並び、その後ろに地区の合計の行、
  最後に市の合計の行がある。合計の後ろに、複数の地区にまたがる町を市全体で足した行（再掲）がある時点がある。
- 「町字別・男女別人口、世帯数」（XLSX）: 上と同じ形の月ごとのシート（「R8.1」は 2026 年 1 月 1 日）。
- 「町字別・年齢別人口（平成N年1月1日現在）」（CSV）: 町ごとに 0〜99 歳・100 歳以上・合計の 102 行。
- 「地域・年齢別人口（令和N年1月1日現在）」（CSV。自治体標準オープンデータ）: 町ごとに 1 行で、世帯数と
  5 歳階級（85 歳以上まで）の男女別人口がある。地区と市の合計の行は無く、性別不詳の人は含まない。

取り込む時点は、各年の 1 月 1 日と最新の時点だけ。公開した時点の値と行が後から変わらないように、1 月 1 日の時点の
原典は年で決める: 2024 年までは町字別の CSV、2025 年からは自治体標準の CSV。月ごとの XLSX は、1 月以外の月の
シートが最新の時点になるときにだけ使う（points）。型変換は dbt 側で行う。
"""

import csv
import http.client
import io
import json
import logging
import re
import ssl
import time
import unicodedata
from datetime import UTC, date, datetime
from html import unescape
from pathlib import Path
from urllib.parse import urlsplit
from urllib.request import Request, urlopen

logger = logging.getLogger(__name__)

USER_AGENT = "dataset-municipalities"

SITE = "https://opendata.pref.saitama.lg.jp"
TERMS_URL = SITE + "/pages/terms"
# 川越市の「人口・世帯」のデータセットの一覧
LIST_URL = SITE + "/datasets?organization_id=26&group=gr_0200"
LICENSE = "PDL1.0(公共データ利用規約第1.0版)"
TERMS_SENTENCES = ("公共データ利用規約(第1.0版)", "(PDL1.0)が適用されています")
# ダウンロードの転送先（ポータルのファイル置き場）
STORAGE_HOST = re.compile(r"saitama-data[0-9]*\.s3\.ap-northeast-1\.amazonaws\.com")

YEARLY_DATASET = re.compile(r"【川越市】住民基本台帳人口(?:平成|令和)(?:元|\d+)年1月1日現在")
MONTHLY_DATASET = "【川越市】人口統計"
STANDARD_DATASET = "【川越市】地域・年齢別人口"

# 1 月 1 日の時点を、町字別の CSV ではなく自治体標準の CSV から作る最初の年
STANDARD_FROM = 2025

CITY_CODE = "11201"
CITY_NAME = "川越市"

REQUEST_INTERVAL = 1.0
RETRIES = 4

ROW_CITY = "市"
ROW_DISTRICT = "地区"
ROW_TOWN = "町丁"
AGE_TOTAL = "総数"

SINGLE_AGES: list[tuple[str, int, int | None]] = [(f"{a}歳", a, a) for a in range(100)] + [
    ("100歳以上", 100, None)
]
AGE_BANDS: list[tuple[str, int, int | None]] = [(f"{a}-{a + 4}歳", a, a + 4) for a in range(0, 85, 5)] + [
    ("85歳以上", 85, None)
]

VALUE_KEYS = ("household_total", "population_total", "population_male", "population_female")

# 町字別・年齢別人口で、同じ町のブロックが 2 つ以上ある時点 -> 町の名前とブロックの数。原典のまま別の行にする。
# この表と違うときは止まる
AGE_DUPLICATE_TOWNS: dict[date, dict[str, int]] = {
    date(2013, 1, 1): {"大字下松原": 2, "大字的場": 3},
    date(2014, 1, 1): {"大字下松原": 2, "大字的場": 3},
}

_SOURCE_FILENAME = "source.ndjson"
_OUTPUT_FILENAME = "town_population.ndjson"
_AGE_OUTPUT_FILENAME = "town_population_by_age.ndjson"


# ---- 値の読み取り ----


def _compact(value) -> str:
    """全角を半角にそろえ（NFKC）、空白をすべて除く。"""
    return re.sub(r"\s+", "", unicodedata.normalize("NFKC", "" if value is None else str(value)))


def _name(value) -> str:
    """町・地区の名前。脚注の印（「※」「※4」「④」）と空白を除き、数字を半角にそろえる。"""
    name = _compact(re.sub(r"※[0-9０-９]*|[①-⑳]", "", str(value)))
    if not name or any(unicodedata.category(c) in ("Co", "Cn", "Cc", "Cf") for c in name):
        raise ValueError(f"名前が読めません: {value!r}")
    return name


def _number(value, where: str) -> int:
    if isinstance(value, int) and not isinstance(value, bool) and value >= 0:
        return value
    text = _compact(value).replace(",", "")
    if not re.fullmatch(r"\d+", text):
        raise ValueError(f"{where}: 数値として読めないセルです: {value!r}")
    return int(text)


def _era_date(text: str) -> date | None:
    """「平成28年1月1日」の日付。"""
    match = re.search(r"(令和|平成)(元|\d+)年(\d{1,2})月(\d{1,2})日", _compact(text))
    if not match:
        return None
    era, year, month, day = match.groups()
    return date({"令和": 2018, "平成": 1988}[era] + (1 if year == "元" else int(year)), int(month), int(day))


def _key(name: str) -> str:
    """突き合わせ用の名前。年齢別と世帯数の表で「ヶ」と「ケ」が違う町がある。"""
    return name.replace("ヶ", "ケ")


# ---- 世帯数・男女別人口（町字別の CSV・XLSX） ----


def _values(row: list, where: str) -> dict[str, int]:
    values = {key: _number(row[i], where) for i, key in enumerate(VALUE_KEYS, 1)}
    if values["population_male"] + values["population_female"] > values["population_total"]:
        raise ValueError(f"{where}: 男 + 女が人口より多いです: {row[:5]!r}")
    return values


def _sum(rows: list[dict]) -> dict[str, int]:
    return {key: sum(row[key] for row in rows) for key in VALUE_KEYS}


def _record(as_of: date, row_order: int, row_type: str, name: str, url: str, values: dict) -> dict:
    return {
        "year": str(as_of.year),
        "as_of_date": as_of.isoformat(),
        "row_order": row_order,
        "city_code": CITY_CODE,
        "city_and_county": CITY_NAME,
        "row_type": row_type,
        "street_address": name,
        **{key: str(value) for key, value in values.items()},
        "source_url": url,
    }


def parse_district_table(as_of: date, url: str, rows: list[list]) -> list[dict]:
    """町字別の表の 1 時点。市、地区、その地区の町の順に返す。地区の合計は町の和と、市の合計は地区の和と一致すること。"""
    where = f"{url} {as_of}"
    rows = [list(row) + [None] * 5 for row in rows]
    header = [_compact(cell) for cell in rows[0][:5]]
    if header[0] not in ("地区名", "町字名") or not all(
        cell.startswith(word) for cell, word in zip(header[1:], ("世帯数", "人口", "男", "女"))
    ):
        raise ValueError(f"{where}: 見出しが想定と違います: {header}")
    districts: list[tuple[str, dict, list[tuple[str, dict]]]] = []
    towns: list[tuple[str, dict]] = []
    city: dict | None = None
    repeated: dict[str, dict] = {}
    repeated_section = False
    for index, row in enumerate(rows[1:], 2):
        spot = f"{where} {index}行目"
        label = _compact(row[0])
        if all(_compact(cell) == "" for cell in row):
            continue
        blank = all(_compact(cell) == "" for cell in row[1:])
        if city is not None:
            if blank and "再掲" in label:
                repeated_section = True
                continue
            if label in ("町字名", "地区名"):
                continue
            repeated_section = True
            name = _name(re.sub(r"[（(]※合計[）)]$", "", str(row[0])))
            if name in repeated:
                raise ValueError(f"{spot}: 再掲の町が 2 回あります: {name}")
            repeated[name] = _values(row, spot)
        elif blank and re.fullmatch(r"\[.+\]", label):
            continue
        elif label == "合計":
            if towns:
                raise ValueError(f"{spot}: 地区の合計の行がないまま市の合計になりました")
            city = _values(row, spot)
            if city != _sum([values for _, values, _ in districts]):
                raise ValueError(f"{spot}: 市の合計が地区の和と違います")
        elif label.endswith("計"):
            values = _values(row, spot)
            if not towns or values != _sum([v for _, v in towns]):
                raise ValueError(f"{spot}: 地区の合計が町の和と違います: {label}")
            districts.append((_name(label[:-1]), values, towns))
            towns = []
        else:
            towns.append((_name(row[0]), _values(row, spot)))
    if city is None:
        raise ValueError(f"{where}: 市の合計の行がありません")

    by_name: dict[str, list[dict]] = {}
    for district, _, members in districts:
        names = [name for name, _ in members]
        if len(names) != len(set(names)):
            raise ValueError(f"{where}: 地区 {district} に同じ名前の町があります")
        for name, values in members:
            by_name.setdefault(name, []).append(values)
    if repeated_section:
        split = {name: _sum(v) for name, v in by_name.items() if len(v) > 1}
        if repeated != split:
            differ = sorted(n for n in set(repeated) | set(split) if repeated.get(n) != split.get(n))
            raise ValueError(f"{where}: 再掲の行が地区ごとの行の和と違います: {differ}")

    records = [_record(as_of, 1, ROW_CITY, "", url, city)]
    for district, values, members in districts:
        records.append(_record(as_of, len(records) + 1, ROW_DISTRICT, district, url, values))
        for name, town in members:
            records.append(_record(as_of, len(records) + 1, ROW_TOWN, name, url, town))
    return records


# ---- 年齢別人口 ----


def _age_record(base: dict, group: str, age_from: int | None, age_to: int | None, cells: tuple) -> dict:
    total, male, female = cells
    return {
        **base,
        "age_group": group,
        "age_from": "" if age_from is None else str(age_from),
        "age_to": "" if age_to is None else str(age_to),
        "population_total": str(total),
        "population_male": str(male),
        "population_female": str(female),
    }


def parse_single_ages(as_of: date, url: str, rows: list[list]) -> list[dict]:
    """町字別・年齢別の CSV。町のブロックごとに、総数と 0〜99 歳・100 歳以上の行を返す。"""
    where = f"{url} {as_of}"
    if [_compact(c) for c in rows[0][:5]] != ["町字名", "年齢", "人口", "男", "女"]:
        raise ValueError(f"{where}: 見出しが想定と違います: {rows[0]!r}")
    body = [row for row in rows[1:] if any(_compact(cell) for cell in row)]
    labels = [str(a) for a in range(100)] + ["100以上", "合計"]
    if len(body) % len(labels):
        raise ValueError(f"{where}: 町のブロックが {len(labels)} 行ずつではありません: {len(body)} 行")
    records: list[dict] = []
    names: list[str] = []
    for start in range(0, len(body), len(labels)):
        block = body[start : start + len(labels)]
        name = _name(block[0][0])
        spot = f"{where} {name}"
        cells = []
        for row, label in zip(block, labels):
            if _name(row[0]) != name or _compact(row[1]) != label:
                raise ValueError(f"{spot}: 年齢の行の並びが想定と違います: {row!r}")
            values = tuple(_number(row[i], spot) for i in (2, 3, 4))
            if values[0] != values[1] + values[2]:
                raise ValueError(f"{spot}: 男 + 女が人口と違います: {row!r}")
            cells.append(values)
        total = cells.pop()
        if total != tuple(sum(c[i] for c in cells) for i in range(3)):
            raise ValueError(f"{spot}: 年齢の和が合計の行と違います")
        names.append(name)
        base = _record(as_of, len(names), ROW_TOWN, name, url, {})
        records.append(_age_record(base, AGE_TOTAL, None, None, total))
        records += [_age_record(base, *age, values) for age, values in zip(SINGLE_AGES, cells)]
    duplicated = {name: names.count(name) for name in names if names.count(name) > 1}
    if duplicated != AGE_DUPLICATE_TOWNS.get(as_of, {}):
        raise ValueError(f"{where}: 同じ町のブロックが AGE_DUPLICATE_TOWNS と違います: {duplicated}")
    return records


def parse_standard(as_of: date, url: str, rows: list[list]) -> tuple[list[dict], list[dict]]:
    """自治体標準の「地域・年齢別人口」の CSV。(町の世帯数・人口の行, 町の年齢別の行)。"""
    where = f"{url} {as_of}"
    header = [_compact(cell) for cell in rows[0]]
    bands = [(f"{g}の男性", f"{g}の女性") for g, _, _ in AGE_BANDS]
    wanted = ["調査年月日", "地域名", "総人口", "男性", "女性", "世帯数", "備考", *[c for pair in bands for c in pair]]
    missing = [c for c in wanted if header.count(c) != 1]
    age_columns = [c for c in header if re.search(r"歳.*の(男性|女性)$", c)]
    if missing or len(age_columns) != 2 * len(bands):
        raise ValueError(f"{where}: 見出しが想定と違います: {missing or age_columns}")
    column = {name: header.index(name) for name in wanted}
    population: list[dict] = []
    ages: list[dict] = []
    names: set[str] = set()
    for row in rows[1:]:
        if not any(_compact(cell) for cell in row):
            continue
        name = _name(row[column["地域名"]])
        spot = f"{where} {name}"
        if name in names:
            raise ValueError(f"{spot}: 同じ町の行が 2 つあります")
        names.add(name)
        if _compact(row[column["調査年月日"]]) != as_of.isoformat():
            raise ValueError(f"{spot}: 調査年月日が時点と違います: {row[column['調査年月日']]!r}")
        if _compact(row[column["備考"]]):
            raise ValueError(f"{spot}: 備考があります: {row[column['備考']]!r}")
        household, total, male, female = (_number(row[column[c]], spot) for c in ("世帯数", "総人口", "男性", "女性"))
        cells = []
        for male_column, female_column in bands:
            m, f = _number(row[column[male_column]], spot), _number(row[column[female_column]], spot)
            cells.append((m + f, m, f))
        if (total, male, female) != tuple(sum(c[i] for c in cells) for i in range(3)) or total != male + female:
            raise ValueError(f"{spot}: 年齢階級の和が総人口・男性・女性と違います")
        values = dict(zip(VALUE_KEYS, (household, total, male, female)))
        population.append(_record(as_of, len(names), ROW_TOWN, name, url, values))
        base = _record(as_of, len(names), ROW_TOWN, name, url, {})
        ages.append(_age_record(base, AGE_TOTAL, None, None, (total, male, female)))
        ages += [_age_record(base, *age, c) for age, c in zip(AGE_BANDS, cells)]
    if not names:
        raise ValueError(f"{where}: 行がありません")
    return population, ages


def cross_check(age_rows: list[dict], population_rows: list[dict]) -> None:
    """同じ時点の年齢別人口の町ごとの総数が、世帯数・人口の表の町ごとの人口と一致すること（地区に分かれる町は足す）。
    年齢別にない町は人口が 0。"""

    def by_town(rows: list[dict]) -> dict[str, list[int]]:
        found: dict[str, list[int]] = {}
        for row in rows:
            if row["row_type"] != ROW_TOWN or row.get("age_group", AGE_TOTAL) != AGE_TOTAL:
                continue
            values = [int(row[k]) for k in ("population_total", "population_male", "population_female")]
            old = found.get(_key(row["street_address"]), [0, 0, 0])
            found[_key(row["street_address"])] = [a + b for a, b in zip(old, values)]
        return found

    ages, towns = by_town(age_rows), by_town(population_rows)
    differ = sorted(
        name
        for name in set(ages) | set(towns)
        if name not in towns or ages.get(name, [0, 0, 0]) != towns[name]
    )
    if differ:
        raise ValueError(f"{age_rows[0]['as_of_date']}: 年齢別人口と世帯数・人口が町ごとに合いません: {differ[:10]}")


# ---- ポータルのページ ----


def _text(html: str) -> str:
    return _compact(unescape(re.sub(r"<[^>]+>", "", html)))


def check_terms(html: str) -> None:
    missing = [s for s in TERMS_SENTENCES if _compact(s) not in _text(html)]
    if missing:
        raise RuntimeError(f"{TERMS_URL}: 利用規約に想定した文がありません: {missing}")


def check_license(html: str, url: str) -> None:
    """リソースのページの「ライセンス」の欄が PDL1.0 であること。"""
    found = re.findall(r"<th[^>]*>\s*ライセンス\s*</th>\s*<td[^>]*>(.*?)</td>", html, re.S)
    if len(found) != 1 or _text(found[0]) != _compact(LICENSE):
        raise RuntimeError(f"{url}: ライセンスが {LICENSE} ではありません: {[_text(f) for f in found]}")


def links(html: str, kind: str) -> list[tuple[int, str]]:
    """一覧のページの (ID, 題名)。kind は datasets か resources。"""
    pattern = rf'<a href="{re.escape(SITE)}/{kind}/(\d+)"[^>]*>(.*?)</a>'
    found = []
    for number, inner in re.findall(pattern, html, re.S):
        title = re.search(r"<dt[^>]*>(.*?)</dt>", inner, re.S)
        if title:
            found.append((int(number), _text(title.group(1))))
    return found


def listing(resources: dict[str, list[tuple[int, str]]]) -> dict[str, dict[date, int] | int]:
    """データセットの題名 -> (リソース ID, 題名) の一覧から、取り込むファイルを種類ごとに分ける。
    pop・age・standard は時点 -> リソース ID、monthly は月ごとのシートを持つ XLSX のリソース ID。"""
    files: dict[str, dict[date, int]] = {"pop": {}, "age": {}, "standard": {}}
    corrected: set[date] = set()
    monthly: list[int] = []

    def put(kind: str, as_of: date | None, number: int, title: str) -> None:
        if as_of is None:
            raise RuntimeError(f"日付が読めません: {title!r}")
        if as_of in files[kind]:
            raise RuntimeError(f"{as_of}: 同じ時点のファイルが 2 つあります: {files[kind][as_of]} {number}")
        files[kind][as_of] = number

    for dataset, items in resources.items():
        for number, title in items:
            if dataset == MONTHLY_DATASET:
                if "町字別・男女別人口" in title:
                    monthly.append(number)
                continue
            if "Shift_JIS" in title:
                continue
            if dataset == STANDARD_DATASET:
                match = re.search(r"地域・年齢別人口\((.+?)(?:現在|時点)\)UTF-8$", title)
                if not match:
                    raise RuntimeError(f"想定しない名前のリソースがあります: {title!r}")
                put("standard", _era_date(match.group(1)), number, title)
                continue
            match = re.search(r"町字別・(男女別人口と世帯数|年齢別人口)\((.+?)現在\)UTF-8$", title)
            if not match:
                continue
            kind = "pop" if match.group(1).startswith("男女") else "age"
            as_of = _era_date(match.group(2))
            # 訂正版があるときは訂正版だけを使う
            if "訂正版" in title:
                corrected.add(as_of)
                files[kind].pop(as_of, None)
            elif kind == "age" and as_of in corrected:
                continue
            put(kind, as_of, number, title)
    if len(monthly) != 1:
        raise RuntimeError(f"{MONTHLY_DATASET}: 町字別の XLSX が 1 つではありません: {monthly}")
    return {**files, "monthly": monthly[0]}


def sheet_date(title: str) -> date:
    """月ごとのシートの名前（「R8.1」）の日付（その月の 1 日）。"""
    match = re.fullmatch(r"R(\d+)\.(\d{1,2})", _compact(title))
    if not match:
        raise ValueError(f"シートの名前が想定と違います: {title!r}")
    return date(2018 + int(match.group(1)), int(match.group(2)), 1)


def points(yearly, standard, months=()) -> dict[date, str]:
    """取り込む時点 -> 原典（yearly: 町字別の CSV、standard: 自治体標準の CSV、monthly: 月ごとの XLSX）。

    1 月 1 日の時点は、2024 年までは yearly、2025 年からは standard だけから作る。monthly は、1 月以外の月のうち
    最新のシートが、どの 1 月 1 日の時点よりも新しいときに、その 1 時点だけを使う。1 月のシートは使わないので、
    XLSX の最新が 1 月のシートで、その年の standard がまだ無いときは、最新の時点は前の年の 1 月 1 日になる。"""
    wrong = sorted(d for d in [*yearly, *standard] if (d.month, d.day) != (1, 1))
    if wrong:
        raise ValueError(f"1 月 1 日ではない時点のファイルがあります: {wrong}")
    selected = {d: "yearly" for d in yearly if d.year < STANDARD_FROM}
    selected |= {d: "standard" for d in standard if d.year >= STANDARD_FROM}
    latest = max((d for d in months if d.month != 1), default=None)
    if latest and latest > max(selected):
        selected[latest] = "monthly"
    return dict(sorted(selected.items()))


# ---- 取得 ----

_next_request = 0.0


def _context() -> ssl.SSLContext | None:
    try:
        import certifi
    except ImportError:
        return None
    return ssl.create_default_context(cafile=certifi.where())


def _get(url: str) -> bytes:
    """URL の中身。リクエストの間隔を空け、失敗は取り直す。Content-Length より短ければ失敗にする。"""
    global _next_request
    shown = url.split("?")[0]
    for attempt in range(RETRIES):
        time.sleep(max(0.0, _next_request - time.monotonic()))
        _next_request = time.monotonic() + REQUEST_INTERVAL
        try:
            with urlopen(Request(url, headers={"User-Agent": USER_AGENT}), timeout=120, context=_context()) as resp:
                body = resp.read()
                length = resp.headers.get("Content-Length")
            if length is not None and len(body) != int(length):
                raise OSError(f"途中で切れています（{len(body)} / {length} バイト）")
            return body
        except (OSError, http.client.HTTPException) as error:
            if attempt == RETRIES - 1:
                raise OSError(f"{shown}: 取得できません: {error}") from error
            logger.warning(f"  retry {shown}: {error}")
            time.sleep(2 * (attempt + 1))
    raise AssertionError("unreachable")


def _page(url: str) -> str:
    return _get(url).decode("utf-8")


def redirect_target(body: bytes) -> str | None:
    """ダウンロードの URL が、ファイルではなく転送のページを返すときの転送先。ポータルのファイル置き場だけを許す。"""
    match = re.search(rb"""<meta http-equiv="refresh" content="0;url='([^']+)'""", body[:20000])
    if not match:
        return None
    url = unescape(match.group(1).decode("ascii"))
    parts = urlsplit(url)
    if parts.scheme != "https" or not STORAGE_HOST.fullmatch(parts.netloc):
        raise RuntimeError(f"想定しない転送先です: {parts.scheme}://{parts.netloc}")
    return url


def _download(number: int) -> bytes:
    url = f"{SITE}/resource_download/{number}"
    body = _get(url)
    target = redirect_target(body)
    if target:
        body = _get(target)
    if body.lstrip().startswith(b"<"):
        raise OSError(f"{url}: ファイルではなく HTML が返りました")
    return body


def _paged(url: str, kind: str) -> list[tuple[int, str]]:
    """一覧のページを、次のページまで読む。"""
    first = _page(url)
    path = url.removeprefix(SITE).split("?")[0]
    pages = [int(n) for n in re.findall(rf'{re.escape(path)}\?(?:[^"]*&(?:amp;)?)?page=(\d+)', first)]
    found = links(first, kind)
    for number in range(2, max(pages, default=1) + 1):
        found += links(_page(f"{url}{'&' if '?' in url else '?'}page={number}"), kind)
    return list(dict.fromkeys(found))


def _resources() -> tuple[dict[str, list[tuple[int, str]]], dict[int, str]]:
    """データセットの題名 -> リソースの一覧と、リソース ID -> データセットのページ。"""
    datasets = _paged(LIST_URL, "datasets")
    wanted = [
        (number, title)
        for number, title in datasets
        if title in (MONTHLY_DATASET, STANDARD_DATASET) or YEARLY_DATASET.fullmatch(title)
    ]
    titles = [title for _, title in wanted]
    if MONTHLY_DATASET not in titles or STANDARD_DATASET not in titles or len(titles) != len(set(titles)):
        raise RuntimeError(f"{LIST_URL}: データセットがそろいません: {titles}")
    resources: dict[str, list[tuple[int, str]]] = {}
    pages: dict[int, str] = {}
    for number, title in wanted:
        url = f"{SITE}/datasets/{number}"
        resources[title] = _paged(url, "resources")
        pages.update({resource: url for resource, _ in resources[title]})
    return resources, pages


def _sheets(data: bytes) -> dict[date, list[list]]:
    import openpyxl

    book = openpyxl.load_workbook(io.BytesIO(data), read_only=True, data_only=True)
    try:
        return {sheet_date(s.title): [list(row) for row in s.iter_rows(values_only=True)] for s in book.worksheets}
    finally:
        book.close()


def _csv_rows(data: bytes) -> list[list]:
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = data.decode("cp932")
    # ファイルの終わりの印（0x1A）を除く
    return list(csv.reader(io.StringIO(text.replace("\x1a", ""))))


def _write(path: Path, rows: list[dict]) -> None:
    with path.open("w", encoding="utf-8") as out:
        for row in rows:
            out.write(json.dumps(row, ensure_ascii=False) + "\n")


def download_town_population(dest_dir: str) -> None:
    """各時点のファイルを取得し、標準キーに正規化した NDJSON を出力する。取り込んだファイルは source.ndjson に記録する。"""
    dest = Path(dest_dir)
    dest.mkdir(parents=True, exist_ok=True)

    check_terms(_page(TERMS_URL))
    resources, pages = _resources()
    files = listing(resources)
    downloaded: dict[int, bytes] = {}

    def fetch(number: int) -> tuple[str, bytes]:
        url = f"{SITE}/resources/{number}"
        if number not in downloaded:
            check_license(_page(url), url)
            downloaded[number] = _download(number)
        return f"{SITE}/resource_download/{number}", downloaded[number]

    monthly_url, workbook = fetch(files["monthly"])
    sheets = _sheets(workbook)
    population_points = points(files["pop"], files["standard"], sheets)
    age_points = points(files["age"], files["standard"])
    population: list[dict] = []
    ages: list[dict] = []
    entries: list[dict] = []
    fetched_at = datetime.now(UTC).isoformat()

    def source(kind: str, as_of: date, number: int, count: int) -> None:
        entries.append(
            {
                "kind": kind,
                "as_of_date": as_of.isoformat(),
                "page": pages[number],
                "url": f"{SITE}/resource_download/{number}",
                "fetched_at": fetched_at,
                "status": "downloaded",
                "row_count": count,
            }
        )

    by_date: dict[date, list[dict]] = {}
    for as_of, origin in population_points.items():
        if origin == "yearly":
            number = files["pop"][as_of]
            url, data = fetch(number)
            rows = parse_district_table(as_of, url, _csv_rows(data))
        elif origin == "monthly":
            number = files["monthly"]
            rows = parse_district_table(as_of, monthly_url, sheets[as_of])
        else:
            number = files["standard"][as_of]
            url, data = fetch(number)
            rows, _ = parse_standard(as_of, url, _csv_rows(data))
        by_date[as_of] = rows
        population += rows
        source("population", as_of, number, len(rows))
        logger.info(f"  {as_of}: population {len(rows)} rows ({origin})")

    for as_of, origin in age_points.items():
        number = files["standard" if origin == "standard" else "age"][as_of]
        url, data = fetch(number)
        if origin == "standard":
            _, rows = parse_standard(as_of, url, _csv_rows(data))
        else:
            rows = parse_single_ages(as_of, url, _csv_rows(data))
        if as_of in by_date:
            cross_check(rows, by_date[as_of])
        ages += rows
        source("age", as_of, number, len(rows))
        logger.info(f"  {as_of}: age {len(rows)} rows ({origin})")

    _write(dest / _OUTPUT_FILENAME, population)
    _write(dest / _AGE_OUTPUT_FILENAME, ages)
    _write(dest / _SOURCE_FILENAME, entries)
    logger.info(f"  town_population: {len(population)} rows / {len(population_points)} points")
    logger.info(f"  town_population_by_age: {len(ages)} rows / {len(age_points)} points")
