"""柏市「住民基本台帳人口」の町丁別の世帯数・男女別人口と年齢別人口のダウンロード。

柏市オープンデータ（クリエイティブ・コモンズ表示 4.0 国際ライセンス）の CSV を取り込む。

- 「住民基本台帳人口（大字町丁・男女別）」: 月末ごとの CSV。列は 年月日・住所コード・大字町丁・計・男・女・世帯数。
  住所コード 0 の行（総数）が全市の合計。
- 「住民基本台帳人口（大字町丁・年齢(5歳階級)・男女別）」: 3 月末と 9 月末の CSV。町丁ごとの総人口・男女・5 歳階級（男女別）・世帯数。
  全市の合計の行は無い。世帯数が 1〜3 の大字・町丁は、すべての値が 0（秘匿）。

世帯数・人口は、両方の時点を合わせた中から、各年の 1 月 1 日に最も近い時点と最新の時点を選ぶ（同じ日は月末の CSV を使う）。
年齢別人口は、年齢別の CSV の時点から同じ決まりで選ぶ。型変換は dbt 側で行う。
"""

import calendar
import csv
import io
import json
import logging
import re
import ssl
import threading
import time
import unicodedata
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, date, datetime, timedelta
from html import unescape
from pathlib import Path
from urllib.parse import urljoin
from urllib.request import Request, urlopen

logger = logging.getLogger(__name__)

USER_AGENT = "dataset-municipalities"

SITE = "https://www.city.kashiwa.lg.jp"
POPULATION_PAGE = SITE + "/somukanzai/shiseijoho/jouhoukoukai/opendate/jyuuki_aza.html"
AGE_PAGE = SITE + "/somukanzai/shiseijoho/jouhoukoukai/opendate/population.html"
ABOUT_PAGE = SITE + "/seisaku-innovation/shiseijoho/jouhoukoukai/opendate/kokainitsuite.html"
# データのページに、オープンデータであることと利用規約への案内があること
PAGE_SENTENCE = "このページにおけるデータはオープンデータとして取り扱います"
ABOUT_PATH = "/seisaku-innovation/shiseijoho/jouhoukoukai/opendate/kokainitsuite.html"
# 利用規約の PDF に、表示 4.0 国際ライセンスで商用利用ができると書かれていること
TERMS_SENTENCES = ("クリエイティブ・コモンズ・ライセンス表示4.0国際", "商用利用も可能です")

CITY_CODE = "12217"
CITY_NAME = "柏市"

WORKERS = 3
REQUEST_INTERVAL = 1.0
RETRIES = 5
REFRESH_YEARS = 2

ROW_CITY = "市"
ROW_TOWN = "町丁"

AGE_TOTAL = "総数"
# 原典の「N-M歳の男性・女性」の列の順の階級
AGE_GROUPS: list[tuple[str, str, int, int | None]] = [
    (f"{low}-{low + 4}歳", f"{low}～{low + 4}歳", low, low + 4) for low in range(0, 85, 5)
] + [("85歳以上", "85歳以上", 85, None)]

POPULATION_HEADER = ["年月日", "住所コード", "大字町丁", "計", "男", "女", "世帯数"]
AGE_HEADER = (
    ["全国地方公共団体コード", "地域コード", "都道府県名", "市区町村名", "調査年月日", "地域名", "総人口", "男性", "女性"]
    + [f"{source}の{sex}" for source, *_ in AGE_GROUPS for sex in ("男性", "女性")]
    + ["世帯数", "備考"]
)

# 世帯数・人口の CSV の「年月日」が、掲載ページの月と違うもの: 掲載ページの月末 -> CSV の日付。掲載ページの月末を as_of_date にする。
# 対象の月がページから無くなったとき、CSV の日付が表と違うとき（直ったとき）は止まる
DATE_TYPOS: dict[date, date] = {
    # 令和 3 年 12 月末の CSV の年月日が 2022-12-31（値は令和 3 年 12 月末の統計表と同じ）
    date(2021, 12, 31): date(2022, 12, 31),
}

