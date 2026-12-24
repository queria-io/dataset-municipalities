"""越谷市の町丁別の世帯数・男女別人口と、町丁別・年齢別人口のダウンロード。

埼玉県オープンデータポータルサイトにある越谷市のリソース（公共データ利用規約第1.0版。PDL1.0）を取り込む。

- 「越谷市統計年報」の《2.人口》（XLSX。年版ごと）: 「町（丁）字別人口・世帯数」の表に、1 月 1 日時点の世帯数と
  男女別人口がある。印刷の 1 ページが左右 2 段で、ページごとに左の段、右の段の順に読む。地区の行の後ろにその地区の
  町丁の行が並び、市の総数の行は表の最初か最後にある。
- 「地域・年齢別人口」（CSV。自治体標準オープンデータ。月ごと）: 町丁ごとに 1 行で、世帯数と 5 歳階級
  （85 歳以上まで）の男女別人口がある。後ろに地区の合計の行と総数の行がある。町丁がどの地区かの列は無いので、
  最新の年版の統計年報の区分と地区の名前を当て、地区の合計の行と一致することを確かめる。年版に無い町丁は、
  地区の合計の残りから地区が 1 つに決まるときだけ、その地区に置く。

世帯数と人口の 1 月 1 日の時点は、2025 年までは統計年報、2026 年からは自治体標準の CSV から作る。
ほかに、自治体標準の CSV の最新の月を取り込む。年齢別人口は、自治体標準の CSV の、各年の 1 月 1 日に最も近い月と
最新の月から作り、同じ時点の世帯数と人口があれば町丁ごとに一致することを確かめる。型変換は dbt 側で行う。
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
# 越谷市のデータセットの一覧
LIST_URL = SITE + "/datasets?organization_id=43"
LICENSE = "PDL1.0(公共データ利用規約第1.0版)"
TERMS_SENTENCES = ("公共データ利用規約(第1.0版)", "(PDL1.0)が適用されています")
# ダウンロードの転送先（ポータルのファイル置き場）
STORAGE_HOST = re.compile(r"saitama-data[0-9]*\.s3\.ap-northeast-1\.amazonaws\.com")

ANNUAL_DATASET = re.compile(r"【越谷市】越谷市統計年報.+(?:年版|年度)")
ANNUAL_RESOURCE = re.compile(r"2\.人口》?$")
STANDARD_DATASET = "【越谷市】地域・年齢別人口"
STANDARD_RESOURCE = re.compile(r"(\d{4})年(\d{1,2})月(\d{1,2})日")

# 1 月 1 日の世帯数と人口を、統計年報ではなく自治体標準の CSV から作る最初の年
STANDARD_FROM = 2026

CITY_CODE = "11222"
CITY_NAME = "越谷市"

REQUEST_INTERVAL = 1.0
RETRIES = 4

ROW_CITY = "市"
ROW_DISTRICT = "地区"
ROW_TOWN = "町丁"
AGE_TOTAL = "総数"

AGE_BANDS: list[tuple[str, int, int | None]] = [(f"{a}-{a + 4}歳", a, a + 4) for a in range(0, 85, 5)] + [
    ("85歳以上", 85, None)
]

VALUE_KEYS = ("household_total", "population_total", "population_male", "population_female")
# 自治体標準の CSV の古い形の列の名前 -> いまの名前
OLD_HEADERS = {"85歳の男性以上": "85歳以上の男性", "85歳の女性以上": "85歳以上の女性"}
# 統計年報の 1 段の見出し
ANNUAL_HEADER = ["町(丁)字名", "世帯数", "男", "女", "計"]
# 表の中の、町丁ではない文字（次のページへの案内、出典、注）
NOTE = re.compile(r"\(?次ページ|\(?注|資料")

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


def _era_date(value) -> date | None:
    """日付のセル。日付型か、「令和8年1月1日」の文字列。"""
    if isinstance(value, datetime):
        return value.date()
    match = re.fullmatch(r"(令和|平成)(元|\d+)年(\d{1,2})月(\d{1,2})日", _compact(value))
    if not match:
        return None
    era, year, month, day = match.groups()
    return date({"令和": 2018, "平成": 1988}[era] + (1 if year == "元" else int(year)), int(month), int(day))


def _key(name: str) -> str:
    """突き合わせ用の名前。表によって「ヶ」と「ケ」が違う。"""
    return name.replace("ヶ", "ケ")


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


def _district_records(as_of: date, url: str, city: dict, districts: list) -> list[dict]:
    """(地区の名前, 値, [(町丁の名前, 値)]) の一覧を、市、地区、その地区の町丁の順の行にする。
    地区の合計は町丁の和と、市の総数は地区の和と一致すること。同じ町丁が 2 回あれば止まる。"""
    where = f"{url} {as_of}"
    records = [_record(as_of, 1, ROW_CITY, "", url, city)]
    names: set[str] = set()
    for district, values, members in districts:
        if not members or values != _sum([town for _, town in members]):
            raise ValueError(f"{where}: 地区の合計が町丁の和と違います: {district}")
        records.append(_record(as_of, len(records) + 1, ROW_DISTRICT, district, url, values))
        for name, town in members:
            if _key(name) in names:
                raise ValueError(f"{where}: 同じ町丁の行が 2 つあります: {name}")
            names.add(_key(name))
            records.append(_record(as_of, len(records) + 1, ROW_TOWN, name, url, town))
    if city != _sum([values for _, values, _ in districts]):
        raise ValueError(f"{where}: 市の総数が地区の和と違います")
    return records


# ---- 統計年報 ----


def annual_table(sheets: dict[str, list[list]]) -> list[list]:
    """年版の XLSX のシートから、「町(丁)字別人口・世帯数」の表を 1 つだけ選ぶ。"""
    found = [
        rows
        for title, rows in sheets.items()
        if _compact(title) != "目次" and any("町(丁)字別人口・世帯数" in _compact(c) for row in rows[:5] for c in row)
    ]
    if len(found) != 1:
        raise ValueError(f"町(丁)字別人口・世帯数のシートが 1 つではありません: {list(sheets)}")
    return found[0]


def parse_annual(url: str, rows: list[list]) -> tuple[date, list[dict]]:
    """統計年報の 1 つの表。(時点, 市・地区・町丁の行)。"""
    rows = [list(row) + [None] * 10 for row in rows]
    pages: list[list[list]] = []
    dates: set[date] = set()
    for row in rows:
        if _compact(row[0]) == ANNUAL_HEADER[0]:
            header = [_compact(cell) for cell in row[:10]]
            if header != ANNUAL_HEADER * 2:
                raise ValueError(f"{url}: 見出しが想定と違います: {header}")
            pages.append([])
        elif pages:
            pages[-1].append(row)
        else:
            dates |= {d for d in map(_era_date, row) if d}
    if len(dates) != 1 or not pages:
        raise ValueError(f"{url}: 表の時点か見出しがありません: {sorted(dates)}")
    as_of = dates.pop()
    where = f"{url} {as_of}"

    city: dict | None = None
    districts: list[tuple[str, dict, list[tuple[str, dict]]]] = []
    for cells in [row[start : start + 5] for page in pages for start in (0, 5) for row in page]:
        label = _compact(cells[0])
        rest = [_compact(cell) for cell in cells[1:] if _compact(cell)]
        if label == "":
            # 空の行と、段の下の端に書く次のページへの案内と出典
            if all(NOTE.match(cell) for cell in rest):
                continue
            raise ValueError(f"{where}: 町丁の名前の無い行に値があります: {cells!r}")
        if not rest:
            # 注。それ以外の値の無い行は、町丁の値の欠けとして止まる
            if NOTE.match(label) or "「" in label:
                continue
            raise ValueError(f"{where}: 値の無い行があります: {cells[0]!r}")
        values = dict(zip(VALUE_KEYS, (_number(cells[i], f"{where} {label}") for i in (1, 4, 2, 3))))
        if values["population_male"] + values["population_female"] != values["population_total"]:
            raise ValueError(f"{where} {label}: 男 + 女が人口と違います")
        district = re.fullmatch(r"\((.+地区)\)", label)
        if label == "総数":
            if city is not None:
                raise ValueError(f"{where}: 総数の行が 2 つあります")
            city = values
        elif district:
            districts.append((_name(district.group(1)), values, []))
        elif not districts:
            raise ValueError(f"{where}: 地区の行より前に町丁の行があります: {label}")
        else:
            districts[-1][2].append((_name(cells[0]), values))
    if city is None:
        raise ValueError(f"{where}: 総数の行がありません")
    return as_of, _district_records(as_of, url, city, districts)


def districts_of(records: list[dict]) -> dict[str, str]:
    """町丁の名前 -> 地区の名前（直前の地区の行）。"""
    found: dict[str, str] = {}
    district = ""
    for row in records:
        if row["row_type"] == ROW_DISTRICT:
            district = row["street_address"]
        elif row["row_type"] == ROW_TOWN:
            found[_key(row["street_address"])] = district
    return found


# ---- 自治体標準の CSV ----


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


def _day(value) -> date | None:
    """「2018-01-01」「2018/1/1」の日付。"""
    match = re.fullmatch(r"(\d{4})([-/])(\d{1,2})\2(\d{1,2})", _compact(value))
    return date(int(match[1]), int(match[3]), int(match[4])) if match else None


def parse_standard(as_of: date, url: str, rows: list[list]) -> tuple[dict, list[tuple[str, dict]], list, list[dict]]:
    """自治体標準の「地域・年齢別人口」の CSV。
    (総数の値, [(地区の名前, 値)], [(町丁の名前, 値)], 町丁の年齢別の行)。"""
    where = f"{url} {as_of}"
    header = [OLD_HEADERS.get(_compact(cell), _compact(cell)) for cell in rows[0]]
    bands = [(f"{g}の男性", f"{g}の女性") for g, _, _ in AGE_BANDS]
    wanted = ["地域コード", "調査年月日", "地域名", "総人口", "男性", "女性", "世帯数", "備考", *[c for p in bands for c in p]]
    missing = [c for c in wanted if header.count(c) != 1]
    age_columns = [c for c in header if re.search(r"歳.*の(男性|女性)$", c)]
    if missing or len(age_columns) != 2 * len(bands):
        raise ValueError(f"{where}: 見出しが想定と違います: {missing or age_columns}")
    column = {name: header.index(name) for name in wanted}
    city: dict | None = None
    districts: list[tuple[str, dict]] = []
    towns: list[tuple[str, dict]] = []
    ages: list[dict] = []
    names: set[str] = set()
    for row in rows[1:]:
        if not any(_compact(cell) for cell in row):
            continue
        name = _name(row[column["地域名"]])
        spot = f"{where} {name}"
        if name in names:
            raise ValueError(f"{spot}: 同じ地域名の行が 2 つあります")
        names.add(name)
        if _day(row[column["調査年月日"]]) != as_of:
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
        # 合計の行の地域コードは 999
        if _compact(row[column["地域コード"]]) != "999":
            towns.append((name, values))
            base = _record(as_of, len(towns), ROW_TOWN, name, url, {})
            ages.append(_age_record(base, AGE_TOTAL, None, None, (total, male, female)))
            ages += [_age_record(base, *age, c) for age, c in zip(AGE_BANDS, cells)]
        elif name == "総数":
            city = values
        elif name.endswith("地区"):
            districts.append((name, values))
        else:
            raise ValueError(f"{spot}: 想定しない合計の行です")
    if city is None or not districts or not towns:
        raise ValueError(f"{where}: 総数・地区・町丁の行がそろいません")
    return city, districts, towns, ages


def standard_population(
    as_of: date, url: str, city: dict, districts: list, towns: list, mapping: dict[str, str]
) -> list[dict]:
    """自治体標準の CSV の町丁に mapping の地区を当てて、市・地区・町丁の行にする。
    地区は CSV の合計の行の順で、名前は mapping の値（統計年報の名前）。

    mapping に無い町丁は、地区の合計から分かっている町丁の和を引いた残りが 0 でない地区が 1 つだけで、
    その残りが分からない町丁の和と一致するときに、その地区に置く。"""
    where = f"{url} {as_of}"
    names = {_key(district): district for district in mapping.values()}
    totals = {_key(district): values for district, values in districts}
    unnamed = sorted(district for district, _ in districts if _key(district) not in names)
    if unnamed:
        raise ValueError(f"{where}: 統計年報に無い地区があります: {unnamed}")
    placed = {_key(name): _key(mapping[_key(name)]) for name, _ in towns if _key(name) in mapping}
    outside = sorted(name for name, district in placed.items() if district not in totals)
    if outside:
        raise ValueError(f"{where}: 町丁の地区の合計の行がありません: {outside}")
    unknown = [(name, values) for name, values in towns if _key(name) not in placed]
    if unknown:
        known = {d: _sum([v for name, v in towns if placed.get(_key(name)) == d]) for d in totals}
        remainders = {d: {k: totals[d][k] - known[d][k] for k in VALUE_KEYS} for d in totals}
        differ = [d for d, remainder in remainders.items() if any(remainder.values())]
        if len(differ) != 1 or remainders[differ[0]] != _sum([values for _, values in unknown]):
            raise ValueError(f"{where}: 町丁の地区が分かりません: {[name for name, _ in unknown]}")
        placed.update({_key(name): differ[0] for name, _ in unknown})
    members = [
        (names[d], values, [town for town in towns if placed[_key(town[0])] == d]) for d, values in totals.items()
    ]
    return _district_records(as_of, url, city, members)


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


def listing(resources: dict[str, list[tuple[int, str]]]) -> tuple[list[int], dict[date, int]]:
    """データセットの題名 -> (リソース ID, 題名) の一覧から、(統計年報の《2.人口》のリソース ID,
    自治体標準の CSV の時点 -> リソース ID) を返す。"""
    annual: list[int] = []
    standard: dict[date, int] = {}
    for dataset, items in resources.items():
        if dataset == STANDARD_DATASET:
            for number, title in items:
                match = STANDARD_RESOURCE.fullmatch(title)
                if not match:
                    raise RuntimeError(f"想定しない名前のリソースがあります: {title!r}")
                as_of = date(*map(int, match.groups()))
                if as_of in standard:
                    raise RuntimeError(f"{as_of}: 同じ時点のファイルが 2 つあります: {standard[as_of]} {number}")
                standard[as_of] = number
        else:
            found = [number for number, title in items if ANNUAL_RESOURCE.search(title)]
            if len(found) != 1:
                raise RuntimeError(f"{dataset}: 《2.人口》のリソースが 1 つではありません: {found}")
            annual += found
    if not annual or not standard:
        raise RuntimeError("統計年報か地域・年齢別人口のリソースがありません")
    return annual, standard


def nearest_points(dates) -> list[date]:
    """各年の 1 月 1 日に最も近い時点（183 日以内。同じ近さなら早いほう）と、最新の時点。"""
    dates = sorted(dates)
    selected = {dates[-1]}
    for year in range(dates[0].year, dates[-1].year + 2):
        january = date(year, 1, 1)
        nearest = min(dates, key=lambda d: (abs((d - january).days), d))
        if abs((nearest - january).days) <= 183:
            selected.add(nearest)
    return sorted(selected)


def population_points(annual, standard) -> dict[date, str]:
    """世帯数と人口を取り込む時点 -> 原典（annual: 統計年報、standard: 自治体標準の CSV）。
    1 月 1 日は、STANDARD_FROM より前が annual、以降が standard。ほかに standard の最新の時点。"""
    wrong = sorted(d for d in annual if (d.month, d.day) != (1, 1))
    if wrong:
        raise ValueError(f"1 月 1 日ではない時点の統計年報があります: {wrong}")
    selected = {d: "annual" for d in annual if d.year < STANDARD_FROM}
    selected |= {d: "standard" for d in standard if (d.month, d.day) == (1, 1) and d.year >= STANDARD_FROM}
    latest = max(standard)
    if latest > max(selected):
        selected[latest] = "standard"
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


def next_page(html: str) -> str | None:
    """一覧のページの「次のページ」のリンク先。このポータルの中だけを許す。"""
    match = re.search(r'<a href="([^"]+)"[^>]*rel="next"', html)
    if not match:
        return None
    url = unescape(match.group(1))
    if not url.startswith(SITE + "/"):
        raise RuntimeError(f"想定しない次のページです: {url.split('?')[0]}")
    return url


def _paged(url: str, kind: str) -> list[tuple[int, str]]:
    """一覧のページを、次のページまで読む。"""
    found: list[tuple[int, str]] = []
    seen: set[str] = set()
    following: str | None = url
    while following and following not in seen:
        seen.add(following)
        html = _page(following)
        found += links(html, kind)
        following = next_page(html)
    return list(dict.fromkeys(found))


def _resources() -> tuple[dict[str, list[tuple[int, str]]], dict[int, str]]:
    """データセットの題名 -> リソースの一覧と、リソース ID -> データセットのページ。"""
    datasets = _paged(LIST_URL, "datasets")
    wanted = [
        (number, title)
        for number, title in datasets
        if title == STANDARD_DATASET or ANNUAL_DATASET.fullmatch(title)
    ]
    titles = [title for _, title in wanted]
    if STANDARD_DATASET not in titles or len(titles) != len(set(titles)):
        raise RuntimeError(f"{LIST_URL}: データセットがそろいません: {titles}")
    resources: dict[str, list[tuple[int, str]]] = {}
    pages: dict[int, str] = {}
    for number, title in wanted:
        url = f"{SITE}/datasets/{number}"
        resources[title] = _paged(url, "resources")
        pages.update({resource: url for resource, _ in resources[title]})
    return resources, pages


def _sheets(data: bytes) -> dict[str, list[list]]:
    import openpyxl

    book = openpyxl.load_workbook(io.BytesIO(data), read_only=True, data_only=True)
    try:
        return {s.title: [list(row) for row in s.iter_rows(values_only=True)] for s in book.worksheets}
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
    annual_numbers, standard_numbers = listing(resources)

    def fetch(number: int) -> tuple[str, bytes]:
        url = f"{SITE}/resources/{number}"
        check_license(_page(url), url)
        return f"{SITE}/resource_download/{number}", _download(number)

    annual: dict[date, tuple[int, list[dict]]] = {}
    for number in annual_numbers:
        url, data = fetch(number)
        as_of, rows = parse_annual(url, annual_table(_sheets(data)))
        if as_of in annual:
            raise RuntimeError(f"{as_of}: 同じ時点の統計年報が 2 つあります: {annual[as_of][0]} {number}")
        annual[as_of] = (number, rows)
    mapping = districts_of(annual[max(annual)][1])

    households = population_points(annual, standard_numbers)
    age_points = nearest_points(standard_numbers)
    parsed = {}
    for as_of in sorted({d for d, origin in households.items() if origin == "standard"} | set(age_points)):
        url, data = fetch(standard_numbers[as_of])
        parsed[as_of] = (url, parse_standard(as_of, url, _csv_rows(data)))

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
    for as_of, origin in households.items():
        if origin == "annual":
            number, rows = annual[as_of]
        else:
            number = standard_numbers[as_of]
            url, (city, districts, towns, _) = parsed[as_of]
            rows = standard_population(as_of, url, city, districts, towns, mapping)
        by_date[as_of] = rows
        population += rows
        source("population", as_of, number, len(rows))
        logger.info(f"  {as_of}: population {len(rows)} rows ({origin})")

    for as_of in age_points:
        rows = parsed[as_of][1][3]
        if as_of in by_date:
            cross_check(rows, by_date[as_of])
        ages += rows
        source("age", as_of, standard_numbers[as_of], len(rows))
        logger.info(f"  {as_of}: age {len(rows)} rows")

    _write(dest / _OUTPUT_FILENAME, population)
    _write(dest / _AGE_OUTPUT_FILENAME, ages)
    _write(dest / _SOURCE_FILENAME, entries)
    logger.info(f"  town_population: {len(population)} rows / {len(households)} points")
    logger.info(f"  town_population_by_age: {len(ages)} rows / {len(age_points)} points")
