"""水戸市「住民基本台帳人口」の町丁別の世帯数・男女別人口と年齢別人口のダウンロード。

水戸市オープンデータライブラリ（クリエイティブ・コモンズ表示 2.1 日本ライセンス）の
「町丁別年齢別人口」の Excel を取り込む。

- 1 つの Excel が 1 時点で、町丁ごとに 男・女・計 の 3 行。列は 総数・0～14・15～64・65～ と 1 歳ごと
  （上限は「100-」や「114-」のように開いた階級）。先頭の「総数」の 3 行が全市の合計
- Excel に世帯数の列は無い。全市の世帯数は、掲載ページの時点ごとの表（区分・世帯数・総数・男・女）から取り、
  表の総数・男・女が Excel の全市の行と同じことを確かめる。町丁の世帯数は NULL

各年の 1 月 1 日に最も近い時点と最新の時点を取り込む。型変換は dbt 側で行う。
最新の時点の Excel が検査に通らないときは、その時点を使わず、次に新しい時点を最新にする。2 つ続けば止まる。
"""

import io
import json
import logging
import re
import ssl
import threading
import time
import unicodedata
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, date, datetime
from html import unescape
from pathlib import Path
from urllib.parse import urljoin
from urllib.request import Request, urlopen

logger = logging.getLogger(__name__)

USER_AGENT = "dataset-municipalities"

SITE = "https://www.city.mito.lg.jp"
DATA_PAGE = SITE + "/site/open-data/3574.html"
CATEGORY_PAGE = SITE + "/site/open-data/list100-437.html"
LIBRARY_PAGE = SITE + "/site/open-data/"
ABOUT_PAGE = SITE + "/site/open-data/3945.html"
LICENSE_URL = "http://creativecommons.org/licenses/by/2.1/jp/"

# ライセンスを確かめる文（NFKC・空白なしで比べる）
LIBRARY_TITLE = "水戸市オープンデータライブラリ"
LICENSE_SENTENCE = "このライブラリに掲載している内容につきましては、クリエイティブコモンズ表示2.1日本ライセンス"
TERMS_LABEL = "水戸市オープンデータ利用規約"
# データのページの説明。説明文に書く「外国人を含む」の根拠
FOREIGNERS_SENTENCE = "住民基本台帳人口(外国人を含む)"

CITY_CODE = "08201"
CITY_NAME = "水戸市"

WORKERS = 3
REQUEST_INTERVAL = 1.0
RETRIES = 5
REFRESH_YEARS = 2

ROW_CITY = "市"
ROW_TOWN = "町丁"

AGE_TOTAL = "総数"
# 出力する年齢は 0～99 歳の 1 歳ごとと 100 歳以上
AGE_TOP = 100
AGE_LAYOUT: list[tuple[str, int, int | None]] = [(f"{age}歳", age, age) for age in range(AGE_TOP)] + [
    (f"{AGE_TOP}歳以上", AGE_TOP, None)
]

_ERA_START = {"令和": 2018, "平成": 1988}
_DATE = r"(令和|平成)(元|\d+)年(\d{1,2})月(\d{1,2})日"

_SOURCE_FILENAME = "source.ndjson"
_OUTPUT_FILENAME = "town_population.ndjson"
_AGE_OUTPUT_FILENAME = "town_population_by_age.ndjson"


# ---- 取得 ----


def _context() -> ssl.SSLContext | None:
    """certifi があればその CA で検証する（無ければ標準の設定）。"""
    try:
        import certifi
    except ImportError:
        return None
    return ssl.create_default_context(cafile=certifi.where())


_rate_lock = threading.Lock()
_next_request = 0.0


def _wait_turn() -> None:
    """リクエストを始める間隔を REQUEST_INTERVAL 秒以上空ける（スレッドをまたいで）。"""
    global _next_request
    with _rate_lock:
        now = time.monotonic()
        start = max(now, _next_request)
        _next_request = start + REQUEST_INTERVAL
    if start > now:
        time.sleep(start - now)