# 年齢別の CSV で、人口があるのに世帯数が 0 の町丁（秘匿ではなく原典の欠け）。世帯数を NULL にする。
# 町丁の集合が表と違えば止まる
AGE_HOUSEHOLDS_MISSING: dict[date, frozenset[str]] = {
    date(2020, 3, 31): frozenset(
        """明原1丁目 明原2丁目 あけぼの1丁目 あけぼの4丁目 旭町1丁目 旭町2丁目 旭町3丁目 旭町4丁目 泉町
        柏1丁目 柏2丁目 柏3丁目 柏4丁目 柏6丁目 末広町 中央1丁目 中央2丁目 中央町 逆井4丁目 逆井5丁目 逆井藤ノ台
        東逆井1丁目 藤心 藤心1丁目 藤心2丁目 藤心3丁目 藤心4丁目 藤心5丁目 高南台1丁目 高南台2丁目 高南台3丁目
        しいの木台1丁目 しいの木台2丁目 しいの木台3丁目 しいの木台4丁目 しいの木台5丁目 高柳 高柳1丁目 高柳2丁目
        高柳新田 藤ケ谷 藤ケ谷新田 南高柳""".split()
    ),
}

_ERA_START = {"令和": 2018, "平成": 1988}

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


def check_data_page(html: str, url: str) -> None:
    """データのページが、オープンデータであることと、利用規約の案内を載せていること。"""
    if PAGE_SENTENCE not in _text(html):
        raise RuntimeError(f"{url}: 「{PAGE_SENTENCE}」が見つかりません")
    if not any(link.split("#")[0] == SITE + ABOUT_PATH for link, _ in _anchors(html, url)):
        raise RuntimeError(f"{url}: 利用規約の案内のリンクがありません")


def terms_url(html: str) -> str:
    """オープンデータの公開のページにある、利用規約の PDF の URL。"""
    found = {link for link, label in _anchors(html, ABOUT_PAGE) if label.startswith("柏市オープンデータ利用規約") and link.endswith(".pdf")}
    if len(found) != 1:
        raise RuntimeError(f"{ABOUT_PAGE}: 利用規約の PDF のリンクが 1 つではありません: {sorted(found)}")
    return found.pop()


def check_terms(text: str, url: str) -> None:
    missing = [s for s in TERMS_SENTENCES if s not in _compact(text)]
    if missing:
        raise RuntimeError(f"{url}: 利用規約に想定した文が見つかりません: {missing}")


def _pdf_text(data: bytes) -> str:
    import pypdf

    return "".join(page.extract_text() for page in pypdf.PdfReader(io.BytesIO(data)).pages)


def _month_end(year: int, month: int) -> date:
    return date(year, month, calendar.monthrange(year, month)[1])


def listing(html: str, page: str, age: bool) -> dict[date, str]:
    """時点 -> CSV の URL。世帯数・人口のリンクは「令和8年11月末（CSV：…）」で月末、
    年齢別は「令和8年4月」「令和8年10月」で、それぞれ 3 月末と 9 月末の人口。"""
    pattern = r"(令和|平成)(元|\d+)年(\d{1,2})月" + ("" if age else "末") + r"\(CSV:"
    found: dict[date, str] = {}
    for url, label in _anchors(html, page):
        if not url.endswith(".csv"):
            continue
        match = re.match(pattern, label)
        if not match:
            raise RuntimeError(f"{page}: CSV のリンクの時点が読めません: {label!r}")
        year = _ERA_START[match[1]] + (1 if match[2] == "元" else int(match[2]))
        month = int(match[3])
        if age:
            if month not in (4, 10):
                raise RuntimeError(f"{page}: 4 月・10 月ではない年齢別の CSV があります: {label!r}")
            as_of = date(year, month, 1) - timedelta(days=1)
        else:
            as_of = _month_end(year, month)
        if as_of in found:
            raise RuntimeError(f"{page}: {as_of} の CSV が 2 つあります: {found[as_of]} {url}")
        found[as_of] = url
    if not found:
        raise RuntimeError(f"{page}: CSV のリンクがありません")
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


