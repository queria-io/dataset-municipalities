"""青森市「住所(小字)別人口集計表」「住所別年齢別人口集計表5歳階級別」のダウンロード。

青森市のオープンデータの 4 ページ（クリエイティブ・コモンズ 表示 4.0 国際ライセンス）にある CSV から、
住民基本台帳による丁目・小字ごとの人口を取り込む。

- 世帯数と人口の CSV は 1 時点 1 ファイルで、住所コードごとの 1 行。2012 年 6 月末までは世帯数・男・女、
  それより後は日本人・外国人・混合の世帯数と、日本人・外国人の男女。全市の合計の行は無い。
- 年齢別の CSV は、住所コードごとに 0～4歳 から 100歳以上の人数と世帯数を持つ。男女の区分は無い。
  2012 年 7 月からは日本人・外国人・全体の 3 ファイルがあり、全体だけを読む。
  住所の書き方が世帯数と人口の CSV と違う時点があるので、住所コードで突き合わせ、名前は世帯数と人口の CSV のものを使う。
- 時点は、掲載ページのリンクの文（「令和8年1月1日時点」「平成25年12月末時点」）で決める。

取り込む時点は、各年の 1 月 1 日に最も近い時点と最新の時点だけ（_select_points）。型変換は dbt 側で行う。
"""

import calendar
import csv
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
from urllib.error import HTTPError
from urllib.parse import urljoin
from urllib.request import Request, urlopen

logger = logging.getLogger(__name__)

USER_AGENT = "dataset-municipalities"

BASE = "https://www.city.aomori.aomori.jp/shisei/jouhokoukai/opendata/1006195/"
TOWN_PAGES = [BASE + "1006205.html"]
AGE_PAGES = [BASE + "1006207.html", BASE + "1006208.html", BASE + "1006209.html"]
# どのページにも、この文（NFKC・空白なしで比べる）とライセンスへのリンクが無ければ止める
LICENSE_SENTENCE = "この作品はクリエイティブ・コモンズ表示4.0国際ライセンスの下に提供されています。"
LICENSE_LINK = re.compile(r'href="https?://creativecommons\.org/licenses/by/4\.0/')

# 毎回取得し直す、ファイルの時点の年（直近の年から数える）の数
REFRESH_YEARS = 2
REQUEST_INTERVAL = 1.0
RETRIES = 5

CITY_CODE = "02201"
CITY_NAME = "青森市"
ROW_TOWN = "町丁"

AGE_TOTAL = "総数"
AGE_BANDS: list[tuple[str, int, int | None]] = [
    (f"{low}～{low + 4}歳", low, low + 4) for low in range(0, 100, 5)
] + [("100歳以上", 100, None)]

# 見出し（NFKC・空白なし・単位の括弧を除く）
_TOWN_HEADERS = {
    # 世帯数の列、男の列、女の列
    ("コード", "住所", "世帯数", "男性人数", "女性人数"): ((2,), (3,), (4,)),
    (
        "コード", "住所", "日本人世帯数", "外国人世帯数", "混合世帯数",
        "日本人男性人数", "日本人女性人数", "外国人男性人数", "外国人女性人数",
    ): ((2, 3, 4), (5, 7), (6, 8)),
}
_AGE_HEADER = ["住所コード", "住所"] + [f"年齢範囲{low}歳~{high}歳" for _, low, high in AGE_BANDS[:-1]] + ["年齢範囲100歳~"]
_AGE_HOUSEHOLD_HEADERS = (
    ["世帯数"],
    ["日本人の世帯数", "外国人の世帯数", "混合の世帯数"],
    ["日本人の世帯", "外国人の世帯", "混合の世帯"],
)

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


_next_request = 0.0


def _get(url: str) -> bytes:
    """URL の中身。リクエストは REQUEST_INTERVAL 秒以上空け、失敗したら取り直す（403 は取り直さない）。"""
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
            if attempt == RETRIES - 1 or (isinstance(error, HTTPError) and error.code == 403):
                raise
            logger.warning(f"  retry {url}: {error}")
            time.sleep(2 * (attempt + 1))
    raise AssertionError("unreachable")


def _fetch_file(url: str, path: Path, cached: bool) -> str:
    """ファイルを path に置く。cached で path があれば取得しない。HTML（エラーページ）は失敗にする。"""
    if cached and path.exists():
        return "cached"
    body = _get(url)
    if body.lstrip()[:1] == b"<":
        raise OSError(f"{url}: CSV のファイルではありません")
    path.write_bytes(body)
    return "downloaded"


# ---- ページの読み取り ----


def _compact(value: str) -> str:
    """全角を半角にそろえ、空白（全角を含む）をすべて除く。"""
    return re.sub(r"\s+", "", unicodedata.normalize("NFKC", value))


def _text(fragment: str) -> str:
    return _compact(html.unescape(re.sub(r"<[^>]+>", "", fragment)))


def check_license(page: str, url: str) -> None:
    if _compact(LICENSE_SENTENCE) not in _text(page) or not LICENSE_LINK.search(page):
        raise RuntimeError(f"{url}: ライセンス（CC BY 4.0）の表示が見つかりません")