def _get(url: str) -> bytes:
    """URL の中身。失敗したら取り直す。Content-Length より短ければ失敗にする。"""
    for attempt in range(RETRIES):
        _wait_turn()
        try:
            with urlopen(Request(url, headers={"User-Agent": USER_AGENT}), timeout=120, context=_context()) as resp:
                body = resp.read()
                length = resp.headers.get("Content-Length")
            if length is not None and len(body) != int(length):
                raise OSError(f"{url}: 途中で切れています（{len(body)} / {length} バイト）")
            return body
        except OSError as error:
            if attempt == RETRIES - 1:
                raise
            logger.warning(f"  retry {url}: {error}")
            time.sleep(2 * (attempt + 1))
    raise AssertionError("unreachable")


# ---- ライセンスとリンク ----


def _compact(value: str) -> str:
    """全角を半角にそろえ（NFKC）、空白（全角を含む）をすべて除く。"""
    return re.sub(r"\s+", "", unicodedata.normalize("NFKC", value))


def _text(html: str) -> str:
    return _compact(unescape(re.sub(r"<[^>]+>", "", html)))


def _anchors(html: str, base: str) -> list[tuple[str, str]]:
    """（絶対 URL, リンクの文字）。"""
    return [
        (urljoin(base, unescape(href)), _text(label))
        for href, label in re.findall(r'<a\b[^>]*?href="([^"]*)"[^>]*>(.*?)</a>', html, re.S)
    ]


def _date(era: str, year: str, month: str, day: str) -> date:
    return date(_ERA_START[era] + (1 if year == "元" else int(year)), int(month), int(day))


def check_library(html: str) -> None:
    """オープンデータの入口が、オープンデータライブラリであること。"""
    title = re.search(r"<title>(.*?)</title>", html, re.S)
    if not title or LIBRARY_TITLE not in _text(title[1]):
        raise RuntimeError(f"{LIBRARY_PAGE}: 題名に「{LIBRARY_TITLE}」がありません")


def check_category(html: str) -> None:
    """ライブラリの「人口及び世帯数」の一覧に、データのページが載っていること。"""
    if not any(link == DATA_PAGE for link, _ in _anchors(html, CATEGORY_PAGE)):
        raise RuntimeError(f"{CATEGORY_PAGE}: {DATA_PAGE} へのリンクがありません")


def terms_url(html: str) -> str:
    """ライブラリの説明のページに表示 2.1 日本ライセンスの表示があることを確かめ、利用規約の PDF の URL を返す。"""
    if LICENSE_SENTENCE not in _text(html):
        raise RuntimeError(f"{ABOUT_PAGE}: 「{LICENSE_SENTENCE}」が見つかりません")
    anchors = _anchors(html, ABOUT_PAGE)
    if not any(link == LICENSE_URL for link, _ in anchors):
        raise RuntimeError(f"{ABOUT_PAGE}: {LICENSE_URL} へのリンクがありません")
    found = {link for link, label in anchors if label.startswith(TERMS_LABEL) and link.endswith(".pdf")}
    if len(found) != 1:
        raise RuntimeError(f"{ABOUT_PAGE}: 利用規約の PDF のリンクが 1 つではありません: {sorted(found)}")
    return found.pop()


def check_terms(text: str, url: str) -> None:
    """利用規約の PDF に、ライセンスの URL があること（和文は PDF の字形の都合で文字を取り出せない）。"""
    if LICENSE_URL.removeprefix("http://") not in re.sub(r"\s+", "", text):
        raise RuntimeError(f"{url}: 利用規約に {LICENSE_URL} がありません")


def _pdf_text(data: bytes) -> str:
    import pypdf

    return "".join(page.extract_text() for page in pypdf.PdfReader(io.BytesIO(data)).pages)


