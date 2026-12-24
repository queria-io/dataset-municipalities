"""下関市の町丁別の住民基本台帳人口のダウンロード。

山口県オープンデータカタログに下関市がクリエイティブ・コモンズ表示（CC BY）で登録している、市の次の 3 ページの Excel を取り込む。

- 年齢5歳階級別人口（町名別）: 月末ごとに 1 ファイル（一部の時点は zip の中の xls）。町ごとに総数・男・女の 3 行。
  町丁の人口・男女・年齢はこの表から作る。
- 人口と世帯数（町名別）: 2018 年 1 月末から。今年の分は月ごと、それより前は年ごとのファイル（シートが月）。町丁の世帯数に使う。
- 年齢別人口（全市）: 全市の行に使い、町丁の和がこれと合うことを確かめる。

町の区切りは 2 つの町名別の表で少し違う（年齢の表は一部の町を合わせて載せる）。世帯数は、同じ名前の町で男女の人数が
両方の表で一致する行にだけ入れ、ほかは NULL にする。

取り込む時点は、各年の 1 月 1 日に最も近い時点と最新の時点だけ（_select_points）。型変換は dbt 側で行う。
"""

import calendar
import html
import http.client
import io
import json
import logging
import re
import ssl
import time
import unicodedata
import zipfile
from datetime import UTC, date, datetime
from pathlib import Path
from urllib.parse import urljoin
from urllib.request import Request, urlopen

import openpyxl
import xlrd

logger = logging.getLogger(__name__)

USER_AGENT = "dataset-municipalities"

SITE = "https://www.city.shimonoseki.lg.jp"
AGE_PAGE = SITE + "/soshiki/134/1191.html"
HOUSEHOLD_PAGE = SITE + "/soshiki/134/1189.html"
CITY_PAGE = SITE + "/soshiki/134/1188.html"
CATALOG_API = "https://yamaguchi-opendata.jp/ckan/api/3/action/package_show?id="
# ページ -> 山口県オープンデータカタログの登録。登録が CC BY でなければ止める
REGISTRATIONS = {
    AGE_PAGE: "352012-population-by-age-5-year-groups-town",
    HOUSEHOLD_PAGE: "352012-population-households",
    CITY_PAGE: "352012-population-by-age-city-district",
}

# 年齢の表の中身が、掲げている日付の全市の人数と合わない時点（2019-12-31 の表は 11 月末の人数とほぼ同じ）。
# 2020 年 1 月 1 日には、次に近い 2020-01-31 を使う
UNUSABLE_AGE_DATES = {date(2019, 12, 31)}
# 町名別の世帯数の表がある最初の時点
FIRST_HOUSEHOLD_DATE = date(2018, 1, 31)

# 毎回取得し直す、直近の年の数
REFRESH_YEARS = 2
REQUEST_INTERVAL = 1.5
RETRIES = 3

CITY_CODE = "35201"
CITY_NAME = "下関市"
ROW_CITY = "市"
ROW_TOWN = "町丁"

AGE_TOTAL = "総数"
AGE_BANDS: list[tuple[str, int, int | None]] = [
    (f"{low}～{low + 4}歳", low, low + 4) for low in range(0, 100, 5)
] + [("100歳以上", 100, None)]
# 原典の年齢の見出し（NFKC・空白なし）。AGE_BANDS と同じ順
_BAND_LABELS = [f"{low}~{low + 4}" for low in range(0, 100, 5)] + ["100~"]
_AGE_HEADER = ["地区", "町名", "5歳階級", *_BAND_LABELS, "総数"]
_SEXES = ("総数", "男", "女")

_SOURCE_FILENAME = "source.ndjson"
_OUTPUT_FILENAME = "town_population.ndjson"
_AGE_OUTPUT_FILENAME = "town_population_by_age.ndjson"


# ---- 取得 ----


def _context(url: str) -> ssl.SSLContext:
    """certifi があればその CA で検証する（無ければ標準の設定）。
    カタログのサーバーは Python の既定が除く暗号スイートしか持たないので、OpenSSL の既定に広げる（証明書の検証は変えない）。"""
    try:
        import certifi

        context = ssl.create_default_context(cafile=certifi.where())
    except ImportError:
        context = ssl.create_default_context()
    if url.startswith(CATALOG_API):
        context.set_ciphers("DEFAULT")
    return context


_next_request = 0.0


