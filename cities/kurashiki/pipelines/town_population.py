"""倉敷市「町名別5歳区切り人口」のダウンロード。

倉敷市の「町名別5歳区切り人口（3ヵ月ごと更新）」の年度ごとのページ（クリエイティブ・コモンズ表示 4.0 国際ライセンス）から、
住民基本台帳による町丁別の人口の CSV（CP932）を取り込む。

- 3 月末・6 月末・9 月末・12 月末の時点ごとに 1 ファイル。時点はリンクの文言から読み、CSV の 1 行目の日付と照合する。
- 列は「区分（名前）、世帯数、男、女、計、年齢階級の計の列」。年齢階級は、75 歳以上を 1 つにまとめた 16 列か、
  100 歳以上まで 5 歳ごとの 21 列。後ろに名前の列がもう 1 つあるファイルもある。年齢の男女別は無い。
- 町丁の行が先で、その合計の「〜地区」の行が後ろに続く。地区の行はさらに大きい地区にまとまり、最後に全市の行がある。
  船穂地区と真備地区は、町丁の行の後ろに大きい地区の行だけがある。

取り込む時点は、各年の 1 月 1 日に最も近い時点と最新の時点だけ（_select_points）。型変換は dbt 側で行う。
"""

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
from urllib.parse import urljoin
from urllib.request import Request, urlopen

logger = logging.getLogger(__name__)

USER_AGENT = "dataset-municipalities"

INDEX_PAGE = "https://www.city.kurashiki.okayama.jp/cityinfo/statistics/1002688/1012466/index.html"
# 年度ごとのページに、この利用条件のリンクと出所の文（NFKC・空白なし）が無ければ止める
LICENSE_URL = "https://creativecommons.org/licenses/by/4.0/"
LICENSE_SENTENCE = "クリエイティブ・コモンズ表示4.0国際ライセンスの下に提供されています。"
SOURCE_SENTENCE = "資料は住民基本台帳人口です。"

# 毎回取得し直す、直近の年の数
REFRESH_YEARS = 2
REQUEST_INTERVAL = 1.0
RETRIES = 5

CITY_CODE = "33202"
CITY_NAME = "倉敷市"

ROW_CITY = "市"
ROW_DISTRICT = "地区"
ROW_SUBDISTRICT = "小地区"
ROW_TOWN = "町丁"
# 小地区の行が無く、町丁の行の後ろに大きい地区の行だけがある地区
DISTRICTS_WITHOUT_SUBDISTRICTS = {"船穂地区", "真備地区"}

AGE_TOTAL = "総数"
_LOW_BANDS: list[tuple[str, int, int | None]] = [(f"{low}～{low + 4}歳", low, low + 4) for low in range(0, 75, 5)]
AGE_BANDS_75 = _LOW_BANDS + [("75歳以上", 75, None)]
AGE_BANDS_100 = (
    _LOW_BANDS + [(f"{low}～{low + 4}歳", low, low + 4) for low in range(75, 100, 5)] + [("100歳以上", 100, None)]
)
# 年齢階級の見出し（NFKC・空白なし） -> 年齢階級
_AGE_HEADERS = {
    tuple(f"{low}~{high}" if high is not None else f"{low}以上" for _, low, high in bands): bands
    for bands in (AGE_BANDS_75, AGE_BANDS_100)
}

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
    """ファイルを path に置く。cached で path があれば取得しない。CSV でない中身（エラーページなど）は失敗にする。"""
    if cached and path.exists():
        return "cached"
    body = _get(url)
    if body.lstrip().startswith(b"<"):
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
    text = _text(page)
    if _compact(LICENSE_SENTENCE) not in text or f'href="{LICENSE_URL}"' not in page:
        raise RuntimeError(f"{url}: ライセンス（CC BY 4.0）の表示が見つかりません")
    if SOURCE_SENTENCE not in text:
        raise RuntimeError(f"{url}: 住民基本台帳人口という出所の文が見つかりません")


def year_pages(index: str) -> list[str]:
    """一覧ページにある年度ごとのページの URL。"""
    pages = {urljoin(INDEX_PAGE, href) for href in re.findall(r'href="([^"]*1012466/\d+\.html)"', index)}
    return sorted(pages)