def listing(html: str) -> dict[date, str]:
    """時点 -> 町丁別年齢別人口の Excel の URL。"""
    if FOREIGNERS_SENTENCE not in _text(html):
        raise RuntimeError(f"{DATA_PAGE}: 「{FOREIGNERS_SENTENCE}」が見つかりません")
    found: dict[date, str] = {}
    for url, label in _anchors(html, DATA_PAGE):
        if not label.startswith("町丁別年齢別人口"):
            continue
        match = re.match(rf"町丁別年齢別人口\({_DATE}現在\)", label)
        if not match or not url.endswith((".xlsx", ".xls")):
            raise RuntimeError(f"{DATA_PAGE}: リンクの時点が読めません: {label!r} {url}")
        as_of = _date(*match.groups())
        if found.setdefault(as_of, url) != url:
            raise RuntimeError(f"{DATA_PAGE}: {as_of} のファイルが 2 つあります: {found[as_of]} {url}")
    if not found:
        raise RuntimeError(f"{DATA_PAGE}: 町丁別年齢別人口のリンクがありません")
    return found


def city_table(html: str) -> dict[date, tuple[int, int, int, int]]:
    """掲載ページの表の、時点 -> 全市の（世帯数, 総数, 男, 女）。"""
    found: dict[date, tuple[int, int, int, int]] = {}
    for table in re.findall(r"<table\b.*?</table>", html, re.S):
        rows = [
            [_text(cell) for cell in re.findall(r"<t[hd]\b[^>]*>(.*?)</t[hd]>", row, re.S)]
            for row in re.findall(r"<tr\b.*?</tr>", table, re.S)
        ]
        if not rows or rows[0] != ["区分", "世帯数", "総数", "男", "女"]:
            continue
        for row in rows[1:]:
            match = re.fullmatch(_DATE, row[0])
            values = [re.fullmatch(r"([\d,]+)(世帯|人)", cell) for cell in row[1:]]
            if not match or len(values) != 4 or not all(values):
                raise ValueError(f"{DATA_PAGE}: 表の行が読めません: {row}")
            as_of = _date(*match.groups())
            value = tuple(int(v[1].replace(",", "")) for v in values)
            if found.setdefault(as_of, value) != value:
                raise ValueError(f"{DATA_PAGE}: 表に {as_of} の行が 2 つあり、値が違います")
    return found


def select_points(points) -> list[date]:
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


# ---- Excel ----


def _cell(value) -> str:
    return _compact("" if value is None else str(value))


def _number(value, where: str) -> int:
    """数値のセル（文字列の数字を含む）を整数にする。空欄や整数でない値は失敗にする。"""
    text = _cell(value)
    if not re.fullmatch(r"\d+(\.0)?", text):
        raise ValueError(f"{where}: 数値として読めません: {value!r}")
    return int(float(text))


def _sheet(data: bytes, where: str) -> list[list]:
    """先頭のシートの行。2 枚目以降のシートは空であること。"""
    from python_calamine import CalamineWorkbook

    book = CalamineWorkbook.from_filelike(io.BytesIO(data))
    first, *others = book.sheet_names
    for name in others:
        if any(_cell(c) for row in book.get_sheet_by_name(name).to_python() for c in row):
            raise ValueError(f"{where}: 2 枚目以降のシートに値があります: {name}")
    return book.get_sheet_by_name(first).to_python()


