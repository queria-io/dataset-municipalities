"""横浜市「町丁別人口（住民基本台帳による）」と「町丁別の年齢別人口」を取得して NDJSON にする。

横浜市の統計情報ポータルは、町丁別の人口を 2 つの資料で公開している。

- 町丁別人口（毎月末現在、Excel 1 枚に全区）: 世帯数と男女別の人口。1998 年 1 月から。
  各年 12 月末の Excel を取り込み、最新年に 12 月末がまだ無いときは、その年の最新の月末も 1 時点として取り込む
- 町丁別の年齢別人口（3 月末・9 月末現在、区ごとの CSV）: 男女別・各歳別の人口。1998 年 3 月から。
  12 月末・1 月 1 日の資料が無いので、各年 1 月 1 日に最も近い 3 月末（89 日後。前年 9 月末は 93 日前）の CSV を取り込み、
  その年の 3 月末に 18 区の CSV がそろわないときは 9 月末にする。最新の時点（最新年の 9 月末）も 1 時点として取り込む

町丁の下に丁目の行がある町（栄町通の１丁目から４丁目など）は、親の行と丁目の行に分ける。
年齢別人口の CSV も、親の町の行の下に「 # 安善町１丁目」の形で丁目の行が並ぶ。

列は見出しの文字で決める。型変換は dbt 側で行う。

出典: 横浜市「町丁別人口（住民基本台帳による）」
https://www.city.yokohama.lg.jp/city-info/yokohamashi/tokei-chosa/portal/jinko/chocho/juki/index.html
横浜市「町丁別の年齢別人口（住民基本台帳による）」
https://www.city.yokohama.lg.jp/city-info/yokohamashi/tokei-chosa/portal/jinko/chocho/nenrei/index.html
利用条件: クリエイティブ・コモンズ表示 4.0 国際ライセンス（各年のページに明記）
"""

import csv
import io
import json
import logging
import re
import ssl
import time
import unicodedata
from calendar import monthrange
from collections import Counter
from datetime import UTC, date, datetime
from pathlib import Path
from urllib.parse import urljoin
from urllib.request import Request, urlopen

logger = logging.getLogger("pipelines")

USER_AGENT = "dataset-municipalities"

BASE_URL = "https://www.city.yokohama.lg.jp"
CHOCHO_URL = f"{BASE_URL}/city-info/yokohamashi/tokei-chosa/portal/jinko/chocho"
POPULATION_INDEX_URL = f"{CHOCHO_URL}/juki/index.html"
AGE_INDEX_URL = f"{CHOCHO_URL}/nenrei/index.html"

# 直近の年数分は毎回取得し直し、それより古い時点は取得済みのファイルを使う
REFRESH_YEARS = 2

# 同一ホストへの連続リクエストの間隔（秒）
REQUEST_INTERVAL = 0.3

CITY_CODE = "14100"
CITY_NAME = "横浜市"

# 区名 -> 全国地方公共団体コード（上5桁）。国勢調査と同じ。1994 年の区の再編（港北・緑を 4 区に、戸塚を 3 区に）の後の 18 区
WARD_CODES = {
    "鶴見区": "14101",
    "神奈川区": "14102",
    "西区": "14103",
    "中区": "14104",
    "南区": "14105",
    "保土ケ谷区": "14106",
    "磯子区": "14107",
    "金沢区": "14108",
    "港北区": "14109",
    "戸塚区": "14110",
    "港南区": "14111",
    "旭区": "14112",
    "緑区": "14113",
    "瀬谷区": "14114",
    "栄区": "14115",
    "泉区": "14116",
    "青葉区": "14117",
    "都筑区": "14118",
}