def _quarter_end(year: int, month: int) -> date:
    return date(year, month, {3: 31, 6: 30, 9: 30, 12: 31}[month])


def _japanese_date(text: str) -> date | None:
    match = re.search(r"(平成|令和)(元|\d+)年(\d{1,2})月末現在", text)
    if not match:
        return None
    year = {"平成": 1988, "令和": 2018}[match[1]] + (1 if match[2] == "元" else int(match[2]))
    return _quarter_end(year, int(match[3]))


def listing(page: str, url: str) -> dict[date, dict]:
    """年度のページの CSV のリンク。時点 -> ファイル。"""
    files: dict[date, dict] = {}
    for href, label in re.findall(r'<a [^>]*href="([^"]+\.csv)"[^>]*>(.*?)</a>', page, re.S):
        as_of = _japanese_date(_text(label))
        if as_of is None:
            raise ValueError(f"{url}: CSV の時点が読めません: {_text(label)!r}")
        if as_of in files:
            raise ValueError(f"{url}: {as_of} のファイルが複数あります")
        files[as_of] = {"url": urljoin(url, href), "page": url}
    if not files:
        raise ValueError(f"{url}: CSV のリンクがありません")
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


# ---- CSV の読み取り ----


def _integer(value: str, where: str) -> int:
    text = value.strip()
    if not re.fullmatch(r"\d{1,3}(,\d{3})*|\d+", text):
        raise ValueError(f"{where}: 人数が 0 以上の整数ではありません: {value!r}")
    return int(text.replace(",", ""))


def parse_csv(data: bytes, as_of: date, where: str) -> tuple[list, list[tuple[str, list[int]]]]:
    """(年齢階級, [(名前, 値)])。値は世帯数・人口・男・女・年齢階級ごとの人口。行は原典の順。"""
    table = list(csv.reader(io.StringIO(data.decode("cp932"))))
    head = next((i for i, row in enumerate(table) if row and _compact(row[0]) == "区分"), None)
    if head is None:
        raise ValueError(f"{where}: 見出しがありません")
    if _japanese_date(_compact("".join(c for row in table[:head] for c in row))) != as_of:
        raise ValueError(f"{where}: ファイルの日付が時点 {as_of} と違います")
    header = [_compact(c) for c in table[head]]
    if header[-1] == "区分":
        header.pop()
    bands = _AGE_HEADERS.get(tuple(header[5:]))
    if header[1:5] != ["世帯数", "男", "女", "計"] or bands is None:
        raise ValueError(f"{where}: 見出しが想定と違います: {header}")
    width = len(header)
    rows = []
    for number, row in enumerate(table[head + 1 :], head + 2):
        spot = f"{where} {number}行目"
        cells = [c.replace("\x1a", "") for c in row]
        if not any(c.strip() for c in cells):
            continue
        name = _compact(cells[0])
        if not name or len(cells) < width or any(_compact(c) not in ("", name) for c in cells[width:]):
            raise ValueError(f"{spot}: 行が想定と違います: {cells}")
        households, male, female, total, *ages = [_integer(c, spot) for c in cells[1:width]]
        if male + female != total:
            raise ValueError(f"{spot}: {name} の男女の和が人口と合いません")
        if sum(ages) != total:
            raise ValueError(f"{spot}: {name} の年齢の和が人口と合いません")
        rows.append((name, [households, total, male, female, *ages]))
    return bands, rows


# ---- 検査と行の組み立て ----


def _total(items: list[list[int]]) -> list[int]:
    return [sum(column) for column in zip(*items)]


