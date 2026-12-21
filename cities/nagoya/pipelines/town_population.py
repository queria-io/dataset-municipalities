"""名古屋市「学区別、町丁目(字)別、世帯数、公簿人口(区別)」（各年1月1日現在）のダウンロード。

統計なごや web 版の一覧ページから各年のページをたどり、年ごとに月別の Excel が並ぶ中から
「○年1月1日現在」の1ファイルだけを取り込む。Excel は1ファイルに区ごとのシート（16枚）があり、
各シートは区の合計・学区の合計・町丁目・番（街区）の行が、左の4列のどこに名前があるかで区別される。
ここでは区・学区・町丁目の行を標準キーの行にし、番の行は取り込まない。型変換は dbt 側で行う。

公開済みの年にも訂正が入りうるため、直近 REFRESH_YEARS 年分は毎回取得し直し、
それより古い年は取得済みのファイルを使う。

データソース: 名古屋市 統計なごや web 版「名古屋市の人口」（CC BY 4.0）
https://www.city.nagoya.jp/shisei/toukei/1003703/1003706/1003721/index.html
"""

import json
import logging
import re
import time
import unicodedata
from datetime import UTC, datetime
from html import unescape
from pathlib import Path
from urllib.parse import urljoin
from urllib.request import Request, urlopen

logger = logging.getLogger("pipelines")

USER_AGENT = "dataset-municipalities"

INDEX_URL = "https://www.city.nagoya.jp/shisei/toukei/1003703/1003706/1003721/index.html"

FIRST_YEAR = 2006

# 毎回取得し直す直近の年数
REFRESH_YEARS = 2

# 同一ホストへの連続リクエストの間隔（秒）
REQUEST_INTERVAL = 0.5

# 区名 -> 全国地方公共団体コード（上5桁）
WARD_CODES = {
    "千種区": "23101",
    "東区": "23102",
    "北区": "23103",
    "西区": "23104",
    "中村区": "23105",
    "中区": "23106",
    "昭和区": "23107",
    "瑞穂区": "23108",
    "熱田区": "23109",
    "中川区": "23110",
    "港区": "23111",
    "南区": "23112",
    "守山区": "23113",
    "緑区": "23114",
    "名東区": "23115",
    "天白区": "23116",
}

# 一覧ページの年のページへのリンク
_YEAR_PAGE_RE = re.compile(
    r'<a[^>]*href="([^"]+)"[^>]*>([^<]*学区別、町丁目\(字\)別、世帯数、公簿人口\(区別\)[^<]*)</a>'
)

# 年のページの Excel へのリンク。リンク文言は「令和8年1月1日現在の…」（11月1日などと区別するため、年の直後を1月1日に固定する）
_EXCEL_LINK_RE = re.compile(
    r'<a[^>]*href="([^"]+\.xlsx?)"[^>]*>\s*((?:令和|平成)(?:元|\d+)年1月1日現在)'
)

_ERA_START = {"令和": 2018, "平成": 1988}

# 行の階層。区の合計行は最も左の列、学区は2列目、町丁目は3列目、その下（丁目・字・下記以外・番）は4列目以降に名前がある
LEVEL_WARD, LEVEL_DISTRICT, LEVEL_TOWN, LEVEL_SUB = 0, 1, 2, 3

# 町丁目の下の行のうち、番（街区）の行。「１番」「２７番」など。これは取り込まず、丁目・字・下記以外の行は取り込む
_BLOCK_RE = re.compile(r"[0-9０-９]+番")


def _is_block(name: str) -> bool:
    return _BLOCK_RE.fullmatch(name) is not None

_KEYS = [
    "year",
    "row_order",
    "city_code",
    "city_and_county",
    "area_level",
    "school_district",
    "street_address",
    "household_total",
    "population_total",
    "population_male",
    "population_female",
    "source_url",
]

_SOURCE_FILENAME = "source.ndjson"
_OUTPUT_FILENAME = "town_population.ndjson"


def _get(url: str) -> bytes:
    time.sleep(REQUEST_INTERVAL)
    with urlopen(Request(url, headers={"User-Agent": USER_AGENT}), timeout=120) as resp:
        return resp.read()