# 年齢別人口の CSV のファイル名の区の部分 -> 区名
WARD_SLUGS = {
    "tsurumi": "鶴見区",
    "kanagawa": "神奈川区",
    "nishi": "西区",
    "naka": "中区",
    "minami": "南区",
    "hodogaya": "保土ケ谷区",
    "isogo": "磯子区",
    "kanazawa": "金沢区",
    "kohoku": "港北区",
    "totsuka": "戸塚区",
    "konan": "港南区",
    "asahi": "旭区",
    "midori": "緑区",
    "seya": "瀬谷区",
    "sakae": "栄区",
    "izumi": "泉区",
    "aoba": "青葉区",
    "tsuzuki": "都筑区",
}

# 行の区分
ROW_CITY = "市"
ROW_WARD = "区"
ROW_TOWN = "町丁目"
ROW_SUB = "丁目"

_SOURCE_FILENAME = "source.ndjson"
_TOWN_FILENAME = "town_population.ndjson"
_AGE_FILENAME = "town_population_by_age.ndjson"

# 年齢階級の見出し。「0歳」「120歳以上」
_AGE_RE = re.compile(r"^(\d+)歳(以上)?$")

# ファイル名の年月（YYMM）。1998 年から 2026 年までなので、90 以上は 19YY、それ未満は 20YY
_STAMP_RE = re.compile(r"(?P<name>[a-z]+)(?P<yy>\d{2})(?P<mm>\d{2})\.(?P<ext>xlsx|csv)$")


def _get(url: str) -> bytes:
    time.sleep(REQUEST_INTERVAL)
    return urlopen(Request(url, headers={"User-Agent": USER_AGENT}), timeout=180, context=_context()).read()


def _context() -> ssl.SSLContext | None:
    """証明書の検証に certifi があればその CA を使う（無ければ標準の設定）。"""
    try:
        import certifi
    except ImportError:
        return None
    return ssl.create_default_context(cafile=certifi.where())


def _clean(value) -> str:
    """全角を半角にそろえ、空白をすべて除く（「栄町通 」「１丁目」を比べられる形にする）。"""
    return re.sub(r"\s+", "", unicodedata.normalize("NFKC", "" if value is None else str(value)))


def _number(value) -> int | None:
    """数値のセルを整数にする。空欄と、原典が秘匿する「X」は None。それ以外の文字はエラー。"""
    if isinstance(value, bool):
        raise TypeError(f"数値として読めないセルです: {value!r}")
    if isinstance(value, (int, float)):
        if value != int(value):
            raise ValueError(f"整数ではないセルです: {value!r}")
        return int(value)
    text = _clean(value).replace(",", "")
    if text in ("", "X", "x"):
        return None
    if not re.fullmatch(r"-?\d+(\.0+)?", text):
        raise ValueError(f"数値として読めないセルです: {value!r}")
    return int(float(text))


def _age_group(label: str) -> tuple[str, int, int | None] | None:
    """年齢階級の見出しを (age_group, age_from, age_to) にする。階級でない見出しは None。

    1 歳階級は「0歳」で age_from と age_to が同じ。「100歳以上」「120歳以上」は age_to が None。
    """
    match = _AGE_RE.match(_clean(label))
    if not match:
        return None
    age, over = int(match.group(1)), match.group(2)
    if over:
        return f"{age}歳以上", age, None
    return f"{age}歳", age, age


def _month_end(year: int, month: int) -> date:
    return date(year, month, monthrange(year, month)[1])


def _stamp(url: str) -> tuple[str, int, int]:
    """ファイル名（cp2611.xlsx、tsurumi2603.csv）の (名前, 年, 月)。"""
    match = _STAMP_RE.search(url.rsplit("/", 1)[-1])
    if not match:
        raise ValueError(f"ファイル名から年月が読めません: {url}")
    yy = int(match.group("yy"))
    return match.group("name"), (1900 if yy >= 90 else 2000) + yy, int(match.group("mm"))


# ---- ページから取り込む資料を選ぶ ----


def _page_links(html: str, url: str, pattern: str) -> list[str]:
    """ページの href のうち、pattern に合うものを絶対 URL にして重複なしで返す。"""
    found = [urljoin(url, h) for h in re.findall(r'href="([^"]+)"', html)]
    return list(dict.fromkeys(u for u in found if re.search(pattern, u)))


