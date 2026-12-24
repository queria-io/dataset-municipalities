"""久留米市「町別人口及び世帯数」のダウンロード。

久留米市のオープンデータ「町別人口及び世帯数（久留米市）」（BODIK。クリエイティブ・コモンズ 表示 = CC BY）から、住民基本台帳による
町丁別の世帯数と男女別人口を取り込む。

- 年ごとに 1 つの CSV があり、各月 1 日現在の値が縦に並ぶ（列は 時点・町番号・町名・世帯数・男・女）。
- 合計の行も人口（男女計）の列も無いので、行は町丁だけで、人口は男と女の和にする。

取り込む時点は、各年の 1 月 1 日に最も近い時点と最新の時点だけ（_select_points）。型変換は dbt 側で行う。
"""

import csv
import io
import json
import logging
import re
import ssl
import time
import unicodedata
from datetime import UTC, date, datetime
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

logger = logging.getLogger("pipelines")

USER_AGENT = "dataset-municipalities"

DATASET = "402036_0000200_00002"
PACKAGE_API = f"https://data.bodik.jp/api/3/action/package_show?id={DATASET}"
PACKAGE_PAGE = f"https://data.bodik.jp/dataset/{DATASET}"

# 取り込むのは商用利用と再配布が許諾された CC BY のデータセットだけ。BODIK の license_id がこれ以外なら止める
LICENSE_ID = "cc-by"

# BODIK は短い間隔の一括アクセスで IP が一時的に 403 になるため、リクエストの開始を空ける。403 は取り直さずに止める
REQUEST_INTERVAL = 5.0
RETRY_WAITS = (30, 90)

# 毎回取得し直す、年ごとのファイルの数（新しい年から数える）。それより古い年は取得済みのものを使う
REFRESH_YEARS = 2

CITY_CODE = "40203"
CITY_NAME = "久留米市"
ROW_TOWN = "町丁"

# NFKC・空白なしにした見出し
HEADER = ["時点", "町番号", "町名", "世帯数(世帯)", "男(人)", "女(人)"]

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
    """URL の中身。5xx と接続の失敗は待って取り直し、403 などの拒否はその場で失敗にする。"""
    global _next_request
    for wait in (*RETRY_WAITS, None):
        time.sleep(max(0.0, _next_request - time.monotonic()))
        _next_request = time.monotonic() + REQUEST_INTERVAL
        try:
            with urlopen(Request(url, headers={"User-Agent": USER_AGENT}), timeout=300, context=_context()) as response:
                body = response.read()
                length = response.headers.get("Content-Length")
            if length is not None and len(body) != int(length):
                raise OSError(f"{url}: 途中で切れています（{len(body)} / {length} バイト）")
            return body
        except (URLError, OSError) as error:
            if wait is None or (isinstance(error, HTTPError) and error.code < 500):
                raise
            logger.warning(f"  retry {url}: {error}")
            time.sleep(wait)
    raise AssertionError("unreachable")


def _compact(value: str) -> str:
    """全角を半角にそろえ、空白（全角を含む）をすべて除く。"""
    return re.sub(r"\s+", "", unicodedata.normalize("NFKC", value))


def listing(package: dict) -> dict[int, dict]:
    """年 -> ファイル。ライセンスが違うとき、名前が読めないファイルがあるとき、年が重複するか抜けるときは止まる。"""
    if package.get("license_id") != LICENSE_ID:
        raise RuntimeError(f"{PACKAGE_PAGE}: ライセンスが {LICENSE_ID} ではありません: {package.get('license_id')}")
    files: dict[int, dict] = {}
    for resource in package["resources"]:
        match = re.fullmatch(r"(平成|令和)(元|\d+)年町別人口及び世帯数", _compact(resource["name"]))
        if not match or resource["format"].upper() != "CSV":
            raise ValueError(f"{PACKAGE_PAGE}: 想定にないファイルです: {resource['name']!r} {resource['format']}")
        year = {"平成": 1988, "令和": 2018}[match[1]] + (1 if match[2] == "元" else int(match[2]))
        if year in files:
            raise ValueError(f"{PACKAGE_PAGE}: {year} 年のファイルが複数あります")
        files[year] = {"id": resource["id"], "url": resource["url"]}
    if not files or sorted(files) != list(range(min(files), max(files) + 1)):
        raise ValueError(f"{PACKAGE_PAGE}: 年ごとのファイルがそろっていません: {sorted(files)}")
    return files