def parse_rows(as_of: date, rows: list[list], where: str) -> list[dict]:
    """シートの行を、町丁（先頭は全市）ごとの {name, male, female, total} にする。値は 1 歳ごとの年齢の人数の列。

    男 + 女 = 計、1 歳ごとの和 = 総数、0～14・15～64・65～ の列、町丁の和 = 全市の行を確かめる。"""
    if len(rows) < 7:
        raise ValueError(f"{where}: 行が足りません")
    title = re.search(rf"町丁別年齢別.*人口.*\({_DATE}現在\)", _cell(rows[0][0]))
    if not title or _date(*title.groups()) != as_of:
        raise ValueError(f"{where}: 表題の時点が {as_of} ではありません: {rows[0][0]!r}")
    header = [_cell(c) for c in rows[1]]
    top = re.fullmatch(r"(\d+)-", header[-1]) if header else None
    if (
        header[1:6] != ["年齢", "総数", "0~14", "15~64", "65~"]
        or not top
        or int(top[1]) < AGE_TOP
        or [_number(c, where) for c in rows[1][6:-1]] != list(range(int(top[1])))
        or _cell(rows[2][0]) != "町名"
    ):
        raise ValueError(f"{where}: 見出しが想定と違います: {header[:8]} ... {header[-3:]}")
    body = rows[3:]
    while body and not any(_cell(c) for c in body[-1]):
        body = body[:-1]
    if not body or len(body) % 3:
        raise ValueError(f"{where}: 町丁の行が 3 行ずつではありません: {len(body)}")
    towns = []
    for start in range(0, len(body), 3):
        block = body[start : start + 3]
        name = _cell(block[0][0])
        spot = f"{where} {start + 4}行目 {name}"
        if [_cell(row[1]) for row in block] != ["男", "女", "計"] or _cell(block[1][0]) or _cell(block[2][0]):
            raise ValueError(f"{spot}: 男・女・計の 3 行ではありません")
        town = {"name": name}
        for sex, row in zip(("male", "female", "total"), block):
            total, young, working, old, *ages = (_number(c, spot) for c in row[2:])
            if sum(ages) != total or (sum(ages[:15]), sum(ages[15:65]), sum(ages[65:])) != (young, working, old):
                raise ValueError(f"{spot}: 年齢の和が総数か年齢 3 区分の列と違います")
            town[sex] = ages
        if [m + f for m, f in zip(town["male"], town["female"])] != town["total"]:
            raise ValueError(f"{spot}: 男 + 女が計と違います")
        towns.append(town)
    names = [town["name"] for town in towns]
    if names[0] != "総数" or "総数" in names[1:] or len(towns) < 2:
        raise ValueError(f"{where}: 先頭が全市の総数ではありません")
    for name in names:
        if not name or any(unicodedata.category(c) in ("Co", "Cn", "Cc", "Cf") or c == "\ufffd" for c in name):
            raise ValueError(f"{where}: 町丁の名前が読めません: {name!r}")
    if len(set(names)) != len(names):
        raise ValueError(f"{where}: 同じ町丁が 2 回あります: {sorted({n for n in names if names.count(n) > 1})}")
    for sex in ("male", "female"):
        if [sum(column) for column in zip(*(town[sex] for town in towns[1:]))] != towns[0][sex]:
            raise ValueError(f"{where}: 町丁の和が全市の総数と違います")
    return towns


def _base(as_of: date, row_order: int, name: str, url: str) -> dict:
    return {
        "year": str(as_of.year),
        "as_of_date": as_of.isoformat(),
        "row_order": row_order,
        "city_code": CITY_CODE,
        "city_and_county": CITY_NAME,
        "row_type": ROW_CITY if row_order == 1 else ROW_TOWN,
        "street_address": "" if row_order == 1 else name,
        "source_url": url,
    }


def build(
    as_of: date, url: str, towns: list[dict], city: tuple[int, int, int, int] | None
) -> tuple[list[dict], list[dict]]:
    """世帯数・人口の行と、年齢別の行。全市の世帯数は掲載ページの表の値で、表の人口が Excel と同じであること。"""
    if city is None:
        raise ValueError(f"{DATA_PAGE}: 表に {as_of} の行がありません")
    counted = tuple(sum(towns[0][sex]) for sex in ("total", "male", "female"))
    if city[1:] != counted:
        raise ValueError(f"{url} {as_of}: 全市の人口 {counted} が掲載ページの表 {city[1:]} と違います")
    population, by_age = [], []
    for order, town in enumerate(towns, 1):
        base = _base(as_of, order, town["name"], url)
        population.append(
            base
            | {
                "household_total": str(city[0]) if order == 1 else "",
                "population_total": str(sum(town["total"])),
                "population_male": str(sum(town["male"])),
                "population_female": str(sum(town["female"])),
            }
        )
        lines = [(AGE_TOTAL, None, None, slice(None))] + [
            (label, low, high, slice(low, None if high is None else high + 1)) for label, low, high in AGE_LAYOUT
        ]
        for label, low, high, ages in lines:
            by_age.append(
                base
                | {
                    "age_group": label,
                    "age_from": "" if low is None else str(low),
                    "age_to": "" if high is None else str(high),
                    "population_total": str(sum(town["total"][ages])),
                    "population_male": str(sum(town["male"][ages])),
                    "population_female": str(sum(town["female"][ages])),
                }
            )
    return population, by_age