def _label_date(label: str) -> date:
    match = re.search(r"(平成|令和)(元|\d+)年(\d{1,2})月(?:(\d{1,2})日|末)", label)
    if not match:
        raise ValueError(f"リンクの文に時点がありません: {label}")
    year = {"平成": 1988, "令和": 2018}[match[1]] + (1 if match[2] == "元" else int(match[2]))
    month = int(match[3])
    return date(year, month, int(match[4]) if match[4] else calendar.monthrange(year, month)[1])


def listing(pages: dict[str, str]) -> dict[date, list[tuple[str, str]]]:
    """時点 -> (ファイルの URL, ページの URL) のリスト。日本人（-jp）と外国人（-for）の年齢別のファイルは除く。"""
    files: dict[date, list[tuple[str, str]]] = {}
    for page_url, page in pages.items():
        for href, label in re.findall(r'<a [^>]*href="([^"]+\.csv)"[^>]*>(.*?)</a>', page, re.S):
            if re.search(r"-(jp|for)\.csv$", href):
                continue
            item = (urljoin(page_url, href), page_url)
            items = files.setdefault(_label_date(_text(label)), [])
            if item not in items:
                items.append(item)
    return files


def _only_file(files: dict, as_of: date) -> tuple[str, str]:
    """取り込む時点のファイル。2 つ以上あるか、ファイル名の年月がリンクの文と違えば止める。"""
    if len(files[as_of]) != 1:
        raise ValueError(f"{as_of}: ファイルが複数あります: {[url for url, _ in files[as_of]]}")
    url, page = files[as_of][0]
    match = re.search(r"(?:^|_|-)([hr])(\d\d)[-_](\d{1,2})(?=[-_.])", url.rsplit("/", 1)[-1])
    if not match or ({"h": 1988, "r": 2018}[match[1]] + int(match[2]), int(match[3])) != (as_of.year, as_of.month):
        raise ValueError(f"{as_of}: ファイル名の年月がリンクの文と違います: {url}")
    return url, page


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


# ---- CSV の読み取り ----


def read_csv(data: bytes, where: str) -> tuple[list[str], list[list[str]]]:
    """(見出し, 行)。UTF-8 と CP932 のファイルがある。空の行は読み飛ばす。"""
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = data.decode("cp932")
    rows = [row for row in csv.reader(io.StringIO(text, newline="")) if any(cell.strip() for cell in row)]
    if len(rows) < 2:
        raise ValueError(f"{where}: 行がありません")
    header = [re.sub(r"[\[〔].*?[\]〕]", "", _compact(cell)) for cell in rows[0]]
    for row in rows[1:]:
        if len(row) != len(header):
            raise ValueError(f"{where}: 列の数が見出しと違います: {row}")
    return header, rows[1:]


def _integer(value: str, where: str) -> int:
    """人数のセル。3 桁区切りのカンマがあるファイルがある。"""
    value = value.strip()
    if not re.fullmatch(r"\d+|\d{1,3}(,\d{3})+", value):
        raise ValueError(f"{where}: 人数が読めません: {value!r}")
    return int(value.replace(",", ""))


def _code(value: str, where: str) -> str:
    """住所コード。先頭の 0 の有無がファイルで違う。"""
    value = value.strip()
    if not value.isdigit():
        raise ValueError(f"{where}: 住所コードが読めません: {value!r}")
    return value.lstrip("0")


def parse_town(data: bytes, where: str) -> list[tuple[str, str, int, int, int]]:
    """世帯数と人口の CSV。(住所コード, 名前, 世帯数, 男, 女) をファイルの順に返す。"""
    header, rows = read_csv(data, where)
    if tuple(header) not in _TOWN_HEADERS:
        raise ValueError(f"{where}: 見出しが想定と違います: {header}")
    towns = []
    for row in rows:
        sums = [sum(_integer(row[i], where) for i in columns) for columns in _TOWN_HEADERS[tuple(header)]]
        name = _compact(row[1])
        if not name:
            raise ValueError(f"{where}: 住所がありません: {row}")
        towns.append((_code(row[0], where), name, *sums))
    for index, label in ((0, "住所コード"), (1, "住所")):
        if len({town[index] for town in towns}) != len(towns):
            raise ValueError(f"{where}: 同じ{label}の行が複数あります")
    return towns


def parse_age(data: bytes, where: str) -> dict[str, list[tuple[int, list[int]]]]:
    """年齢別の CSV。住所コード -> (世帯数, 年齢階級ごとの人数) のリスト（同じコードの行が複数あるファイルがある）。"""
    header, rows = read_csv(data, where)
    head, households = header[: len(_AGE_HEADER)], header[len(_AGE_HEADER) :]
    if head != _AGE_HEADER or households not in _AGE_HOUSEHOLD_HEADERS:
        raise ValueError(f"{where}: 見出しが想定と違います: {header}")
    towns: dict[str, list[tuple[int, list[int]]]] = {}
    for row in rows:
        values = [_integer(cell, where) for cell in row[2:]]
        towns.setdefault(_code(row[0], where), []).append((sum(values[len(AGE_BANDS) :]), values[: len(AGE_BANDS)]))
    return towns