def _year_pages(index_html: str) -> list[str]:
    """一覧ページから年のページの URL を返す（新しい年が先）。"""
    pages = []
    for href, _ in _YEAR_PAGE_RE.findall(index_html):
        url = urljoin(INDEX_URL, unescape(href))
        if url not in pages:
            pages.append(url)
    return pages


def _excel_links(page_url: str, page_html: str) -> dict[int, str]:
    """年のページから「○年1月1日現在」の Excel の 西暦 -> URL を返す。"""
    links = {}
    for href, label in _EXCEL_LINK_RE.findall(page_html):
        era, number = re.match(r"(令和|平成)(元|\d+)年", label).groups()
        year = _ERA_START[era] + (1 if number == "元" else int(number))
        links.setdefault(year, urljoin(page_url, unescape(href)))
    return links


def _clean(value) -> str:
    """セルの文字列。全角の空白と前後の空白を除く（内側の空白は区名のそろえ方のため別に扱う）。"""
    if value is None:
        return ""
    return str(value).replace("\u3000", " ").strip()


def _compact(value) -> str:
    return re.sub(r"\s+", "", _clean(value))


def _number(value) -> str:
    """数値のセルを文字列にする。空欄と「-」は空文字（dbt 側で NULL）。"""
    if value is None:
        return ""
    if isinstance(value, bool):
        raise ValueError(f"数値のセルが真偽値です: {value!r}")
    if isinstance(value, (int, float)):
        if float(value) != int(value):
            raise ValueError(f"整数でない数値です: {value!r}")
        return str(int(value))
    text = unicodedata.normalize("NFKC", str(value)).replace(",", "").strip()
    if text in ("", "-", "－", "‐", "―"):
        return ""
    if not re.fullmatch(r"-?\d+", text):
        raise ValueError(f"数値として読めないセルです: {value!r}")
    return text


def _layout(rows: list[list]) -> tuple[int, int, int, int, int]:
    """見出しの行から (データの先頭行, 世帯数・総数・男・女の列) を決める。

    年によって列の位置が違う（名前の列が1〜6列、前年同月の人口と増減の列が右に付く）ので、
    見出しの文字で探す。世帯数の列より左が名前の列。
    """
    household = None
    for index, row in enumerate(rows[:10]):
        cells = [_compact(cell) for cell in row]
        if household is None and "世帯数" in cells:
            household = cells.index("世帯数")
        if household is not None and "総数" in cells:
            total = cells.index("総数")
            if cells[total + 1 : total + 3] != ["男", "女"]:
                raise ValueError(f"総数の右が男・女ではありません: {cells}")
            return index + 1, household, total, total + 1, total + 2
    raise ValueError("世帯数と総数の見出しが見つかりません")


# 名前の列が1列の年（2009年）の行頭の空白の数 -> 階層
_INDENT_LEVELS = {0: LEVEL_WARD, 2: LEVEL_DISTRICT, 6: LEVEL_TOWN}


def _row_level(names: list, ward: str) -> tuple[int, str] | None:
    """名前の列から行の (階層, 名前) を返す。名前が空の行は None。"""
    if len(names) == 1:
        raw = "" if names[0] is None else str(names[0])
        name = _clean(raw)
        if not name:
            return None
        indent = len(raw) - len(raw.lstrip(" "))
        if indent >= 8:
            return LEVEL_SUB, name
        if indent not in _INDENT_LEVELS:
            raise ValueError(f"{ward}: 想定外の字下げ（{indent}）の行です: {raw!r}")
        return _INDENT_LEVELS[indent], name
    cleaned = [_clean(cell) for cell in names]
    filled = [i for i, name in enumerate(cleaned) if name]
    if not filled:
        return None
    if len(filled) != 1:
        raise ValueError(f"{ward}: 名前が複数の列にあります: {cleaned}")
    # 3列目より右は番（街区）の行。2007・2008年は番の名前が5列目にある
    return min(filled[0], LEVEL_SUB), cleaned[filled[0]]


def _record(year, order, ward, level, district, name, values, url) -> dict:
    return {
        "year": str(year),
        "row_order": order,
        "city_code": WARD_CODES[ward],
        "city_and_county": ward,
        "area_level": str(level),
        "school_district": district,
        "street_address": name if level >= LEVEL_TOWN else "",
        "household_total": _number(values[0]),
        "population_total": _number(values[1]),
        "population_male": _number(values[2]),
        "population_female": _number(values[3]),
        "source_url": url,
    }