# ---- CSV ----


def _rows(data: bytes, header: list[str], where: str) -> list[list[str]]:
    """見出しを確かめた CSV の行。UTF-8（BOM 付き）か CP932。"""
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = data.decode("cp932")
    rows = [row for row in csv.reader(io.StringIO(text, newline="")) if any(cell.strip() for cell in row)]
    if not rows or rows[0] != header:
        raise ValueError(f"{where}: 見出しが想定と違います: {rows[:1]!r}")
    if any(len(row) != len(header) for row in rows):
        raise ValueError(f"{where}: 列の数が見出しと違う行があります")
    return rows[1:]


def _number(value: str, where: str) -> int:
    text = _compact(value)
    if not re.fullmatch(r"\d+|\d{1,3}(,\d{3})+", text):
        raise ValueError(f"{where}: 数値として読めません: {value!r}")
    return int(text.replace(",", ""))


def file_date(rows: list[list[str]], column: int, where: str) -> date:
    """CSV の日付の列。「2026-10-31」と「2026/10/31」の書き方がある。1 つのファイルで 1 つであること。"""
    values = {row[column] for row in rows}
    match = re.fullmatch(r"(\d{4})[-/](\d{1,2})[-/](\d{1,2})", values.pop()) if len(values) == 1 else None
    if not match:
        raise ValueError(f"{where}: 日付が読めません: {sorted({row[column] for row in rows})[:3]}")
    return date(*map(int, match.groups()))


def _base(as_of: date, row_order: int, row_type: str, name: str, url: str) -> dict:
    return {
        "year": str(as_of.year),
        "as_of_date": as_of.isoformat(),
        "row_order": row_order,
        "city_code": CITY_CODE,
        "city_and_county": CITY_NAME,
        "row_type": row_type,
        "street_address": name,
        "source_url": url,
    }


def _check_names(names: list[str], where: str) -> None:
    for name in names:
        if not name or any(unicodedata.category(c) in ("Co", "Cn", "Cc", "Cf") or c == "\ufffd" for c in name):
            raise ValueError(f"{where}: 町丁の名前が読めません: {name!r}")
    if len(set(names)) != len(names):
        raise ValueError(f"{where}: 同じ町丁が 2 行あります: {sorted({n for n in names if names.count(n) > 1})}")


def parse_population(as_of: date, url: str, data: bytes) -> list[dict]:
    """世帯数・人口の CSV の行。市（総数の行）、町丁の順。町丁の和が総数と一致すること。"""
    where = f"{url} {as_of}"
    rows = _rows(data, POPULATION_HEADER, where)
    expected = DATE_TYPOS.get(as_of, as_of)
    actual = file_date(rows, 0, where)
    if actual != expected:
        raise ValueError(f"{where}: CSV の日付 {actual} が想定 {expected} と違います")
    if not rows or rows[0][1] != "0" or _compact(rows[0][2]) != "総数" or len(rows) < 2:
        raise ValueError(f"{where}: 先頭が総数の行ではありません: {rows[:1]!r}")
    if any(row[1] == "0" for row in rows[1:]):
        raise ValueError(f"{where}: 総数の行が 2 つあります")
    names = [_compact(row[2]) for row in rows[1:]]
    _check_names(names, where)
    values = []
    for row in rows:
        total, male, female, household = (_number(cell, f"{where} {row[2]}") for cell in row[3:7])
        if male + female != total:
            raise ValueError(f"{where} {row[2]}: 男 + 女が計と違います: {row[3:7]}")
        values.append((household, total, male, female))
    sums = tuple(map(sum, zip(*values[1:])))
    if sums != values[0]:
        raise ValueError(f"{where}: 町丁の和 {sums} が総数 {values[0]} と違います")
    return [
        _base(as_of, order, ROW_CITY if order == 1 else ROW_TOWN, "" if order == 1 else names[order - 2], url)
        | dict(
            zip(
                ("household_total", "population_total", "population_male", "population_female"),
                map(str, value),
            )
        )
        for order, value in enumerate(values, 1)
    ]