def _get(url: str) -> bytes:
    """URL の中身。リクエストは REQUEST_INTERVAL 秒以上空け、失敗したら取り直す。"""
    global _next_request
    for attempt in range(RETRIES):
        time.sleep(max(0.0, _next_request - time.monotonic()))
        _next_request = time.monotonic() + REQUEST_INTERVAL
        try:
            with urlopen(Request(url, headers={"User-Agent": USER_AGENT}), timeout=300, context=_context(url)) as resp:
                body = resp.read()
                length = resp.headers.get("Content-Length")
            if length is not None and len(body) != int(length):
                raise OSError(f"{url}: 途中で切れています（{len(body)} / {length} バイト）")
            return body
        except (OSError, http.client.HTTPException) as error:
            if attempt == RETRIES - 1 or getattr(error, "code", None) == 403:
                raise
            logger.warning(f"  retry {url}: {error}")
            time.sleep(2 * (attempt + 1))
    raise AssertionError("unreachable")


def _fetch_file(url: str, path: Path, cached: bool) -> str:
    """ファイルを path に置く。cached で path があれば取得しない。Excel や zip でない中身は失敗にする。"""
    if cached and path.exists():
        return "cached"
    body = _get(url)
    if not body.startswith((b"PK", b"\xd0\xcf\x11\xe0")):
        raise OSError(f"{url}: Excel のファイルではありません")
    path.write_bytes(body)
    return "downloaded"


def check_license(package: dict, page: str) -> None:
    result = package.get("result", {})
    if result.get("license_id") != "cc-by" or page not in [r.get("url") for r in result.get("resources", [])]:
        raise RuntimeError(f"{page}: 山口県オープンデータカタログの CC BY の登録が確かめられません")


# ---- ページの読み取り ----


def _compact(value) -> str:
    """全角を半角にそろえ、空白（全角を含む）をすべて除く。"""
    return re.sub(r"\s+", "", unicodedata.normalize("NFKC", "" if value is None else str(value)))


def _month_end(year: int, month: int) -> date:
    return date(year, month, calendar.monthrange(year, month)[1])


def _era_year(era: str, year: str) -> int:
    return {"平成": 1988, "令和": 2018}[era] + (1 if year == "元" else int(year))


def _tokens(page: str):
    """本文を、順に ("text", 文字) か ("link", URL, 文字) で返す。"""
    body = page[page.index('id="main_body"') :]
    body = body.split("このページに関するお問い合わせ")[0]
    for match in re.finditer(r'<a\b[^>]*?href="([^"]+)"[^>]*>(.*?)</a>|>([^<]+)', body, re.S):
        if match[1] is None:
            text = _compact(html.unescape(match[3])).replace("\u200b", "")
            if text:
                yield ("text", text)
        else:
            text = _compact(html.unescape(re.sub(r"<[^>]+>", "", match[2]))).replace("\u200b", "")
            yield ("link", match[1], text)


def _add(files: dict, as_of: date, url: str, monthly: bool) -> None:
    item = {"url": url, "monthly": monthly, "year": as_of.year}
    if files.get(as_of, item) != item:
        raise ValueError(f"{as_of}: ファイルが複数あります: {files[as_of]['url']} / {url}")
    files[as_of] = item


def age_listing(page: str) -> dict[date, dict]:
    """年齢5歳階級別の町名別の表。年の見出しの下に「N月末」のリンクが並ぶ。"""
    files: dict[date, dict] = {}
    year = None
    for token in _tokens(page):
        if token[0] == "text":
            match = re.fullmatch(r"(平成|令和)(元|\d+)年", token[1])
            if match:
                year = _era_year(match[1], match[2])
            continue
        _, href, text = token
        match = re.match(r"(\d{1,2})月末", text)
        if match and re.search(r"/attachment/\d+\.(xls|zip)$", href):
            if year is None:
                raise ValueError(f"{AGE_PAGE}: 年の見出しがありません: {href}")
            _add(files, _month_end(year, int(match[1])), urljoin(AGE_PAGE, href), True)
    return files


def section_listing(page: str, url: str, start: str, end: str) -> dict[date, dict]:
    """見出し start から end までの、「令和N年M月末」（1 か月）と「令和N年1月末～12月末」（1 年分）のリンク。"""
    files: dict[date, dict] = {}
    inside = False
    for token in _tokens(page):
        if token[0] == "text":
            if token[1] == start:
                inside = True
            elif inside and token[1].startswith(end):
                break
            continue
        _, href, text = token
        if not inside or not re.search(r"/attachment/\d+\.xlsx?$", href):
            continue
        match = re.match(r"(平成|令和)(元|\d+)年(\d{1,2})月末([~～])?", text)
        if not match:
            raise ValueError(f"{url}: 想定にないリンクです: {text}")
        year = _era_year(match[1], match[2])
        for month in range(1, 13) if match[4] else [int(match[3])]:
            _add(files, _month_end(year, month), urljoin(url, href), not match[4])
    if not files:
        raise ValueError(f"{url}: 「{start}」のファイルがありません")
    return files