# ---- CSV の読み取り ----


def parse_file(data: bytes, year: int) -> dict[date, list[tuple[str, list[int]]]]:
    """1 年分の CSV。時点 -> [(町丁, [世帯数, 男, 女])]（原典の順）。"""
    where = f"{year} 年のファイル"
    lines = [row for row in csv.reader(io.StringIO(data.decode("utf-8-sig"), newline="")) if any(row)]
    if not lines or [_compact(c) for c in lines[0]] != HEADER:
        raise ValueError(f"{where}: 見出しが想定と違います: {lines[:1]}")
    points: dict[date, list] = {}
    seen: set[tuple] = set()
    for number, line in enumerate(lines[1:], 2):
        spot = f"{where} {number}行目"
        if len(line) != len(HEADER):
            raise ValueError(f"{spot}: 列の数が違います: {line}")
        cells = [c.strip() for c in line]
        match = re.fullmatch(r"(\d{4})/(\d{1,2})/1", cells[0])
        if not match or int(match[1]) != year:
            raise ValueError(f"{spot}: 時点が想定と違います: {cells[0]!r}")
        as_of = date(year, int(match[2]), 1)
        name = unicodedata.normalize("NFKC", cells[2])
        if not name or not name.isprintable() or " " in name:
            raise ValueError(f"{spot}: 町名が読めません: {cells[2]!r}")
        if not all(re.fullmatch(r"[0-9]+", c) for c in (cells[1], *cells[3:])):
            raise ValueError(f"{spot}: 数値でないセルがあります: {line}")
        for key in ((as_of, "町番号", cells[1]), (as_of, "町名", name)):
            if key in seen:
                raise ValueError(f"{spot}: 同じ{key[1]}の行が複数あります: {key[2]}")
            seen.add(key)
        points.setdefault(as_of, []).append((name, [int(c) for c in cells[3:]]))
    months = sorted(as_of.month for as_of in points)
    if not months or months != list(range(1, len(months) + 1)):
        raise ValueError(f"{where}: 1 月から続く月になっていません: {months}")
    return points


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


def population_rows(towns: list[tuple[str, list[int]]], as_of: date, url: str) -> list[dict]:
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
            "population_total": str(male + female),
            "population_male": str(male),
            "population_female": str(female),
            "source_url": url,
        }
        for order, (name, (households, male, female)) in enumerate(towns, 1)
    ]


def _write(path: Path, rows: list[dict]) -> None:
    path.write_text("".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows), encoding="utf-8")


def download_town_population(dest_dir: str) -> None:
    """年ごとの CSV を取得し、標準キーに正規化した NDJSON を出力する。取り込んだ時点と取得元 URL は source.ndjson に記録する。"""
    dest = Path(dest_dir)
    cache = dest / "files"
    cache.mkdir(parents=True, exist_ok=True)

    response = json.loads(_get(PACKAGE_API))
    if not response.get("success"):
        raise RuntimeError(f"{PACKAGE_API}: 取得に失敗しました")
    files = listing(response["result"])
    refresh_from = max(files) - REFRESH_YEARS + 1

    points: dict[date, list] = {}
    origin: dict[date, tuple[str, str]] = {}
    for year, item in sorted(files.items()):
        path = cache / f"{item['id']}.csv"
        cached = year < refresh_from and path.exists()
        data = path.read_bytes() if cached else _get(item["url"])
        parsed = parse_file(data, year)
        if not cached:
            path.write_bytes(data)
        points |= parsed
        origin |= {as_of: (item["url"], "cached" if cached else "downloaded") for as_of in parsed}

    fetched_at = datetime.now(UTC).isoformat()
    rows: list[dict] = []
    entries: list[dict] = []
    for as_of in _select_points(points):
        url, status = origin[as_of]
        towns = population_rows(points[as_of], as_of, url)
        rows += towns
        entries.append(
            {
                "kind": "town",
                "as_of_date": as_of.isoformat(),
                "page": PACKAGE_PAGE,
                "url": url,
                "fetched_at": fetched_at,
                "status": status,
                "row_count": len(towns),
            }
        )
        logger.info(f"  {as_of}: {len(towns)} towns")
    _write(dest / _OUTPUT_FILENAME, rows)
    _write(dest / _SOURCE_FILENAME, entries)
    logger.info(f"  town_population: {len(rows)} rows / {len(entries)} points")