def parse_age_towns(as_of: date, url: str, data: bytes) -> list[dict]:
    """年齢別の CSV の町丁ごとの値。総人口・男女・5 歳階級（男女）・世帯数。"""
    where = f"{url} {as_of}"
    rows = _rows(data, AGE_HEADER, where)
    actual = file_date(rows, 4, where)
    if actual != as_of:
        raise ValueError(f"{where}: CSV の日付 {actual} が想定 {as_of} と違います")
    if any(row[0] != "122173" or row[3] != CITY_NAME for row in rows):
        raise ValueError(f"{where}: 柏市ではない行があります")
    names = [_compact(row[5]) for row in rows]
    _check_names(names, where)
    towns = []
    for name, row in zip(names, rows):
        spot = f"{where} {name}"
        numbers = [_number(cell, spot) for cell in row[6 : len(AGE_HEADER) - 1]]
        total, male, female = numbers[:3]
        ages = list(zip(numbers[3:-1:2], numbers[4:-1:2]))
        household = numbers[-1]
        if male + female != total or (sum(a[0] for a in ages), sum(a[1] for a in ages)) != (male, female):
            raise ValueError(f"{spot}: 男女・年齢の和が総人口と違います")
        if household and not total:
            raise ValueError(f"{spot}: 世帯があるのに人口が 0 です")
        towns.append({"name": name, "total": total, "male": male, "female": female, "ages": ages, "household": household})
    return towns


def population_from_age(as_of: date, url: str, data: bytes) -> list[dict]:
    """年齢別の CSV の総数から、世帯数・人口の行を作る。原典に全市の合計の行が無いので、町丁の行だけ。"""
    towns = parse_age_towns(as_of, url, data)
    missing = {t["name"] for t in towns if t["total"] and not t["household"]}
    expected = AGE_HOUSEHOLDS_MISSING.get(as_of, frozenset())
    if missing != expected:
        raise ValueError(
            f"{url} {as_of}: 人口があるのに世帯数が 0 の町丁が表と違います: "
            f"表に無い {sorted(missing - expected)[:5]}、原典に無い {sorted(expected - missing)[:5]}"
        )
    return [
        _base(as_of, order, ROW_TOWN, t["name"], url)
        | {
            "household_total": "" if t["name"] in missing else str(t["household"]),
            "population_total": str(t["total"]),
            "population_male": str(t["male"]),
            "population_female": str(t["female"]),
        }
        for order, t in enumerate(towns, 1)
    ]


def parse_age(as_of: date, url: str, data: bytes) -> list[dict]:
    """年齢別人口の行。町丁ごとに、総数と 5 歳階級の行。"""
    records = []
    for order, town in enumerate(parse_age_towns(as_of, url, data), 1):
        lines = [(AGE_TOTAL, None, None, (town["male"], town["female"]))]
        lines += [(label, low, high, cells) for (_, label, low, high), cells in zip(AGE_GROUPS, town["ages"], strict=True)]
        for label, low, high, (male, female) in lines:
            records.append(
                _base(as_of, order, ROW_TOWN, town["name"], url)
                | {
                    "age_group": label,
                    "age_from": "" if low is None else str(low),
                    "age_to": "" if high is None else str(high),
                    "population_total": str(male + female),
                    "population_male": str(male),
                    "population_female": str(female),
                }
            )
    return records


