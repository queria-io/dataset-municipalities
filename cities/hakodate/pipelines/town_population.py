"""函館市「町別人口表」「町別5歳階級別人口表」のダウンロード。

函館市の「函館市の人口【住民基本台帳人口】」の今年のページと過去のページ（クリエイティブ・コモンズ表示 2.1 日本ライセンス）から、
住民基本台帳による町丁別の人口を取り込む。

- 今年のページには、月末ごとの Excel が 1 つずつある（ファイル名は「令和の年 2 桁 + 月 2 桁」。訂正版は「_syuusei」が付く）。
  1 つのファイルに、町別人口表（世帯数・男女別人口）と町別 5 歳階級別人口表（総数・男・女の 3 シート）がある。
- 過去のページには、年ごとの Excel（町別人口表は tyoubetu<年>、町別 5 歳階級別人口表は tyoubetunenrei<年>）がある。
  月ごとに 1 シート（2023 年からの年齢別は、総数・男・女の 3 シート）。
- 町別人口表は、支所（本庁を含む）ごとに町丁の行が並び、その後ろに支所の「管内分」の行、最後に全市の「計」の行がある。
  2005 年からは 4 段組みで、左の段から順に上から読む。
- 年齢別の表は、支所ごとに「管内計」の行が先で、町丁の行が続く。全市の「総数」の行は最初にある。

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
from datetime import UTC, date, datetime
from pathlib import Path
from urllib.parse import urljoin
from urllib.request import Request, urlopen

import openpyxl
import xlrd

logger = logging.getLogger(__name__)

USER_AGENT = "dataset-municipalities"

SITE = "https://www.city.hakodate.hokkaido.jp"
CURRENT_PAGE = SITE + "/docs/2015020600107/"
PAST_PAGE = SITE + "/docs/2015020600084/"
# 両方のページの本文に、この文（NFKC・空白なしで比べる）とライセンスへのリンクが無ければ止める
LICENSE_SENTENCE = "このページの本文とデータはクリエイティブ・コモンズ表示2.1日本ライセンスの下に提供されています。"
LICENSE_URL = "http://creativecommons.org/licenses/by/2.1/jp/"

# 毎回取得し直す、過去のページの年（直近の年から数える）の数。今年のページのファイルは毎回取得し直す
REFRESH_YEARS = 2
REQUEST_INTERVAL = 1.0
RETRIES = 5

CITY_CODE = "01202"
CITY_NAME = "函館市"

ROW_CITY = "市"
ROW_BRANCH = "支所"
ROW_TOWN = "町丁"

AGE_TOTAL = "総数"
AGE_BANDS: list[tuple[str, int, int | None]] = [
    (f"{low}～{low + 4}歳", low, low + 4) for low in range(0, 90, 5)
] + [("90歳以上", 90, None)]

# 年齢別の表の見出し（NFKC・空白なし）。列の位置は固定
_AGE_HEADER = (
    ["町名", "総数", "年少人口", "", "0~4", "5~9", "10~14", "生産年齢人口", "", "15~19", "20~24", "25~29", "30~34"]
    + ["35~39", "40~44", "45~49", "50~54", "55~59", "60~64", "老年人口", "", "65~69", "70~74", "75~79", "80~84"]
    + ["85~89", "90以上"]
)
# 人数の列（割合の列は読まない）: 総数、年少人口、0〜14 歳の 3 列、生産年齢人口、15〜64 歳の 10 列、老年人口、65 歳以上の 6 列
_AGE_COLUMNS = [1, 2, 4, 5, 6, 7, *range(9, 19), 19, *range(21, 27)]
_BAND_INDEXES = [2, 3, 4, *range(6, 16), *range(17, 23)]
_SUBTOTAL_INDEXES = {1: range(2, 5), 5: range(6, 16), 16: range(17, 23)}

_VALUE_KEYS = ("household_total", "population_total", "population_male", "population_female")

_SOURCE_FILENAME = "source.ndjson"
_OUTPUT_FILENAME = "town_population.ndjson"
_AGE_OUTPUT_FILENAME = "town_population_by_age.ndjson"


class SourceError(ValueError):
    """原典の数値が合わない（内訳の和と合計、男女の和、年齢別の表との照合）。"""


# ---- 取得 ----


def _context() -> ssl.SSLContext | None:
    """certifi があればその CA で検証する（無ければ標準の設定）。"""
    try:
        import certifi
    except ImportError:
        return None
    return ssl.create_default_context(cafile=certifi.where())


_next_request = 0.0


def _get(url: str) -> bytes:
    """URL の中身。リクエストは REQUEST_INTERVAL 秒以上空け、失敗したら取り直す。"""
    global _next_request
    for attempt in range(RETRIES):
        time.sleep(max(0.0, _next_request - time.monotonic()))
        _next_request = time.monotonic() + REQUEST_INTERVAL
        try:
            with urlopen(Request(url, headers={"User-Agent": USER_AGENT}), timeout=300, context=_context()) as resp:
                body = resp.read()
                length = resp.headers.get("Content-Length")
            if length is not None and len(body) != int(length):
                raise OSError(f"{url}: 途中で切れています（{len(body)} / {length} バイト）")
            return body
        except (OSError, http.client.HTTPException) as error:
            if attempt == RETRIES - 1:
                raise
            logger.warning(f"  retry {url}: {error}")
            time.sleep(2 * (attempt + 1))
    raise AssertionError("unreachable")


def _fetch_file(url: str, path: Path, cached: bool) -> str:
    """ファイルを path に置く。cached で path があれば取得しない。Excel でない中身（エラーページなど）は失敗にする。"""
    if cached and path.exists():
        return "cached"
    body = _get(url)
    magic = b"PK" if url.endswith(".xlsx") else b"\xd0\xcf\x11\xe0"
    if not body.startswith(magic):
        raise OSError(f"{url}: Excel のファイルではありません")
    path.write_bytes(body)
    return "downloaded"


# ---- ページの読み取り ----


def _compact(value) -> str:
    """全角を半角にそろえ、空白（全角を含む）をすべて除く。"""
    return re.sub(r"\s+", "", unicodedata.normalize("NFKC", "" if value is None else str(value)))


def check_license(page: str, url: str) -> None:
    text = _compact(html.unescape(re.sub(r"<[^>]+>", "", page)))
    if _compact(LICENSE_SENTENCE) not in text or f'href="{LICENSE_URL}"' not in page:
        raise RuntimeError(f"{url}: ライセンス（CC BY 2.1 JP）の表示が見つかりません")


def _month_end(year: int, month: int) -> date:
    return date(year, month, calendar.monthrange(year, month)[1])


def _file_year(tag: str) -> int:
    """過去のページのファイル名の年（「14」は平成 14 年、「R1」は令和元年）。"""
    return 2018 + int(tag[1:]) if tag.startswith("R") else 1988 + int(tag)


def listing(current: str, past: str) -> tuple[dict[date, dict], dict[date, dict]]:
    """時点 -> ファイル。町別人口表と、町別 5 歳階級別人口表の 2 つを返す。"""
    town: dict[date, dict] = {}
    age: dict[date, dict] = {}

    def add(files: dict, as_of: date, item: dict) -> None:
        if files.get(as_of, item) != item:
            raise ValueError(f"{as_of}: ファイルが複数あります: {files[as_of]['url']} / {item['url']}")
        files[as_of] = item

    for href in re.findall(r'href="([^"]+)"', past):
        name = href.rsplit("_files_", 1)[-1].rsplit("/", 1)[-1]
        if not name.startswith("tyoubetu"):
            continue
        match = re.fullmatch(r"tyoubetu(nenrei)?(R?\d+)\.xlsx?", name)
        if not match:
            raise ValueError(f"{PAST_PAGE}: 想定にないファイル名です: {name}")
        year = _file_year(match[2])
        item = {"url": urljoin(PAST_PAGE, href), "page": PAST_PAGE, "year": year, "monthly": False}
        for month in range(1, 13):
            add(age if match[1] else town, _month_end(year, month), item)
    for href in re.findall(r'href="([^"]+\.xls)"', current):
        match = re.fullmatch(r"(\d\d)(\d\d)(?:_syuusei)?\.xls", href.rsplit("/", 1)[-1])
        if not match:
            continue
        year, month = 2018 + int(match[1]), int(match[2])
        item = {"url": urljoin(CURRENT_PAGE, href), "page": CURRENT_PAGE, "year": year, "monthly": True}
        add(town, _month_end(year, month), item)
        add(age, _month_end(year, month), item)
    if set(town) != set(age):
        raise ValueError(f"町別人口表と年齢別の表の時点が違います: {sorted(set(town) ^ set(age))}")
    return town, age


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
    """シート名（NFKC・空白なし） -> 行。"""
    if data.startswith(b"PK"):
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


def _is_branch(name: str) -> bool:
    return name == "本庁" or name.endswith("支所")


def _sheet_date(rows: list[list], where: str) -> date:
    for row in rows[:3]:
        for cell in row:
            match = re.search(r"(平成|令和)(元|\d+)年(?:\(\d{4}年\))?(\d{1,2})月末", _compact(cell))
            if match:
                year = {"平成": 1988, "令和": 2018}[match[1]] + (1 if match[2] == "元" else int(match[2]))
                return _month_end(year, int(match[3]))
    raise ValueError(f"{where}: シートの日付がありません")


def parse_town(rows: list[list], as_of: date, where: str) -> tuple[list[int], list[tuple]]:
    """町別人口表。(全市の値, [(支所, 値, [(町丁, 値)])])。値は世帯数・人口・男・女。"""
    if _sheet_date(rows, where) != as_of:
        raise ValueError(f"{where}: シートの日付が時点 {as_of} と違います")
    head = next((i for i, row in enumerate(rows) if row and _compact(row[0]) == "町名"), None)
    if head is None:
        raise ValueError(f"{where}: 見出しがありません")
    groups = [c for c, cell in enumerate(rows[head]) if _compact(cell) == "町名"]
    for column in groups:
        labels = [_compact(c) for c in rows[head][column : column + 3]]
        sub = [_compact(c) for c in rows[head + 1][column + 2 : column + 5]]
        if labels != ["町名", "世帯数", "人口"] or sub not in (["総数", "男", "女"], ["計", "男", "女"]):
            raise ValueError(f"{where}: 見出しが想定と違います: {labels + sub}")
    branches: list[tuple] = []
    towns: list[tuple] = []
    label = None
    for column in groups:
        for index in range(head + 2, len(rows)):
            row = list(rows[index]) + [""] * (column + 5)
            name = _compact(row[column])
            values = [_integer(v) for v in row[column + 1 : column + 5]]
            spot = f"{where} {index + 1}行目"
            if all(v is None for v in values):
                if any(_compact(v) for v in row[column + 1 : column + 5]) or (name and not _is_branch(name)):
                    raise ValueError(f"{spot}: 値が読めません: {name!r}")
                label = name or label
                continue
            if not name or None in values:
                raise ValueError(f"{spot}: 行が想定と違います: {name!r} {values}")
            if name == "管内分":
                if label is None:
                    raise ValueError(f"{spot}: 支所の名前がありません")
                branches.append((label, values, towns))
                towns, label = [], None
            elif name == "計":
                # これより後ろは、外国人の内数や人口動態などの表
                if towns or label:
                    raise ValueError(f"{spot}: 支所の「管内分」の行がない町丁があります")
                return values, branches
            elif label is not None:
                raise ValueError(f"{spot}: 「管内分」の行がありません: {label}")
            else:
                towns.append((name, values))
    raise ValueError(f"{where}: 全市の「計」の行がありません")


def parse_age(rows: list[list], where: str) -> tuple[list[int], list[tuple]]:
    """町別 5 歳階級別人口表の 1 シート。(全市の値, [(支所, 値, [(町丁, 値)])])。値は _AGE_COLUMNS の順。"""
    city = None
    branches: list[tuple] = []
    label = None
    headers = 0
    for index, raw in enumerate(rows):
        row = list(raw) + [""] * 27
        spot = f"{where} {index + 1}行目"
        name = _compact(row[0])
        if name == "町名":
            header = [_compact(c) for c in row[:27]]
            header[7] = header[7].replace("生産年齢人口", "生産年齢").replace("生産年齢", "生産年齢人口")
            if header != _AGE_HEADER:
                raise ValueError(f"{spot}: 見出しが想定と違います: {header}")
            headers += 1
            continue
        values = [_integer(row[c]) for c in _AGE_COLUMNS]
        if all(v is None for v in values):
            # 割合の行と、2 行に分かれた支所の名前の行
            if name and not _is_branch(name):
                raise ValueError(f"{spot}: 値が読めません: {name!r}")
            label = name or label
            continue
        if not name or None in values or not headers:
            raise ValueError(f"{spot}: 行が想定と違います: {name!r}")
        match = re.fullmatch(r"(本庁|.+支所)?管内計", name)
        if name == "総数":
            if city is not None:
                raise ValueError(f"{spot}: 総数の行が複数あります")
            city = values
        elif match:
            branch = match[1] or label
            if branch is None:
                raise ValueError(f"{spot}: 支所の名前がありません")
            branches.append((branch, values, []))
            label = None
        elif label is not None or not branches:
            raise ValueError(f"{spot}: 「管内計」の行がありません: {name!r}")
        else:
            branches[-1][2].append((name, values))
    if city is None or not branches:
        raise ValueError(f"{where}: 総数の行か支所の行がありません")
    return city, branches


# ---- 検査と行の組み立て ----


def _entries(tree: tuple, where: str) -> list[tuple[str, str, list[int]]]:
    """(行の区分, 名前, 値) を、全市、支所、その町丁の順に並べる。町丁の和が支所、支所の和が全市と合うことを確かめる。"""
    city, branches = tree

    def total(items: list[list[int]]) -> list[int]:
        return [sum(column) for column in zip(*items)]

    entries = [(ROW_CITY, "", city)]
    for branch, values, towns in branches:
        if not towns or total([v for _, v in towns]) != values:
            raise SourceError(f"{where}: {branch} の町丁の和が支所の行と合いません")
        entries.append((ROW_BRANCH, branch, values))
        entries += [(ROW_TOWN, name, v) for name, v in towns]
    if total([values for _, values, _ in branches]) != city:
        raise SourceError(f"{where}: 支所の和が全市の行と合いません")
    names = [name for _, name, _ in entries]
    if len(set(names)) != len(names):
        raise SourceError(f"{where}: 同じ名前の行が複数あります")
    return entries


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


def population_rows(tree: tuple, as_of: date, url: str, where: str) -> list[dict]:
    rows = []
    for order, (row_type, name, values) in enumerate(_entries(tree, where), 1):
        if values[2] + values[3] != values[1]:
            raise SourceError(f"{where}: {name or CITY_NAME} の男女の和が人口と合いません")
        rows.append(
            _base_row(as_of, order, row_type, name)
            | dict(zip(_VALUE_KEYS, map(str, values)))
            | {"source_url": url}
        )
    return rows


def age_rows(trees: dict[str, tuple], population: list[dict], as_of: date, url: str, where: str) -> list[dict]:
    """trees はシートの区分（総数。2023 年からは男・女も） -> parse_age の結果。
    町丁の総数・男・女が、同じ時点の町別人口表と一致することも確かめる。"""
    if set(trees) not in ({"総数"}, {"総数", "男", "女"}):
        raise ValueError(f"{where}: 年齢別のシートが想定と違います: {sorted(trees)}")
    tables = {}
    for sex, tree in trees.items():
        entries = _entries(tree, f"{where} {sex}")
        for _, name, values in entries:
            if sum(values[i] for i in _BAND_INDEXES) != values[0] or any(
                values[i] != sum(values[j] for j in ages) for i, ages in _SUBTOTAL_INDEXES.items()
            ):
                raise SourceError(f"{where} {sex}: {name or CITY_NAME} の年齢の和が合いません")
        tables[sex] = {(row_type, name): values for row_type, name, values in entries}
    keys = [(row["row_type"], row["street_address"]) for row in population]
    for sex, column in (("総数", "population_total"), ("男", "population_male"), ("女", "population_female")):
        if sex not in tables:
            continue
        if {k: v[0] for k, v in tables[sex].items()} != {k: int(r[column]) for k, r in zip(keys, population)}:
            raise SourceError(f"{where} {sex}: 町別人口表と行か人数が合いません")
    rows = []
    for order, (row_type, name) in enumerate(keys, 1):
        for group, low, high, index in [(AGE_TOTAL, None, None, 0)] + [
            (*band, index) for band, index in zip(AGE_BANDS, _BAND_INDEXES)
        ]:
            total, male, female = [
                tables[sex][row_type, name][index] if sex in tables else None for sex in ("総数", "男", "女")
            ]
            if male is not None and male + female != total:
                raise SourceError(f"{where}: {name or CITY_NAME} の {group} の男女の和が合いません")
            rows.append(
                _base_row(as_of, order, row_type, name)
                | {
                    "age_group": group,
                    "age_from": "" if low is None else str(low),
                    "age_to": "" if high is None else str(high),
                    "population_total": str(total),
                    "population_male": "" if male is None else str(male),
                    "population_female": "" if female is None else str(female),
                    "source_url": url,
                }
            )
    return rows


def parse_point(as_of: date, town_item: dict, town_book: dict, age_item: dict, age_book: dict) -> tuple[list, list]:
    """1 つの時点の (町別人口の行, 年齢別の行)。"""
    month = f"{as_of.month}月末"
    town_sheet = "町別人口表" if town_item["monthly"] else month
    where = f"{as_of}"
    if town_sheet not in town_book:
        raise ValueError(f"{where}: シートがありません: {town_sheet}")
    trees = {}
    for name, sheet in age_book.items():
        pattern = r"町別5歳階級\((総数|男|女)\)" if age_item["monthly"] else month + r"(?:\((総数|男|女)\))?"
        match = re.fullmatch(pattern, name)
        if match:
            trees[match[1] or AGE_TOTAL] = parse_age(sheet, f"{where} {name}")
    population = population_rows(
        parse_town(town_book[town_sheet], as_of, f"{where} 町別人口表"), as_of, town_item["url"], f"{where} 町別人口表"
    )
    return population, age_rows(trees, population, as_of, age_item["url"], f"{where} 年齢別")


def parse_points(points, parse) -> dict[date, tuple]:
    """取り込む時点を読む。最新の時点の原典の数値が合わないときは、その時点を使わず、ひとつ前を最新の時点にする。
    それも合わなければ止まる。最新でない時点の誤りは、そのまま止まる。"""
    points = sorted(points)
    for skipped in (0, 1):
        available = points[: len(points) - skipped]
        selected = _select_points(available)
        latest = selected[-1]
        try:
            last = parse(latest)
        except SourceError as error:
            if skipped:
                raise
            logger.warning(f"  {latest}: 使わない（{error}）")
            continue
        return {as_of: parse(as_of) for as_of in selected[:-1]} | {latest: last}
    raise AssertionError("unreachable")


def _write(path: Path, rows: list[dict]) -> None:
    path.write_text("".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows), encoding="utf-8")


def download_town_population(dest_dir: str) -> None:
    """各時点のファイルを取得し、標準キーに正規化した NDJSON を出力する。取り込んだ時点と取得元 URL は source.ndjson に記録する。"""
    dest = Path(dest_dir)
    cache = dest / "files"
    cache.mkdir(parents=True, exist_ok=True)

    pages = {}
    for url in (CURRENT_PAGE, PAST_PAGE):
        pages[url] = _get(url).decode("utf-8")
        check_license(pages[url], url)
    town_files, age_files = listing(pages[CURRENT_PAGE], pages[PAST_PAGE])
    if not town_files:
        raise RuntimeError(f"ファイルが見つかりません: {PAST_PAGE}")
    refresh_from = max(town_files).year - REFRESH_YEARS + 1

    books: dict[str, tuple[dict, str]] = {}

    def book(item: dict) -> dict:
        url = item["url"]
        if url not in books:
            path = cache / url.rsplit("_files_", 1)[-1].rsplit("/", 1)[-1]
            status = _fetch_file(url, path, not item["monthly"] and item["year"] < refresh_from)
            books[url] = (read_book(path.read_bytes()), status)
        return books[url][0]

    def parse(as_of: date) -> tuple[list, list]:
        town, age = town_files[as_of], age_files[as_of]
        return parse_point(as_of, town, book(town), age, book(age))

    parsed = parse_points(town_files, parse)
    fetched_at = datetime.now(UTC).isoformat()
    entries, population, by_age = [], [], []
    for as_of, (rows, ages) in sorted(parsed.items()):
        population += rows
        by_age += ages
        for kind, item, count in (("population", town_files[as_of], len(rows)), ("age", age_files[as_of], len(ages))):
            entries.append(
                {
                    "kind": kind,
                    "as_of_date": as_of.isoformat(),
                    "page": item["page"],
                    "url": item["url"],
                    "fetched_at": fetched_at,
                    "status": books[item["url"]][1],
                    "row_count": count,
                }
            )
        logger.info(f"  {as_of}: population {len(rows)} rows, age {len(ages)} rows")
    _write(dest / _OUTPUT_FILENAME, population)
    _write(dest / _AGE_OUTPUT_FILENAME, by_age)
    _write(dest / _SOURCE_FILENAME, entries)
    logger.info(f"  town_population: {len(population)} rows, by_age: {len(by_age)} rows / {len(parsed)} points")