def _year_pages(index_html: str, index_url: str, suffix: str) -> list[str]:
    """一覧ページから、年ごとのページ（r8cho.html、h31cho-nen.html など）の URL を返す。"""
    return _page_links(index_html, index_url, rf"/[rh]\d+cho{suffix}\.html$")


def _select_population(links: list[str]) -> list[tuple[int, int, str]]:
    """取り込む世帯数と人口の Excel を (年, 月, URL) にする。

    最初の年から最新年まで各年の 12 月末。最新年に 12 月末が無ければ、その年の最新の月末。
    同じ年月のリンクが複数あれば、中身が違いうるので止める。
    """
    by_key: dict[tuple[int, int], str] = {}
    for url in links:
        name, year, month = _stamp(url)
        if name != "cp":
            continue
        if by_key.get((year, month), url) != url:
            raise ValueError(f"{year}年{month}月のリンクが複数あります: {by_key[(year, month)]} {url}")
        by_key[(year, month)] = url
    if not by_key:
        raise RuntimeError("世帯数と人口の Excel のリンクが見つかりません")
    first, last = min(y for y, _ in by_key), max(y for y, _ in by_key)
    selected = []
    for year in range(first, last + 1):
        if (year, 12) in by_key:
            selected.append((year, 12, by_key[(year, 12)]))
        elif year == last:
            month = max(m for y, m in by_key if y == year)
            selected.append((year, month, by_key[(year, month)]))
        else:
            raise ValueError(f"{year}年の12月末の Excel がありません")
    return selected


def _select_age(links: list[str]) -> list[tuple[int, int, dict[str, str]]]:
    """取り込む年齢別人口の CSV を (年, 月, {区名: URL}) にする。

    最初の年から最新年まで、各年の 3 月末。その年の 3 月末に 18 区の CSV がそろわないときは 9 月末にする。
    最新の時点（最新年の 9 月末など）も 1 時点として取り込む。
    """
    by_key: dict[tuple[int, int], dict[str, str]] = {}
    for url in links:
        name, year, month = _stamp(url)
        if name not in WARD_SLUGS:
            continue
        ward = WARD_SLUGS[name]
        if by_key.setdefault((year, month), {}).get(ward, url) != url:
            raise ValueError(f"{year}年{month}月の{ward}のリンクが複数あります")
        by_key[(year, month)][ward] = url
    if not by_key:
        raise RuntimeError("年齢別人口の CSV のリンクが見つかりません")
    complete = {key for key, urls in by_key.items() if set(urls) == set(WARD_CODES)}
    first, last = min(y for y, _ in by_key), max(y for y, _ in by_key)
    wanted = []
    for year in range(first, last + 1):
        for month in (3, 9):
            if (year, month) in complete:
                wanted.append((year, month))
                break
        else:
            raise ValueError(f"{year}年の3月末と9月末のどちらにも、18 区の CSV がそろいません")
    latest = max(complete)
    if latest not in wanted:
        wanted.append(latest)
    return [(year, month, by_key[(year, month)]) for year, month in wanted]


# ---- Excel（世帯数と人口）の読み取り ----


def _sheet_rows(path: Path) -> list[list]:
    """Excel の最初のシートの行（.xlsx を openpyxl で読む）。"""
    import openpyxl

    book = openpyxl.load_workbook(path, read_only=True, data_only=True)
    try:
        return [list(row) for row in book.worksheets[0].iter_rows(values_only=True)]
    finally:
        book.close()


def _sub_code(value) -> int | None:
    """町丁の下の枝番。空欄は親の行（町丁のコード全体）、数字は親の下の行。

    1 以上は丁目の行、0 は「未表示」の行（丁目の行に載せられない人口。親と同じ町丁のコードで、枝番が 0）。
    """
    text = _clean(value)
    return int(text) if text else None