def read_points(files: dict[date, str], read) -> list[tuple[date, str, list[dict], list[dict]]]:
    """取り込む時点の（時点, URL, 世帯数・人口の行, 年齢別の行）。read(時点, URL) が 1 時点の 2 つの行を返す。

    最新の時点が検査に通らないときは、その時点を使わず、次に新しい時点を最新にする。2 つ続けば止まる。
    最新ではない時点が通らないときは止まる。"""
    files = dict(files)
    skipped = 0
    while True:
        selected = select_points(files)
        latest = selected[-1]
        try:
            newest = read(latest, files[latest])
        except ValueError as error:
            skipped += 1
            if skipped > 1 or len(files) == 1:
                raise
            logger.warning(f"  {latest} は使いません: {error}")
            del files[latest]
            continue
        return [(as_of, files[as_of], *(newest if as_of == latest else read(as_of, files[as_of]))) for as_of in selected]


class _Fetcher:
    """Excel を取得してキャッシュに置く。時点の年が直近の REFRESH_YEARS 年以内のものは毎回取得し直す。"""

    def __init__(self, cache: Path, refresh_from_year: int):
        self.cache = cache
        self.refresh_from_year = refresh_from_year
        self.status: dict[str, str] = {}

    def get(self, as_of: date, url: str) -> bytes:
        path = self.cache / url.rsplit("/", 1)[-1]
        if url in self.status or (path.exists() and as_of.year < self.refresh_from_year):
            self.status.setdefault(url, "cached")
            return path.read_bytes()
        body = _get(url)
        if body.lstrip().startswith(b"<"):
            raise OSError(f"{url}: Excel ではなく HTML が返りました")
        temporary = path.with_suffix(".part")
        temporary.write_bytes(body)
        temporary.replace(path)
        self.status[url] = "downloaded"
        return body


def _write(path: Path, rows: list[dict]) -> None:
    with path.open("w", encoding="utf-8") as f:
        for row in rows:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")


def download_town_population(dest_dir: str) -> None:
    """各時点の Excel を取得し、標準キーに正規化した NDJSON を出力する。取り込んだ時点と URL は source.ndjson に記録する。"""
    dest = Path(dest_dir)
    cache = dest / "files"
    cache.mkdir(parents=True, exist_ok=True)

    check_library(_get(LIBRARY_PAGE).decode("utf-8"))
    check_category(_get(CATEGORY_PAGE).decode("utf-8"))
    terms = terms_url(_get(ABOUT_PAGE).decode("utf-8"))
    check_terms(_pdf_text(_get(terms)), terms)
    html = _get(DATA_PAGE).decode("utf-8")
    files = listing(html)
    cities = city_table(html)

    fetcher = _Fetcher(cache, max(files).year - REFRESH_YEARS + 1)
    with ThreadPoolExecutor(WORKERS) as pool:
        list(pool.map(lambda as_of: fetcher.get(as_of, files[as_of]), select_points(files)))

    def read(as_of: date, url: str) -> tuple[list[dict], list[dict]]:
        where = f"{url} {as_of}"
        towns = parse_rows(as_of, _sheet(fetcher.get(as_of, url), where), where)
        return build(as_of, url, towns, cities.get(as_of))

    points = read_points(files, read)
    fetched_at = datetime.now(UTC).isoformat()

    entries, population_rows, age_rows = [], [], []
    for as_of, url, population, by_age in points:
        population_rows += population
        age_rows += by_age
        for kind, rows in (("population", population), ("age", by_age)):
            entries.append(
                {
                    "kind": kind,
                    "as_of_date": as_of.isoformat(),
                    "page": DATA_PAGE,
                    "url": url,
                    "fetched_at": fetched_at,
                    "status": fetcher.status[url],
                    "row_count": len(rows),
                }
            )
        logger.info(f"  {as_of}: {len(population)} rows, age {len(by_age)} rows")
    _write(dest / _OUTPUT_FILENAME, population_rows)
    _write(dest / _AGE_OUTPUT_FILENAME, age_rows)
    _write(dest / _SOURCE_FILENAME, entries)