def build_entries(rows: list[tuple[str, list[int]]], where: str) -> list[tuple[str, str, list[int]]]:
    """(行の区分, 名前, 値) を、全市、地区、小地区、町丁の順（合計が内訳の前）に並べる。
    町丁の和が小地区（船穂・真備は地区）の行と、小地区の和が地区の行と、地区の和が全市の行と合うことを確かめる。"""
    towns: list[tuple[str, list[int]]] = []
    subdistricts: list[tuple] = []
    districts: list[tuple] = []
    city = None
    for name, values in rows:
        if city is not None:
            raise ValueError(f"{where}: 全市の行の後ろに行があります: {name}")
        if name == f"{CITY_NAME}合計":
            if towns or subdistricts or not districts or _total([v for _, v, _ in districts]) != values:
                raise ValueError(f"{where}: 地区の和が全市の行と合いません")
            city = values
        elif not name.endswith("地区"):
            towns.append((name, values))
        elif towns:
            if _total([v for _, v in towns]) != values:
                raise ValueError(f"{where}: {name} の町丁の和が合計の行と合いません")
            children = [(ROW_TOWN, n, v) for n, v in towns]
            if name in DISTRICTS_WITHOUT_SUBDISTRICTS:
                if subdistricts:
                    raise ValueError(f"{where}: {name} の前に、地区にまとまらない小地区があります")
                districts.append((name, values, children))
            else:
                subdistricts.append((name, values, children))
            towns = []
        else:
            if not subdistricts or _total([v for _, v, _ in subdistricts]) != values:
                raise ValueError(f"{where}: {name} の小地区の和が地区の行と合いません")
            children = [e for n, v, inner in subdistricts for e in [(ROW_SUBDISTRICT, n, v), *inner]]
            districts.append((name, values, children))
            subdistricts = []
    if city is None:
        raise ValueError(f"{where}: 全市の行がありません")
    entries = [(ROW_CITY, "", city)]
    for name, values, children in districts:
        entries += [(ROW_DISTRICT, name, values), *children]
    keys = [(row_type, name) for row_type, name, _ in entries]
    if len(set(keys)) != len(keys):
        raise ValueError(f"{where}: 同じ名前の行が複数あります")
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


def parse_point(data: bytes, as_of: date, url: str) -> tuple[list[dict], list[dict]]:
    """1 つの時点の (町丁別人口の行, 年齢別の行)。"""
    where = f"{as_of}"
    bands, raw = parse_csv(data, as_of, where)
    population, by_age = [], []
    for order, (row_type, name, values) in enumerate(build_entries(raw, where), 1):
        households, total, male, female, *ages = values
        base = _base_row(as_of, order, row_type, name)
        population.append(
            base
            | {
                "household_total": str(households),
                "population_total": str(total),
                "population_male": str(male),
                "population_female": str(female),
                "source_url": url,
            }
        )
        for (group, low, high), count in zip([(AGE_TOTAL, None, None), *bands], [total, *ages]):
            by_age.append(
                base
                | {
                    "age_group": group,
                    "age_from": "" if low is None else str(low),
                    "age_to": "" if high is None else str(high),
                    "population_total": str(count),
                    "population_male": "",
                    "population_female": "",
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

    files: dict[date, dict] = {}
    pages = year_pages(_get(INDEX_PAGE).decode("utf-8"))
    if not pages:
        raise RuntimeError(f"年度のページが見つかりません: {INDEX_PAGE}")
    for url in pages:
        page = _get(url).decode("utf-8")
        check_license(page, url)
        for as_of, item in listing(page, url).items():
            if as_of in files:
                raise ValueError(f"{as_of}: ファイルが複数あります: {files[as_of]['url']} / {item['url']}")
            files[as_of] = item
    refresh_from = max(files).year - REFRESH_YEARS + 1

    fetched_at = datetime.now(UTC).isoformat()
    entries, population, by_age = [], [], []
    for as_of in _select_points(files):
        url = files[as_of]["url"]
        path = cache / "_".join(url.split("/")[-2:])
        status = _fetch_file(url, path, as_of.year < refresh_from)
        rows, ages = parse_point(path.read_bytes(), as_of, url)
        population += rows
        by_age += ages
        for kind, count in (("population", len(rows)), ("age", len(ages))):
            entries.append(
                {
                    "kind": kind,
                    "as_of_date": as_of.isoformat(),
                    "page": files[as_of]["page"],
                    "url": url,
                    "fetched_at": fetched_at,
                    "status": status,
                    "row_count": count,
                }
            )
        logger.info(f"  {as_of}: population {len(rows)} rows, age {len(ages)} rows")
    _write(dest / _OUTPUT_FILENAME, population)
    _write(dest / _AGE_OUTPUT_FILENAME, by_age)
    _write(dest / _SOURCE_FILENAME, entries)
    logger.info(f"  town_population: {len(population)} rows, by_age: {len(by_age)} rows")