def _select_points(points) -> list[date]:
    """各年の1月1日に最も近い時点（183日以内。同じ近さなら早いほう）と、最新の時点だけにする。"""
    points = sorted(points)
    selected = set()
    for year in range(points[0].year, points[-1].year + 2):
        january = date(year, 1, 1)
        nearest = min(points, key=lambda as_of: (abs((as_of - january).days), as_of))
        if abs((nearest - january).days) <= 183:
            selected.add(nearest)
    selected.add(points[-1])
    return sorted(selected)


# ---- Excel の読み取り ----


def read_book(data: bytes) -> dict[str, list[list]]:
    """シート名（NFKC・空白なし） -> 行。zip は中の Excel 1 つを読む。"""
    if data.startswith(b"PK"):
        archive = zipfile.ZipFile(io.BytesIO(data))
        if "xl/workbook.xml" not in archive.namelist():
            names = [n for n in archive.namelist() if n.lower().endswith(".xls")]
            if len(names) != 1:
                raise ValueError(f"zip の中の xls が 1 つではありません: {len(names)}")
            return read_book(archive.read(names[0]))
        book = openpyxl.load_workbook(io.BytesIO(data), data_only=True, read_only=True)
        return {
            _compact(sheet.title): [["" if v is None else v for v in row] for row in sheet.iter_rows(values_only=True)]
            for sheet in book.worksheets
        }
    book = xlrd.open_workbook(file_contents=data)
    return {_compact(sheet.name): [sheet.row_values(i) for i in range(sheet.nrows)] for sheet in book.sheets()}


def _integer(value) -> int | None:
    """人数のセル。数値でないセルは None。"""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    if value != int(value) or value < 0:
        raise ValueError(f"人数が 0 以上の整数ではありません: {value!r}")
    return int(value)


def _check_date(rows: list[list], as_of: date, where: str) -> None:
    for row in rows[:3]:
        for cell in row:
            match = re.search(r"(平成|令和)(元|\d+)年(\d{1,2})月(\d{1,2})日現在", _compact(cell))
            if match:
                if date(_era_year(match[1], match[2]), int(match[3]), int(match[4])) != as_of:
                    raise ValueError(f"{where}: シートの日付が時点 {as_of} と違います")
                return
    raise ValueError(f"{where}: シートの日付がありません")


def _check_sexes(values: list[list[int]], where: str) -> None:
    """values は総数・男・女の順で、それぞれ年齢階級と総数。"""
    total, male, female = values
    if any(t != m + f for t, m, f in zip(total, male, female)):
        raise ValueError(f"{where}: 男女の和が総数と合いません")
    if any(sum(v[:-1]) != v[-1] for v in values):
        raise ValueError(f"{where}: 年齢の和が総数と合いません")


def parse_age(rows: list[list], as_of: date, where: str) -> tuple[list | None, list[tuple[str, list]]]:
    """町名別の年齢の表。(全市の値（表に無ければ None）, [(町丁, 値)])。値は総数・男・女ごとの、年齢階級と総数。"""
    _check_date(rows, as_of, where)
    head = next((i for i, row in enumerate(rows) if [_compact(c) for c in row[:25]] == _AGE_HEADER), None)
    if head is None:
        raise ValueError(f"{where}: 見出しが想定と違います")
    city = None
    towns: list[tuple[str, list]] = []
    index = head + 1
    while index < len(rows):
        if not any(_compact(c) for c in rows[index]):
            index += 1
            continue
        spot = f"{where} {index + 1}行目"
        block = [list(row) for row in rows[index : index + 3]]
        if len(block) != 3 or [_compact(row[2]) for row in block] != list(_SEXES):
            raise ValueError(f"{spot}: 総数・男・女の 3 行になっていません")
        name = _compact(block[0][1])
        values = [[_integer(c) for c in row[3:25]] for row in block]
        if not name or any(v is None for line in values for v in line):
            raise ValueError(f"{spot}: 値が読めません: {name!r}")
        _check_sexes(values, spot)
        if name == "全市":
            city = values
        else:
            towns.append((name, values))
        index += 3
    names = [name for name, _ in towns]
    if not towns or len(set(names)) != len(names):
        raise ValueError(f"{where}: 町丁の行が無いか、同じ名前の行があります")
    return city, towns