def _record(order, code, city_name, row_type, street, url, **values) -> dict:
    return {
        "row_order": order,
        "city_code": code,
        "city_and_county": city_name,
        "row_type": row_type,
        "street_address": street,
        "source_url": url,
        **values,
    }


def _parse_population(rows: list[list], url: str, expected: tuple[int, int]) -> tuple[date, list[dict]]:
    """世帯数と人口の Excel の行を標準キーの行にする。(日付, 行のリスト)。

    先頭に市の行と 18 区の行（区ごとの合計）、その後に区ごとの町丁の行が続く。区の町丁の行の先頭に、
    区の合計の行が町丁名を区の名前にして 1 行重ねて入っているので読まない（値が区の合計の行と同じことを確かめる）。
    年と月の列は、年が和暦で、最も多い年月がリンクの年月（expected）と違えば止める。
    """
    head = next(
        (i for i, row in enumerate(rows[:6]) if {"区名", "町丁名", "世帯数", "総数", "男", "女"} <= {_clean(c) for c in row}),
        None,
    )
    if head is None:
        raise ValueError("見出しの行が見つかりません")
    header = [_clean(c) for c in rows[head]]
    columns: dict[str, int] = {}
    for j, name in enumerate(header):
        if name and name not in columns:
            columns[name] = j
    sub_column = columns["町丁"] + 1

    records: list[dict] = []
    ward_values: dict[str, tuple] = {}
    seen_wards: set[str] = set()
    months: Counter = Counter()
    parent: tuple[str, str, str] | None = None  # (区名, 町丁のコード, 町丁の名前)
    order = 0
    for row in rows[head + 1 :]:
        row = list(row) + [None] * (max(columns.values()) + 2 - len(row))
        if all(_clean(c) == "" for c in row):
            continue
        ward = _clean(row[columns["区名"]])
        name = _clean(row[columns["町丁名"]])
        values = {
            "household_total": _number(row[columns["世帯数"]]),
            "population_total": _number(row[columns["総数"]]),
            "population_male": _number(row[columns["男"]]),
            "population_female": _number(row[columns["女"]]),
        }
        months[(_number(row[columns["年"]]), _number(row[columns["月"]]))] += 1
        key = tuple(values.values())
        if not name:
            order += 1
            if ward == CITY_NAME:
                records.append(_record(order, CITY_CODE, CITY_NAME, ROW_CITY, None, url, **values))
            elif ward in WARD_CODES:
                ward_values[ward] = key
                records.append(_record(order, WARD_CODES[ward], ward, ROW_WARD, None, url, **values))
            else:
                raise ValueError(f"区として読めません: {row[columns['区名']]!r}")
            continue
        if ward not in WARD_CODES:
            raise ValueError(f"区として読めません: {row[columns['区名']]!r}")
        if name == ward:
            if ward_values.get(ward) != key:
                raise ValueError(f"{ward}の合計の行が重ねた行と違います: {ward_values.get(ward)} {key}")
            continue
        seen_wards.add(ward)
        town_code = _clean(row[columns["町丁"]])
        sub = _sub_code(row[sub_column])
        order += 1
        if sub is None:
            parent = (ward, town_code, name)
            records.append(_record(order, WARD_CODES[ward], ward, ROW_TOWN, name, url, **values))
        else:
            if parent is None or parent[:2] != (ward, town_code):
                raise ValueError(f"丁目の行の親がありません: {ward} {town_code} {name}")
            # 親の下の行の名前は、「１丁目」のように親の名前に続く形か、「根岸町未表示」のように親の名前から始まる形
            street = name if name.startswith(parent[2]) else parent[2] + name
            records.append(_record(order, WARD_CODES[ward], ward, ROW_SUB, street, url, **values))
    if seen_wards != set(WARD_CODES):
        raise ValueError(f"18 区がそろいません: {sorted(set(WARD_CODES) - seen_wards)}")
    if {r["city_and_county"] for r in records if r["row_type"] == ROW_WARD} != set(WARD_CODES):
        raise ValueError("18 区の合計の行がそろいません")
    (era_year, month), _ = months.most_common(1)[0]
    if len(months) > 1:
        logger.warning(f"  {url.rsplit('/', 1)[-1]}: 行によって年月が違います（最も多い {era_year}年{month}月を使います）: {dict(months)}")
    year, expected_month = expected
    if month != expected_month or era_year not in (year - 1988, year - 2018):
        raise ValueError(f"Excel の年月（{era_year}年{month}月）が、リンクの年月 {year}年{expected_month}月と違います")
    return _month_end(year, month), records


