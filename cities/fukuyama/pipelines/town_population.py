"""福山市「町別人口」のダウンロード。

福山市オープンデータカタログ（CKAN）の「町別人口」（クリエイティブ・コモンズ 表示）から、町丁・大字別の
世帯数、男女別人口、5 歳階級別の人口を取り込む。

- ファイルは時点ごとの CSV（UTF-8、BOM 付き）で、名前は「<西暦>年3月　町別人口一覧表」。3 月末の値として扱う。
- 列は、住所、世帯数、人口総数、男、女に続けて、0～4歳から 110歳以上までの 5 歳階級。2012 年は男女計の階級だけ、
  2013 年からは男の階級の後に女の階級が並ぶ。
- 行は、全市の「合計」、「住居表示未決定分」、町丁・大字の順。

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

SITE = "https://data.city.fukuyama.hiroshima.jp"
PAGE = SITE + "/dataset/population_town"
API = SITE + "/api/3/action/package_show?id=population_town"
# カタログの license_id がこの値でなければ取り込まずに止まる
LICENSE_ID = "cc-by"

# 毎回取得し直すファイルの数（新しい時点から数える）
REFRESH_FILES = 2
REQUEST_INTERVAL = 1.0
RETRIES = 5

CITY_CODE = "34207"
CITY_NAME = "福山市"

ROW_CITY = "市"
ROW_TOWN = "町丁"
ROW_OTHER = "その他"

_CITY_LABEL = "合計"
_UNDECIDED_LABEL = "住居表示未決定分"

AGE_TOTAL = "総数"
AGE_BANDS: list[tuple[str, int, int | None]] = [
    (f"{low}～{low + 4}歳", low, low + 4) for low in range(0, 110, 5)
] + [("110歳以上", 110, None)]

_BASE_HEADER = ["住所", "世帯数", "人口総数", "男", "女"]
_RANGES = [f"{low}～{low + 4}" for low in range(0, 110, 5)]
# 男女計の階級だけの見出しと、男女別の階級の見出し
_TOTAL_HEADER = _BASE_HEADER + [f"{r}歳" for r in _RANGES] + ["110歳以上"]
_SEX_HEADER = _BASE_HEADER + [f"{r}{sex}" for sex in ("男", "女") for r in [*_RANGES, "110以上"]]

_VALUE_KEYS = ("household_total", "population_total", "population_male", "population_female")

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


def listing(package: dict) -> dict[date, dict]:
    """package_show の result -> {時点: ファイル}。ライセンスやファイルの名前が想定と違えば止まる。"""
    if package.get("license_id") != LICENSE_ID:
        raise RuntimeError(f"{PAGE}: ライセンスが {LICENSE_ID} ではありません: {package.get('license_id')!r}")
    files: dict[date, dict] = {}
    for resource in package["resources"]:
        name = "".join(unicodedata.normalize("NFKC", resource["name"]).split())
        match = re.fullmatch(r"(\d{4})年3月町別人口一覧表", name)
        if not match or resource["format"].upper() != "CSV":
            raise ValueError(f"{PAGE}: 想定にないファイルです: {resource['name']!r} {resource['format']!r}")
        as_of = date(int(match[1]), 3, 31)
        if as_of in files:
            raise ValueError(f"{as_of}: ファイルが複数あります: {files[as_of]['url']} / {resource['url']}")
        if not resource["url"].startswith(SITE + "/"):
            raise ValueError(f"{PAGE}: ファイルが配布元の外にあります: {resource['url']}")
        files[as_of] = {"id": resource["id"], "url": resource["url"]}
    if not files:
        raise RuntimeError(f"{PAGE}: ファイルがありません")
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


# ---- CSV の読み取りと行の組み立て ----


def parse_csv(data: bytes, where: str) -> tuple[bool, list[tuple[str, str, list[int]]]]:
    """(男女別の階級があるか, [(行の区分, 名前, 値)])。値は見出しの 2 列目以降。全市の行が先頭。

    どの列も全市の行が残りの行の和と一致し、どの行も男女の和と年齢階級の和が合うことを確かめる。
    """
    rows = list(csv.reader(io.StringIO(data.decode("utf-8-sig"), newline="")))
    header = [unicodedata.normalize("NFKC", c).replace("~", "～").strip() for c in rows[0]] if rows else []
    if header not in (_TOTAL_HEADER, _SEX_HEADER):
        raise ValueError(f"{where}: 見出しが想定と違います: {header}")
    by_sex = header == _SEX_HEADER
    entries: list[tuple[str, str, list[int]]] = []
    for number, row in enumerate(rows[1:], 2):
        spot = f"{where} {number}行目"
        if len(row) != len(header) or not all(re.fullmatch(r"[0-9]+", c) for c in row[1:]):
            raise ValueError(f"{spot}: 行が想定と違います: {row[:5]}")
        name = "".join(unicodedata.normalize("NFKC", row[0]).split())
        if not name:
            raise ValueError(f"{spot}: 名前がありません")
        values = [int(c) for c in row[1:]]
        _, total, male, female = values[:4]
        if male + female != total:
            raise ValueError(f"{spot}: {name} の男女の和が人口と合いません")
        ages = values[4:]
        if by_sex:
            half = len(AGE_BANDS)
            sums_match = sum(ages[:half]) == male and sum(ages[half:]) == female
        else:
            sums_match = sum(ages) == total
        if not sums_match:
            raise ValueError(f"{spot}: {name} の年齢の和が合いません")
        row_type = {_CITY_LABEL: ROW_CITY, _UNDECIDED_LABEL: ROW_OTHER}.get(name, ROW_TOWN)
        entries.append((row_type, "" if row_type == ROW_CITY else name, values))
    if [t for t, _, _ in entries].count(ROW_CITY) != 1 or entries[0][0] != ROW_CITY:
        raise ValueError(f"{where}: 先頭の合計の行がありません")
    if len({name for _, name, _ in entries}) != len(entries):
        raise ValueError(f"{where}: 同じ名前の行が複数あります")
    if [sum(column) for column in zip(*(v for _, _, v in entries[1:]))] != entries[0][2]:
        raise ValueError(f"{where}: 町丁の和が合計の行と合いません")
    return by_sex, entries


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


def parse_point(as_of: date, data: bytes, url: str) -> tuple[list[dict], list[dict]]:
    """1 つの時点の (町丁別人口の行, 年齢別の行)。"""
    by_sex, entries = parse_csv(data, str(as_of))
    population, by_age = [], []
    for order, (row_type, name, values) in enumerate(entries, 1):
        base = _base_row(as_of, order, row_type, name)
        population.append(base | dict(zip(_VALUE_KEYS, map(str, values[:4]))) | {"source_url": url})
        ages = values[4:]
        if by_sex:
            males, females = ages[: len(AGE_BANDS)], ages[len(AGE_BANDS) :]
            groups = [(m + f, m, f) for m, f in zip(males, females)]
            whole = tuple(values[1:4])
        else:
            groups = [(n, None, None) for n in ages]
            # 年齢の表の男女別の値は、階級にも男女がある時点だけに入れる
            whole = (values[1], None, None)
        for (group, low, high), (total, male, female) in zip(
            [(AGE_TOTAL, None, None), *AGE_BANDS], [whole, *groups]
        ):
            by_age.append(
                base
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
    return population, by_age


def _write(path: Path, rows: list[dict]) -> None:
    path.write_text("".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows), encoding="utf-8")


def download_town_population(dest_dir: str) -> None:
    """各時点のファイルを取得し、標準キーに正規化した NDJSON を出力する。取り込んだ時点と取得元 URL は source.ndjson に記録する。"""
    dest = Path(dest_dir)
    cache = dest / "files"
    cache.mkdir(parents=True, exist_ok=True)

    package = json.loads(_get(API))
    if not package.get("success"):
        raise RuntimeError(f"{API}: 取得に失敗しました")
    files = listing(package["result"])
    points = _select_points(files)
    refresh = set(points[-REFRESH_FILES:])

    fetched_at = datetime.now(UTC).isoformat()
    entries, population, by_age = [], [], []
    for as_of in points:
        url = files[as_of]["url"]
        path = cache / f"{files[as_of]['id']}_{url.rsplit('/', 1)[-1]}"
        cached = path.exists() and as_of not in refresh
        body = path.read_bytes() if cached else _get(url)
        rows, ages = parse_point(as_of, body, url)
        if not cached:
            path.write_bytes(body)
        population += rows
        by_age += ages
        for kind, count in (("population", len(rows)), ("age", len(ages))):
            entries.append(
                {
                    "kind": kind,
                    "as_of_date": as_of.isoformat(),
                    "page": PAGE,
                    "url": url,
                    "fetched_at": fetched_at,
                    "status": "cached" if cached else "downloaded",
                    "row_count": count,
                }
            )
        logger.info(f"  {as_of}: population {len(rows)} rows, age {len(ages)} rows")
    _write(dest / _OUTPUT_FILENAME, population)
    _write(dest / _AGE_OUTPUT_FILENAME, by_age)
    _write(dest / _SOURCE_FILENAME, entries)
    logger.info(f"  town_population: {len(population)} rows, by_age: {len(by_age)} rows / {len(points)} points")