def parse_city(rows: list[list], as_of: date, where: str) -> list[list[int]]:
    """全市の年齢の表の「5歳階層別」の部分。総数・男・女ごとの、年齢階級と総数。"""
    _check_date(rows, as_of, where)
    start = next((i for i, row in enumerate(rows) if row and _compact(row[0]) == "5歳階層別"), None)
    if start is None:
        raise ValueError(f"{where}: 「5歳階層別」がありません")
    found = {}
    for row in rows[start + 1 :]:
        for column in (0, 5):
            cells = list(row[column : column + 4])
            if len(cells) == 4 and _compact(cells[0]):
                found[_compact(cells[0])] = [_integer(c) for c in cells[1:]]
    labels = [*_BAND_LABELS, "総数"]
    if set(found) != set(labels) or any(v is None for line in found.values() for v in line):
        raise ValueError(f"{where}: 年齢階級が想定と違います: {sorted(found)}")
    values = [[found[label][sex] for label in labels] for sex in range(3)]
    _check_sexes(values, where)
    return values


def _key(name: str) -> str:
    """2 つの表で町の名前を比べるときの形（「ケ」と「ヶ」の表記の違いをそろえる）。"""
    return name.replace("ヶ", "ケ")


def parse_households(rows: list[list], as_of: date, where: str) -> tuple[tuple, dict[str, tuple]]:
    """町名別の人口と世帯数の表。(全市, {町丁: 値})。値は人口・男・女・世帯数。地区の計と全市の計を確かめる。"""
    _check_date(rows, as_of, where)
    head = next(
        (i for i, row in enumerate(rows) if [_compact(c) for c in row[:6]][:2] == ["地区別", "町名"]), None
    )
    expected = ["地区別", "町名", "人口(総数)", "人口(男)", "人口(女)", "世帯数"]
    if head is None or [_compact(c) for c in rows[head][:6]] != expected:
        raise ValueError(f"{where}: 見出しが想定と違います")
    towns: dict[str, tuple] = {}
    district: list[tuple] = []
    totals: list[tuple] = []

    def add(items: list[tuple]) -> tuple:
        return tuple(sum(column) for column in zip(*items))

    for index in range(head + 1, len(rows)):
        row = list(rows[index]) + [""] * 6
        area, name = _compact(row[0]), _compact(row[1])
        if not name:
            continue
        spot = f"{where} {index + 1}行目"
        # 0 人の欄は空欄（住民のいない町は全部が空欄）。下の男女の和と地区の計の照合で確かめる
        values = tuple(0 if not _compact(c) else _integer(c) for c in row[2:6])
        if None in values:
            raise ValueError(f"{spot}: 値が読めません: {name!r}")
        if values[1] + values[2] != values[0]:
            raise ValueError(f"{spot}: 男女の和が人口と合いません: {name!r}")
        if name == f"{CITY_NAME}総計":
            if district or values != add(totals):
                raise ValueError(f"{spot}: 地区の和が全市の計と合いません")
            return values, towns
        if not area and name.endswith("計"):
            if values != add(district):
                raise ValueError(f"{spot}: 町丁の和が地区の計と合いません: {name}")
            totals.append(values)
            district = []
        elif area and _key(name) not in towns:
            towns[_key(name)] = values
            district.append(values)
        else:
            raise ValueError(f"{spot}: 行が想定と違います: {name!r}")
    raise ValueError(f"{where}: 全市の計の行がありません")


# ---- 行の組み立て ----


def _base_row(as_of: date, order: int, row_type: str, name: str) -> dict:
    return {
        "year": str(as_of.year),
        "as_of_date": as_of.isoformat(),
        "row_order": order,
        "city_code": CITY_CODE,
        "city_and_county": CITY_NAME,
        "row_type": row_type,
        "street_address": name,
    }


