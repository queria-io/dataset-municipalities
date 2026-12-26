"""旭川市「旭川市の世帯数及び人口」（住所別）のダウンロード。

旭川市のオープンデータ（クリエイティブ・コモンズ表示 2.1 日本ライセンス）から、住民基本台帳による住所（町丁）別の
世帯数と人口を取り込む。

- ファイルの一覧は、同じオープンデータのメタデータの CSV から作る。1 行が 1 ファイルで、題名に年月（各月 1 日現在）、
  URL の列にファイル、ライセンスの列に利用条件がある。
- ファイルは月ごとの CSV（住所・地区・世帯数・人口）。男女別の列と合計の行は無い。
- 同じ住所が複数の行に分かれていることがあるので、住所ごとに足して 1 行にする。

取り込む時点は、各年の 1 月 1 日に最も近い時点と最新の時点だけ（_select_points）。型変換は dbt 側で行う。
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
from pathlib import Path
from urllib.request import Request, urlopen

logger = logging.getLogger(__name__)

USER_AGENT = "dataset-municipalities"

SITE = "https://www.city.asahikawa.hokkaido.jp"
PAGE = SITE + "/700/jouhouseisaku/jouhouseisaku004/d056285.html"
METADATA_URL = SITE + "/700/jouhouseisaku/jouhouseisaku004/d056285_d/fil/012041_meta_setaijinkou.csv"
FILE_PREFIX = SITE + "/700/701/705/d055301_d/fil/"
LICENSE = "CC-BY2.1JP"

# 毎回取得し直す年（直近の年から数える）の数
REFRESH_YEARS = 2
REQUEST_INTERVAL = 1.0
RETRIES = 5

CITY_CODE = "01204"
CITY_NAME = "旭川市"
ROW_TOWN = "町丁"

_HEADER = ["住所", "地区", "世帯数", "人口"]
# 空白と、漢字の字形を選ぶ文字（異体字セレクタ）。原典は時点によって「曙」に付くことがある
_IGNORED = re.compile("[\\s\ufe00-\ufe0f\U000e0100-\U000e01ef]")

_SOURCE_FILENAME = "source.ndjson"
_OUTPUT_FILENAME = "town_population.ndjson"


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


# ---- 読み取り ----


def _rows(data: bytes) -> list[list[str]]:
    """CSV の行。原典は時点によって Shift_JIS（CP932）か BOM 付きの UTF-8。"""
    text = data.decode("utf-8-sig" if data.startswith(b"\xef\xbb\xbf") else "cp932")
    return [row for row in csv.reader(io.StringIO(text, newline="")) if any(cell.strip() for cell in row)]


def listing(data: bytes) -> dict[date, str]:
    """メタデータの CSV から、時点 -> ファイルの URL。全ての行のライセンスを確かめる。"""
    rows = _rows(data)
    header = rows[0] if rows else []
    if not {"タイトル", "URL", "ライセンス"} <= set(header):
        raise ValueError(f"{METADATA_URL}: 見出しが想定と違います: {header}")
    files: dict[date, str] = {}
    for values in rows[1:]:
        row = dict(zip(header, values))
        title, url = row.get("タイトル", ""), row.get("URL", "")
        if row.get("ライセンス") != LICENSE:
            raise RuntimeError(f"{METADATA_URL}: ライセンスが {LICENSE} ではありません: {title} {row.get('ライセンス')!r}")
        match = re.search(r"\((平成|令和)(元|\d+)年(\d{1,2})月\)$", unicodedata.normalize("NFKC", title))
        if not match or not url.startswith(FILE_PREFIX) or not url.endswith(".csv"):
            raise ValueError(f"{METADATA_URL}: 行が想定と違います: {title} {url}")
        year = {"平成": 1988, "令和": 2018}[match[1]] + (1 if match[2] == "元" else int(match[2]))
        as_of = date(year, int(match[3]), 1)
        if files.setdefault(as_of, url) != url:
            raise ValueError(f"{as_of}: ファイルが複数あります: {files[as_of]} / {url}")
    if not files:
        raise RuntimeError(f"{METADATA_URL}: ファイルがありません")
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


def town_rows(data: bytes, as_of: date, url: str) -> list[dict]:
    """1 つの時点の町丁の行。住所ごとに世帯数と人口を足し、原典で住所が最初に出る順に並べる。"""
    rows = _rows(data)
    if not rows or rows[0] != _HEADER:
        raise ValueError(f"{url}: 見出しが想定と違います: {rows[:1]}")
    towns: dict[str, list[int]] = {}
    for number, row in enumerate(rows[1:], 2):
        name = _IGNORED.sub("", unicodedata.normalize("NFKC", row[0]))
        if len(row) != len(_HEADER) or not name or not all(re.fullmatch(r"[0-9]+", v) for v in row[2:]):
            raise ValueError(f"{url} {number}行目: 行が想定と違います: {row}")
        total = towns.setdefault(name, [0, 0])
        total[0] += int(row[2])
        total[1] += int(row[3])
    if not towns:
        raise ValueError(f"{url}: 町丁の行がありません")
    return [
        {
            "year": str(as_of.year),
            "as_of_date": as_of.isoformat(),
            "row_order": order,
            "city_code": CITY_CODE,
            "city_and_county": CITY_NAME,
            "row_type": ROW_TOWN,
            "street_address": name,
            "household_total": str(households),
            "population_total": str(population),
            "population_male": "",
            "population_female": "",
            "source_url": url,
        }
        for order, (name, (households, population)) in enumerate(towns.items(), 1)
    ]


def _write(path: Path, rows: list[dict]) -> None:
    path.write_text("".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows), encoding="utf-8")


def download_town_population(dest_dir: str) -> None:
    """各時点のファイルを取得し、標準キーに正規化した NDJSON を出力する。取り込んだ時点と取得元 URL は source.ndjson に記録する。"""
    dest = Path(dest_dir)
    cache = dest / "files"
    cache.mkdir(parents=True, exist_ok=True)

    files = listing(_get(METADATA_URL))
    refresh_from = max(files).year - REFRESH_YEARS + 1
    fetched_at = datetime.now(UTC).isoformat()
    entries, population = [], []
    for as_of in _select_points(files):
        url = files[as_of]
        path = cache / url.rsplit("/", 1)[-1]
        cached = as_of.year < refresh_from and path.exists()
        data = path.read_bytes() if cached else _get(url)
        rows = town_rows(data, as_of, url)
        if not cached:
            path.write_bytes(data)
        population += rows
        entries.append(
            {
                "as_of_date": as_of.isoformat(),
                "page": PAGE,
                "url": url,
                "fetched_at": fetched_at,
                "status": "cached" if cached else "downloaded",
                "row_count": len(rows),
            }
        )
        logger.info(f"  {as_of}: {len(rows)} rows")
    _write(dest / _OUTPUT_FILENAME, population)
    _write(dest / _SOURCE_FILENAME, entries)
    logger.info(f"  town_population: {len(population)} rows / {len(entries)} points")