# ---- 行の組み立て ----


def _base_row(as_of: date, order: int, name: str) -> dict:
    return {
        "year": str(as_of.year),
        "as_of_date": as_of.isoformat(),
        "row_order": order,
        "city_code": CITY_CODE,
        "city_and_county": CITY_NAME,
        "row_type": ROW_TOWN,
        "street_address": name,
    }


def population_rows(towns: list[tuple], as_of: date, url: str) -> list[dict]:
    return [
        _base_row(as_of, order, name)
        | {
            "household_total": str(households),
            "population_total": str(male + female),
            "population_male": str(male),
            "population_female": str(female),
            "source_url": url,
        }
        for order, (_, name, households, male, female) in enumerate(towns, 1)
    ]


def age_rows(towns: list[tuple], ages: dict, as_of: date, url: str) -> list[dict]:
    """towns は同じ時点の parse_town の結果、ages は parse_age の結果。
    住所コードごとに、世帯数と人数の計が世帯数と人口の CSV と一致することを確かめる。
    同じコードの行が複数あるときは、一致する行が 1 通りならその行を使う。"""
    codes = {town[0] for town in towns}
    if set(ages) != codes:
        raise ValueError(f"{as_of}: 年齢別の住所コードが違います: {sorted(set(ages) ^ codes)[:10]}")
    rows = []
    for order, (code, name, households, male, female) in enumerate(towns, 1):
        matched = {tuple(bands) for count, bands in ages[code] if (count, sum(bands)) == (households, male + female)}
        if len(matched) != 1:
            raise ValueError(f"{as_of}: {name} の年齢別の世帯数か人数が、世帯数と人口の CSV と合いません")
        bands = matched.pop()
        for (group, low, high), total in zip([(AGE_TOTAL, None, None), *AGE_BANDS], [sum(bands), *bands]):
            rows.append(
                _base_row(as_of, order, name)
                | {
                    "age_group": group,
                    "age_from": "" if low is None else str(low),
                    "age_to": "" if high is None else str(high),
                    "population_total": str(total),
                    "population_male": "",
                    "population_female": "",
                    "source_url": url,
                }
            )
    return rows


def _write(path: Path, rows: list[dict]) -> None:
    path.write_text("".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows), encoding="utf-8")


def download_town_population(dest_dir: str) -> None:
    """各時点のファイルを取得し、標準キーに正規化した NDJSON を出力する。取り込んだ時点と取得元 URL は source.ndjson に記録する。"""
    dest = Path(dest_dir)
    cache = dest / "files"
    cache.mkdir(parents=True, exist_ok=True)

    pages = {}
    for url in TOWN_PAGES + AGE_PAGES:
        pages[url] = _get(url).decode("utf-8")
        check_license(pages[url], url)
    town_files = listing({url: pages[url] for url in TOWN_PAGES})
    age_files = listing({url: pages[url] for url in AGE_PAGES})
    if not town_files or not age_files:
        raise RuntimeError("ファイルが見つかりません")
    if max(town_files) != max(age_files):
        raise RuntimeError(f"最新の時点が違います: 人口 {max(town_files)} / 年齢別 {max(age_files)}")
    refresh_from = max(town_files).year - REFRESH_YEARS + 1

    def fetch(files: dict, as_of: date) -> tuple[bytes, str, str, str]:
        url, page = _only_file(files, as_of)
        path = cache / url.split("/_page_/")[-1].replace("/", "_")
        status = _fetch_file(url, path, as_of.year < refresh_from)
        return path.read_bytes(), url, page, status

    fetched_at = datetime.now(UTC).isoformat()
    entries, population, by_age = [], [], []

    def record(kind: str, as_of: date, url: str, page: str, status: str, count: int) -> None:
        entries.append(
            {
                "kind": kind,
                "as_of_date": as_of.isoformat(),
                "page": page,
                "url": url,
                "fetched_at": fetched_at,
                "status": status,
                "row_count": count,
            }
        )

    # 年齢別は、世帯数と人口を取り込む時点のうち、ファイルがある時点
    for as_of in _select_points(town_files):
        data, url, page, status = fetch(town_files, as_of)
        towns = parse_town(data, f"{as_of} 人口")
        rows = population_rows(towns, as_of, url)
        population += rows
        record("population", as_of, url, page, status, len(rows))
        if as_of in age_files:
            data, url, page, status = fetch(age_files, as_of)
            ages = age_rows(towns, parse_age(data, f"{as_of} 年齢別"), as_of, url)
            by_age += ages
            record("age", as_of, url, page, status, len(ages))
        logger.info(f"  {as_of}: {len(rows)} towns")
    _write(dest / _OUTPUT_FILENAME, population)
    _write(dest / _AGE_OUTPUT_FILENAME, by_age)
    _write(dest / _SOURCE_FILENAME, entries)
    logger.info(f"  town_population: {len(population)} rows, by_age: {len(by_age)} rows")