def population_points(monthly: dict[date, str], age: dict[date, str], read) -> list[tuple[date, str, bool]]:
    """世帯数・人口の（時点, URL, 年齢別の CSV か）。同じ日は月末の CSV を使う。

    最新の時点の月末の CSV の日付が掲載ページの月と違うときは、その CSV を使わず、次に新しい時点を最新にする
    （時点が確かめられないため）。2 つ続いて違えば止まる。"""
    missing = sorted(set(DATE_TYPOS) - set(monthly))
    if missing:
        raise RuntimeError(f"DATE_TYPOS の時点が掲載ページにありません: {missing}")
    files = {as_of: (url, True) for as_of, url in age.items()}
    files |= {as_of: (url, False) for as_of, url in monthly.items()}
    skipped = 0
    while True:
        selected = select_points(files)
        latest = selected[-1]
        url, from_age = files[latest]
        if not from_age and latest not in DATE_TYPOS:
            rows = _rows(read(url), POPULATION_HEADER, url)
            if file_date(rows, 0, url) != latest:
                skipped += 1
                if skipped > 1:
                    raise RuntimeError(f"{url}: CSV の日付が掲載ページの月 {latest} と違うファイルが続いています")
                logger.warning(f"  {url}: CSV の日付が掲載ページの月 {latest} と違うため、使いません")
                del files[latest]
                continue
        return [(as_of, *files[as_of]) for as_of in selected]


class _Fetcher:
    """CSV を取得してキャッシュに置く。時点の年が直近の REFRESH_YEARS 年以内のものは毎回取得し直す。"""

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
            raise OSError(f"{url}: CSV ではなく HTML が返りました")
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
    """各時点の CSV を取得し、標準キーに正規化した NDJSON を出力する。取り込んだ時点と URL は source.ndjson に記録する。"""
    dest = Path(dest_dir)
    cache = dest / "files"
    cache.mkdir(parents=True, exist_ok=True)

    terms = terms_url(_get(ABOUT_PAGE).decode("utf-8"))
    check_terms(_pdf_text(_get(terms)), terms)
    pages = {}
    for page in (POPULATION_PAGE, AGE_PAGE):
        pages[page] = _get(page).decode("utf-8")
        check_data_page(pages[page], page)
    monthly = listing(pages[POPULATION_PAGE], POPULATION_PAGE, age=False)
    age = listing(pages[AGE_PAGE], AGE_PAGE, age=True)
    age_selected = select_points(age)

    fetcher = _Fetcher(cache, max(max(monthly), max(age)).year - REFRESH_YEARS + 1)
    by_url = {url: as_of for files in (monthly, age) for as_of, url in files.items()}
    points = population_points(monthly, age, lambda url: fetcher.get(by_url[url], url))
    needed = {url: as_of for as_of, url, _ in points} | {age[as_of]: as_of for as_of in age_selected}
    with ThreadPoolExecutor(WORKERS) as pool:
        bodies = dict(zip(needed, pool.map(lambda url: fetcher.get(needed[url], url), needed)))
    fetched_at = datetime.now(UTC).isoformat()

    entries, population_rows, age_rows = [], [], []
    for kind, selected in (
        ("population", points),
        ("age", [(as_of, age[as_of], True) for as_of in age_selected]),
    ):
        for as_of, url, from_age in selected:
            if kind == "age":
                rows = parse_age(as_of, url, bodies[url])
                age_rows += rows
            else:
                rows = (population_from_age if from_age else parse_population)(as_of, url, bodies[url])
                population_rows += rows
            entries.append(
                {
                    "kind": kind,
                    "as_of_date": as_of.isoformat(),
                    "page": AGE_PAGE if from_age else POPULATION_PAGE,
                    "url": url,
                    "fetched_at": fetched_at,
                    "status": fetcher.status[url],
                    "row_count": len(rows),
                }
            )
            logger.info(f"  {as_of}: {kind} {len(rows)} rows")
    _write(dest / _OUTPUT_FILENAME, population_rows)
    _write(dest / _AGE_OUTPUT_FILENAME, age_rows)
    _write(dest / _SOURCE_FILENAME, entries)