def _parse_sheet(rows: list[list], ward: str, year: int, url: str, start_order: int) -> list[dict]:
    """1区のシートを標準キーの行に変換する。区・学区・町丁目・町丁目の下の丁目・字の行を残し、番の行は落とす。

    丁目・字の行の町丁は、親の町丁目の名前に子の名前をつなげる（南ケ丘 + １丁目 -> 南ケ丘１丁目）。
    """
    first, household, total, male, female = _layout(rows)

    records = []
    district = town = ""
    seen_ward = False
    for row in rows[first:]:
        row = list(row) + [None] * (female + 1 - len(row))
        found = _row_level(row[:household], ward)
        if found is None:
            continue
        level, name = found
        if level == LEVEL_SUB and _is_block(name):
            continue
        values = [row[household], row[total], row[male], row[female]]
        if level == LEVEL_WARD and _compact(name) != ward and not any(_clean(v) for v in values):
            continue  # 表の下の注記（数値の列が空）
        if level == LEVEL_WARD:
            if _compact(name) != ward:
                raise ValueError(f"{ward}: シートの区の行が {name!r} です")
            if seen_ward:
                raise ValueError(f"{ward}: 区の合計行が2行あります")
            seen_ward = True
            district = town = ""
        elif not seen_ward:
            raise ValueError(f"{ward}: 区の合計行より前に {name!r} の行があります")
        elif level == LEVEL_DISTRICT:
            district, town = name, ""
        elif not district:
            raise ValueError(f"{ward}: 学区の行より前に町丁目 {name!r} の行があります")
        elif level == LEVEL_TOWN:
            town = name
        elif not town:
            raise ValueError(f"{ward}: 町丁目の行より前に {name!r} の行があります")
        else:
            name = town + name
        records.append(_record(year, start_order + len(records), ward, level, district, name, values, url))
    if not seen_ward:
        raise ValueError(f"{ward}: 区の合計行がありません")
    return records


def _parse_flat(town_rows: list[list], total_rows: list[list], year: int, url: str) -> list[dict]:
    """2006年の形（シート「町丁目別」と「学区計」）を標準キーの行に変換する。

    「町丁目別」は全区が1枚で、区と学区の名前は最初の行にだけある。区と学区の合計は
    「学区計」にあり、区の名前は「区」を除いた形（千種）。
    """
    ward_totals: dict[str, list] = {}
    district_totals: dict[tuple[str, str], list] = {}
    ward = ""
    for row in total_rows[2:]:
        row = list(row) + [None] * (7 - len(row))
        if _clean(row[0]):
            ward = _compact(row[0]) + "区"
            ward_totals[ward] = row[3:7]
        elif _clean(row[2]):
            key = (ward, _clean(row[2]))
            if key in district_totals and district_totals[key] != row[3:7]:
                raise ValueError(f"{year}: {key} の学区の合計が2行あり、値が違います")
            district_totals[key] = row[3:7]

    records: list[dict] = []
    ward = district = town = ""
    order = 0
    for row in town_rows[2:]:
        row = list(row) + [None] * (7 - len(row))
        if _clean(row[0]):
            ward, district, town = _compact(row[0]), "", ""
            if ward not in WARD_CODES:
                raise ValueError(f"{year}: 区として読めません: {row[0]!r}")
            order += 1
            records.append(_record(year, order, ward, LEVEL_WARD, "", ward, ward_totals[ward], url))
        if _clean(row[1]):
            district, town = _clean(row[1]), ""
            order += 1
            records.append(
                _record(year, order, ward, LEVEL_DISTRICT, district, district, district_totals[ward, district], url)
            )
        raw = "" if row[2] is None else str(row[2])
        name = _clean(raw)
        if not name:
            continue
        if not district:
            raise ValueError(f"{year}: {ward} の学区の行より前に町丁目 {name!r} の行があります")
        if raw.startswith(" "):  # 町丁目の下の行（行頭が空白）
            if _is_block(name):
                continue
            if not town:
                raise ValueError(f"{year}: {ward} の町丁目の行より前に {name!r} の行があります")
            level, name = LEVEL_SUB, town + name
        else:
            level, town = LEVEL_TOWN, name
        order += 1
        records.append(_record(year, order, ward, level, district, name, row[3:7], url))
    unused = set(district_totals) - {(r["city_and_county"], r["school_district"]) for r in records}
    if unused:
        raise ValueError(f"{year}: 町丁目のない学区があります: {sorted(unused)}")
    return records