# ---- CSV（年齢別人口）の読み取り ----


def _parse_age(text: str, ward: str, url: str, start: int) -> list[dict]:
    """区の年齢別人口の CSV を標準キーの行にする。行の順番は start の次から。

    行は区の合計（「鶴見区合計」）、町、町の下の丁目（「 # 安善町１丁目」）の順で、1 つの名前に男と女の 2 行が続く。
    返す行は、総数と年齢階級の人口を男・女の配列にしたもの。末尾の「#は…」の注記は読まない。
    """
    rows = list(csv.reader(io.StringIO(text)))
    header = [_clean(c) for c in rows[0]]
    for key in ("町名", "性別", "総数"):
        if key not in header:
            raise ValueError(f"見出しに {key} がありません: {header[:4]}")
    name_col, sex_col = header.index("町名"), header.index("性別")
    ages = [(j, _age_group(label)) for j, label in enumerate(header)]
    ages = [(j, g) for j, g in ages if g is not None]
    labels = [("総数", None, None)] + [g for _, g in ages]
    value_columns = [header.index("総数")] + [j for j, _ in ages]

    areas: list[tuple[str, str, dict[str, list]]] = []  # (名前, 種類, {男: 配列, 女: 配列})
    for row in rows[1:]:
        if len(row) <= sex_col or not _clean(row[sex_col]):
            if any(_clean(c) for c in row[1:]) or not _clean(row[0]).startswith("#"):
                raise ValueError(f"性別のない行があります: {row[:4]}")
            continue
        sex = _clean(row[sex_col])
        if sex not in ("男", "女"):
            raise ValueError(f"性別が読めません: {row[sex_col]!r}")
        raw_name = row[name_col].strip()
        is_sub = raw_name.startswith("#")
        name = _clean(raw_name.lstrip("#"))
        values = [_number(row[j]) for j in value_columns]
        if sex == "男":
            areas.append((name, ROW_SUB if is_sub else ROW_TOWN, {"男": values}))
        else:
            if not areas or "女" in areas[-1][2] or areas[-1][0] != name:
                raise ValueError(f"男の行に続かない女の行です: {name}")
            areas[-1][2]["女"] = values
    if any(set(a[2]) != {"男", "女"} for a in areas):
        raise ValueError("男と女の行がそろいません")
    if not areas or areas[0][0] != f"{ward}合計":
        raise ValueError(f"先頭が区の合計の行ではありません: {areas[0][0] if areas else None}")

    records = []
    order = start
    parent = None
    for name, kind, by_sex in areas:
        order += 1
        if name == f"{ward}合計":
            row_type, street = ROW_WARD, None
        elif kind == ROW_SUB:
            if parent is None:
                raise ValueError(f"丁目の行の親がありません: {name}")
            # 「安善町１丁目」のように名前が親の名前から始まるときはそのまま、始まらないときは親につなげる
            row_type, street = ROW_SUB, name if name.startswith(parent) else parent + name
        else:
            row_type, street = ROW_TOWN, name
            parent = name
        records.append(
            {
                "row_order": order,
                "city_code": WARD_CODES[ward],
                "city_and_county": ward,
                "row_type": row_type,
                "street_address": street,
                "source_url": url,
                "age_group": [g[0] for g in labels],
                "age_from": [g[1] for g in labels],
                "age_to": [g[2] for g in labels],
                "age_male": by_sex["男"],
                "age_female": by_sex["女"],
            }
        )
    return records


# ---- 取得 ----