def build_rows(
    as_of: date, age: tuple, city: list, households: tuple | None, age_url: str, city_url: str
) -> tuple[list[dict], list[dict]]:
    """1 つの時点の (町別人口の行, 年齢別の行)。町丁の和が全市の表と合うことを確かめる。"""
    block_city, towns = age
    summed = [[sum(column) for column in zip(*(values[sex] for _, values in towns))] for sex in range(3)]
    if summed != city or block_city not in (None, city):
        raise ValueError(f"{as_of}: 町丁の和が全市の表と合いません")
    city_households, town_households = None, {}
    if households is not None:
        total, town_households = households
        if list(total[:3]) != [city[sex][-1] for sex in range(3)]:
            raise ValueError(f"{as_of}: 世帯数の表の全市の人口が、年齢の表と合いません")
        city_households = total[3]
    entries = [(ROW_CITY, "", city, city_url, city_households)]
    for name, values in towns:
        other = town_households.get(_key(name))
        matched = other is not None and other[1:3] == (values[1][-1], values[2][-1])
        entries.append((ROW_TOWN, name, values, age_url, other[3] if matched else None))
    population, by_age = [], []
    for order, (row_type, name, values, url, household) in enumerate(entries, 1):
        base = _base_row(as_of, order, row_type, name)
        total, male, female = values
        population.append(
            base
            | {
                "household_total": "" if household is None else str(household),
                "population_total": str(total[-1]),
                "population_male": str(male[-1]),
                "population_female": str(female[-1]),
                "source_url": url,
            }
        )
        for group, low, high, index in [(AGE_TOTAL, None, None, -1)] + [
            (*band, index) for index, band in enumerate(AGE_BANDS)
        ]:
            by_age.append(
                base
                | {
                    "age_group": group,
                    "age_from": "" if low is None else str(low),
                    "age_to": "" if high is None else str(high),
                    "population_total": str(total[index]),
                    "population_male": str(male[index]),
                    "population_female": str(female[index]),
                    "source_url": url,
                }
            )
    return population, by_age


def _write(path: Path, rows: list[dict]) -> None:
    path.write_text("".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows), encoding="utf-8")


def download_town_population(dest_dir: str) -> None:
    """各時点のファイルを取得し、標準キーに正規化した NDJSON を出力する。取り込んだ時点と取得元 URL は source.ndjson に記録する。"""
    dest = Path(dest_dir)
    cache = dest / "files"
    cache.mkdir(parents=True, exist_ok=True)

    for page, package in REGISTRATIONS.items():
        check_license(json.loads(_get(CATALOG_API + package)), page)
    pages = {page: _get(page).decode("utf-8") for page in REGISTRATIONS}
    age_files = age_listing(pages[AGE_PAGE])
    household_files = section_listing(pages[HOUSEHOLD_PAGE], HOUSEHOLD_PAGE, "町名別", "全市及び地区別")
    city_files = section_listing(pages[CITY_PAGE], CITY_PAGE, "全市", "地区別")
    if not age_files:
        raise RuntimeError(f"ファイルが見つかりません: {AGE_PAGE}")
    points = _select_points(set(age_files) - UNUSABLE_AGE_DATES)
    refresh_from = max(age_files).year - REFRESH_YEARS + 1

    books: dict[str, tuple[dict, str]] = {}

    def book(item: dict) -> dict:
        url = item["url"]
        if url not in books:
            path = cache / url.rsplit("/", 1)[-1]
            status = _fetch_file(url, path, item["year"] < refresh_from)
            books[url] = (read_book(path.read_bytes()), status)
        return books[url][0]

    def sheet(item: dict, name: str, where: str) -> list[list]:
        sheets = book(item)
        if item["monthly"] and len(sheets) == 1:
            return next(iter(sheets.values()))
        if name not in sheets:
            raise ValueError(f"{where}: シートがありません: {name}")
        return sheets[name]

    fetched_at = datetime.now(UTC).isoformat()
    entries, population, by_age = [], [], []
    for as_of in points:
        age_item, city_item = age_files[as_of], city_files[as_of]
        age = parse_age(sheet(age_item, "", f"{as_of} 年齢"), as_of, f"{as_of} 年齢")
        city = parse_city(sheet(city_item, str(as_of.month), f"{as_of} 全市"), as_of, f"{as_of} 全市")
        used = [("age", age_item, AGE_PAGE), ("city", city_item, CITY_PAGE)]
        households = None
        if as_of >= FIRST_HOUSEHOLD_DATE:
            item = household_files[as_of]
            where = f"{as_of} 世帯数"
            households = parse_households(sheet(item, f"{as_of.month}月末", where), as_of, where)
            used.append(("household", item, HOUSEHOLD_PAGE))
        rows, ages = build_rows(as_of, age, city, households, age_item["url"], city_item["url"])
        population += rows
        by_age += ages
        for kind, item, page in used:
            entries.append(
                {
                    "kind": kind,
                    "as_of_date": as_of.isoformat(),
                    "page": page,
                    "url": item["url"],
                    "fetched_at": fetched_at,
                    "status": books[item["url"]][1],
                    "row_count": len(rows),
                }
            )
        missing = sum(1 for row in rows if households is not None and not row["household_total"])
        logger.info(f"  {as_of}: {len(rows)} rows, household missing {missing}")
    _write(dest / _OUTPUT_FILENAME, population)
    _write(dest / _AGE_OUTPUT_FILENAME, by_age)
    _write(dest / _SOURCE_FILENAME, entries)
    logger.info(f"  town_population: {len(population)} rows, by_age: {len(by_age)} rows / {len(points)} points")