def _sheets(path: Path):
    """Excel の (シート名, 行のリスト) を順に返す。.xls は xlrd、.xlsx は openpyxl で読む。"""
    if path.suffix == ".xls":
        import xlrd

        book = xlrd.open_workbook(path)
        for sheet in book.sheets():
            yield sheet.name, [sheet.row_values(i) for i in range(sheet.nrows)]
    else:
        import openpyxl

        book = openpyxl.load_workbook(path, read_only=True, data_only=True)
        try:
            for sheet in book.worksheets:
                yield sheet.title, [list(row) for row in sheet.iter_rows(values_only=True)]
        finally:
            book.close()


def _parse(path: Path, year: int, url: str) -> list[dict]:
    """1年分の Excel を標準キーの行に変換する。16区がそろわなければエラーにする。"""
    sheets = list(_sheets(path))
    if [name for name, _ in sheets] == ["町丁目別", "学区計"]:
        records = _parse_flat(sheets[0][1], sheets[1][1], year, url)
        wards = {record["city_and_county"] for record in records}
        if wards != set(WARD_CODES):
            raise ValueError(f"{year}: 16区がそろいません: {sorted(wards)}")
        return [{key: record[key] for key in _KEYS} for record in records]

    records = []
    wards = []
    for sheet_name, rows in sheets:
        ward = _compact(sheet_name)
        if ward not in WARD_CODES:
            raise ValueError(f"{year}: 区として読めないシート名です: {sheet_name!r}")
        wards.append(ward)
        records.extend(_parse_sheet(rows, ward, year, url, len(records) + 1))
    if sorted(wards) != sorted(WARD_CODES):
        raise ValueError(f"{year}: 16区がそろいません: {wards}")
    return [{key: record[key] for key in _KEYS} for record in records]


def download_town_population(dest_dir: str) -> None:
    """各年1月1日現在の Excel を取得し、標準キーに正規化した NDJSON を出力する。

    取り込んだ年と取得元 URL は source.ndjson に記録する。
    """
    dest = Path(dest_dir)
    cache = dest / "excel"
    cache.mkdir(parents=True, exist_ok=True)

    pages = _year_pages(_get(INDEX_URL).decode("utf-8"))
    if not pages:
        raise RuntimeError(f"年のページが見つかりません: {INDEX_URL}")

    # 年のページから 西暦 -> Excel の URL。1ページに複数年（平成18〜20年）が入る
    sources: dict[int, str] = {}
    for page in pages:
        for year, url in _excel_links(page, _get(page).decode("utf-8")).items():
            if year >= FIRST_YEAR:
                sources.setdefault(year, url)
    years = sorted(sources)
    if not years or years[0] != FIRST_YEAR or years != list(range(FIRST_YEAR, years[-1] + 1)):
        raise RuntimeError(f"年が連続していません: {years}")
    refresh_from = years[-REFRESH_YEARS]
    logger.info(f"  years: {years[0]}-{years[-1]}")

    fetched_at = datetime.now(UTC).isoformat()
    entries = []
    records = []

    for year in years:
        url = sources[year]
        path = cache / f"{year}{Path(url).suffix}"
        if path.exists() and year < refresh_from:
            status = "cached"
        else:
            path.write_bytes(_get(url))
            status = "downloaded"

        parsed = _parse(path, year, url)
        records.extend(parsed)
        entries.append(
            {
                "year": str(year),
                "url": url,
                "fetched_at": fetched_at,
                "status": status,
                "row_count": len(parsed),
            }
        )
        logger.info(f"  {year}: {len(parsed)} rows ({status})")

    with (dest / _OUTPUT_FILENAME).open("w", encoding="utf-8") as f:
        for record in records:
            f.write(json.dumps(record, ensure_ascii=False) + "\n")

    with (dest / _SOURCE_FILENAME).open("w", encoding="utf-8") as f:
        for entry in entries:
            f.write(json.dumps(entry, ensure_ascii=False) + "\n")

    logger.info(f"  town_population: {len(records)} rows / {len(entries)} years")