def _fetch(cache: Path, url: str, refresh: bool) -> tuple[Path, str]:
    """資料を cache に置いて (パス, 状態) を返す。取得済みで refresh でなければ再取得しない。"""
    path = cache / url.rsplit("/", 1)[-1]
    if path.exists() and not refresh:
        return path, "cached"
    data = _get(url)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_bytes(data)
    tmp.replace(path)
    return path, "downloaded"


def _links_of(index_url: str, suffix: str, pattern: str) -> list[str]:
    """一覧ページから年ごとのページをたどり、資料のリンク（pattern に合うもの）を集める。"""
    index = _get(index_url).decode("utf-8")
    links: list[str] = []
    for page in _year_pages(index, index_url, suffix):
        links += _page_links(_get(page).decode("utf-8"), page, pattern)
    return links


def download_town_population(dest_dir: str) -> None:
    """ページから取り込む時点の資料を取得し、標準キーに正規化した NDJSON を出力する。

    取り込んだ時点と取得元 URL は source.ndjson に記録する。
    """
    dest = Path(dest_dir)
    (dest / "xlsx").mkdir(parents=True, exist_ok=True)
    (dest / "csv").mkdir(parents=True, exist_ok=True)

    population = _select_population(_links_of(POPULATION_INDEX_URL, "", r"/cp\d{4}\.xlsx$"))
    age = _select_age(_links_of(AGE_INDEX_URL, "-nen", r"/[a-z]+\d{4}\.csv$"))
    refresh_from = population[-1][0] - (REFRESH_YEARS - 1)
    logger.info(
        f"  population: {population[0][0]}-{population[0][1]:02d} - {population[-1][0]}-{population[-1][1]:02d} ({len(population)} dates)"
    )
    logger.info(f"  age: {age[0][0]}-{age[0][1]:02d} - {age[-1][0]}-{age[-1][1]:02d} ({len(age)} dates)")

    fetched_at = datetime.now(UTC).isoformat()
    entries = []
    town_lines = []
    for year, month, url in population:
        path, status = _fetch(dest / "xlsx", url, year >= refresh_from)
        as_of, records = _parse_population(_sheet_rows(path), url, (year, month))
        for r in records:
            town = {"year": str(as_of.year), "as_of_date": as_of.isoformat(), **r}
            town_lines.append(json.dumps(town, ensure_ascii=False))
        entries.append({"kind": "population", "as_of_date": as_of.isoformat(), "url": url, "fetched_at": fetched_at, "status": status, "row_count": len(records)})
        logger.info(f"  population {as_of}: {len(records)} rows ({status})")

    age_lines = []
    for year, month, urls in age:
        as_of = _month_end(year, month)
        records: list[dict] = []
        statuses = set()
        for ward in WARD_CODES:
            path, status = _fetch(dest / "csv", urls[ward], year >= refresh_from)
            statuses.add(status)
            records += _parse_age(path.read_bytes().decode("cp932"), ward, urls[ward], len(records))
        for r in records:
            age_lines.append(json.dumps({"as_of_date": as_of.isoformat(), **r}, ensure_ascii=False))
        entries.append({"kind": "age", "as_of_date": as_of.isoformat(), "url": CHOCHO_URL + "/nenrei/", "fetched_at": fetched_at, "status": "/".join(sorted(statuses)), "row_count": len(records)})
        logger.info(f"  age {as_of}: {len(records)} rows ({'/'.join(sorted(statuses))})")

    (dest / _TOWN_FILENAME).write_text("\n".join(town_lines) + "\n", encoding="utf-8")
    (dest / _AGE_FILENAME).write_text("\n".join(age_lines) + "\n", encoding="utf-8")
    (dest / _SOURCE_FILENAME).write_text("".join(json.dumps(e, ensure_ascii=False) + "\n" for e in entries), encoding="utf-8")
    logger.info(f"  town_population: {len(town_lines)} rows / {len(population)} dates, by_age: {len(age_lines)} rows / {len(age)} dates")
