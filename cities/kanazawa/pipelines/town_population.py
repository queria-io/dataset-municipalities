"""金沢市「町丁別人口・世帯数」「町丁別・5歳ごと人口・世帯数」のダウンロード。

金沢市オープンデータポータル（CKAN。クリエイティブ・コモンズ 表示 = CC BY）から、住民基本台帳による町丁別の人口を取り込む。

- 町丁別の世帯数と男女別人口は、年度ごとのデータセットに、各月 1 日現在の CSV が 1 つずつある。
- 町丁別の年齢別人口は、1 つのデータセットに、各月の CSV が 1 つずつある。行の「調査年月日」は前月の末日。
- 「年齢別人口・世帯数」の CSV には、各月 1 日現在の全市の世帯数と、男女・各歳別の人口がある。最新の時点の町丁の行の和との照合に使う。
- 秘匿した町丁の値は「X」で、合算先の町丁の行に含まれる。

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
from collections import Counter
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen

logger = logging.getLogger("pipelines")

USER_AGENT = "dataset-municipalities"

SITE = "https://catalog-data.city.kanazawa.ishikawa.jp"
SEARCH_API = f"{SITE}/api/3/action/package_search?fq=organization:kanazawa&rows=1000"
AGE_DATASET = "172014-machi-betu-5sai"
TOTAL_DATASET = "172014-nenrei-setai"
# 取り込むのは CC BY のデータセットだけ。license_id がこれ以外なら止める
LICENSE_ID = "cc-by"

REQUEST_INTERVAL = 4.0
RETRY_WAITS = (30, 90)

# 毎回取得し直すファイルの年の数（最新の時点の年から数える）。それより古い時点は取得済みのものを使う
REFRESH_YEARS = 2

CITY_CODE = "17201"
CITY_NAME = "金沢市"
ROW_TOWN = "町丁"

AGE_TOTAL = "総数"
AGE_BANDS: list[tuple[str, int, int | None]] = [
    (f"{low}～{low + 4}歳", low, low + 4) for low in range(0, 85, 5)
] + [("85歳以上", 85, None)]

# NFKC・空白なしにした見出し
TOWN_HEADER = ["町丁名", "秘匿地域(x)、合算地域", "統計区", "世帯数", "人口(男)", "人口(女)"]
_AGE_LABELS = [f"{low}-{low + 4}歳の" for low in range(0, 85, 5)] + ["85歳以上の"]

# 町丁別の 2 つの表で行が食い違う、過去の時点の町丁。
# 2013-01-01 の年齢別の表は、太陽が丘第9工区の行が無くその人数がもりの里2丁目にあり、高池町の総数が秘匿されている
KNOWN_DIFFERENCES = {date(2013, 1, 1): {"もりの里2丁目", "太陽が丘第9工区", "高池町"}}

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
    """URL の中身。リクエストは REQUEST_INTERVAL 秒以上空ける。403 は取り直さずに止める。"""
    global _next_request
    for wait in (*RETRY_WAITS, None):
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
            if wait is None or (isinstance(error, HTTPError) and error.code == 403):
                raise
            logger.warning(f"  retry {url}: {error}")
            time.sleep(wait)
    raise AssertionError("unreachable")


# ---- ファイルの一覧 ----


def _compact(value: str) -> str:
    """全角を半角にそろえ、空白（全角を含む）をすべて除く。"""
    return re.sub(r"\s+", "", unicodedata.normalize("NFKC", value))


def listing(packages: list[dict]) -> tuple[dict[date, dict], dict[date, dict], dict]:
    """時点 -> ファイル（町丁別の世帯数と人口、年齢別人口）と、全市の値のファイル。"""
    town: dict[date, dict] = {}
    age: dict[date, dict] = {}
    totals: list[dict] = []

    for package in packages:
        files = []
        for resource in package["resources"]:
            name = _compact(resource["name"])
            item = {"url": resource["url"], "id": resource["id"], "page": f"{SITE}/dataset/{package['name']}"}
            if match := re.fullmatch(r"町丁別人口・世帯数\((平成|令和)(元|\d+)年(\d+)月1日現在\)\.csv", name):
                year = {"平成": 1988, "令和": 2018}[match[1]] + (1 if match[2] == "元" else int(match[2]))
                files.append((town, date(year, int(match[3]), 1), item))
            elif package["name"] == AGE_DATASET:
                match = re.fullmatch(r"金沢市_町丁別・年齢5歳階級別人口\((\d{4})年(\d+)月\)\.csv", name)
                if not match:
                    raise ValueError(f"{item['page']}: 想定にないファイル名です: {resource['name']}")
                files.append((age, date(int(match[1]), int(match[2]), 1), item))
            elif package["name"] == TOTAL_DATASET:
                totals.append(item)
                files.append((None, None, item))
        if files and package.get("license_id") != LICENSE_ID:
            raise RuntimeError(f"{SITE}/dataset/{package['name']}: ライセンスが CC BY ではありません")
        for target, as_of, item in files:
            if target is None:
                continue
            if as_of in target:
                raise ValueError(f"{as_of}: ファイルが複数あります: {target[as_of]['url']} / {item['url']}")
            target[as_of] = item
    if not town or not age or len(totals) != 1:
        raise RuntimeError(f"ファイルが見つかりません: {SITE}")
    return town, age, totals[0]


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


def _name(cell: str) -> str:
    """町丁の名前。異体字セレクタは時点によって付いたり付かなかったりするので除く。"""
    return re.sub("[\ufe00-\ufe0f\U000e0100-\U000e01ef]", "", _compact(cell))


def read_csv(data: bytes) -> list[list[str]]:
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = data.decode("cp932")
    return [row for row in csv.reader(io.StringIO(text)) if any(cell.strip() for cell in row)]


def _value(cell: str, where: str) -> int | None:
    """人数のセル。「X」（秘匿）は None。"""
    text = _compact(cell)
    if text.upper() == "X":
        return None
    if not re.fullmatch(r"\d+", text):
        raise ValueError(f"{where}: 数値ではありません: {cell!r}")
    return int(text)


def parse_town(rows: list[list[str]], where: str) -> list[tuple[str, list[int | None]]]:
    """町丁別の世帯数と人口。(町丁, [世帯数, 男, 女])。秘匿した町丁の値は 3 つとも None。"""
    if not rows or [_compact(c) for c in rows[0]] != TOWN_HEADER:
        raise ValueError(f"{where}: 見出しが想定と違います: {rows[:1]}")
    towns = []
    for index, row in enumerate(rows[1:], 2):
        spot = f"{where} {index}行目"
        if len(row) != len(TOWN_HEADER) or not (name := _name(row[0])):
            raise ValueError(f"{spot}: 行が想定と違います: {row}")
        values = [_value(cell, spot) for cell in row[3:]]
        # 町丁の名前が「0」で値がすべて 0 の行は、町丁の行ではない
        if name == "0" and values == [0, 0, 0]:
            continue
        if None in values and values != [None, None, None]:
            raise ValueError(f"{spot}: 秘匿した値と数値が混ざっています: {row}")
        towns.append((name, values))
    return towns


def parse_city(rows: list[list[str]]) -> dict[date, tuple[int, int, int]]:
    """「年齢別人口・世帯数」。時点 -> 全市の (世帯数, 男, 女)。"""
    header = [_compact(c) for c in rows[0]]
    male = [i for i, name in enumerate(header) if name.endswith("(男)")]
    female = [i for i, name in enumerate(header) if name.endswith("(女)")]
    if header[:2] != ["年月日", "世帯数"] or not male or len(male) != len(female):
        raise ValueError(f"年齢別人口・世帯数: 見出しが想定と違います: {header[:4]}")
    totals = {}
    for row in rows[1:]:
        match = re.fullmatch(r"([HR])(\d+)\.(\d+)\.1現在", _compact(row[0]))
        if not match:
            raise ValueError(f"年齢別人口・世帯数: 年月日が想定と違います: {row[0]!r}")
        as_of = date({"H": 1988, "R": 2018}[match[1]] + int(match[2]), int(match[3]), 1)
        cells = [_compact(c).replace(",", "") or "0" for c in row]
        totals[as_of] = (int(cells[1]), sum(int(cells[i]) for i in male), sum(int(cells[i]) for i in female))
    return totals


def parse_age(rows: list[list[str]], as_of: date, where: str) -> list[tuple[str, list]]:
    """町丁別の年齢別人口。(町丁, [(総数, 男, 女) を、総数と AGE_BANDS の順に並べたもの])。秘匿した値は None。"""
    header = [_compact(c) for c in rows[0]]
    names = ["調査年月日", "地域名", "総人口", "男性", "女性"]
    names += [label + sex for label in _AGE_LABELS for sex in ("男性", "女性")]
    if any(header.count(name) != 1 for name in names):
        raise ValueError(f"{where}: 見出しが想定と違います: {header}")
    columns = [header.index(name) for name in names]
    survey = as_of - timedelta(days=1)
    towns = []
    for index, raw in enumerate(rows[1:], 2):
        spot = f"{where} {index}行目"
        row = [raw[c] if c < len(raw) else "" for c in columns]
        parts = re.split(r"[-/]", _compact(row[0]))
        if len(parts) != 3 or date(*map(int, parts)) != survey:
            raise ValueError(f"{spot}: 調査年月日が {survey} ではありません: {row[0]!r}")
        name = _name(row[1])
        if not name:
            raise ValueError(f"{spot}: 町丁の名前がありません")
        total, male, female, *bands = [_value(cell, spot) for cell in row[2:]]
        if (total is None) != (male is None) or (male is None) != (female is None):
            raise ValueError(f"{spot}: 秘匿した値と数値が混ざっています: {name}")
        if total is not None and male + female != total:
            raise ValueError(f"{spot}: {name} の男女の和が合いません")
        if None in bands:
            if any(v is not None for v in bands):
                raise ValueError(f"{spot}: 秘匿した年齢の値と数値が混ざっています: {name}")
        elif total is None or [sum(bands[0::2]), sum(bands[1::2])] != [male, female]:
            raise ValueError(f"{spot}: {name} の年齢の和が合いません")
        values = [(total, male, female)]
        values += [(None if m is None else m + f, m, f) for m, f in zip(bands[0::2], bands[1::2])]
        towns.append((name, values))
    return towns


# ---- 検査と行の組み立て ----


def check_city(towns: list, totals: dict, as_of: date, latest: date) -> None:
    """最新の時点の町丁の行の和（世帯数・男・女）が、全市の値と一致することを確かめる。

    過去の時点は照合しない（dbt の stats_town_population_total が固定の値と比べる）。全市の値のファイルは毎月上書きされるので、
    過去の値が直されても取得は止めない。
    """
    if as_of != latest:
        return
    if as_of not in totals:
        raise ValueError(f"{as_of}: 年齢別人口・世帯数に全市の値がありません")
    total = tuple(sum(values[i] or 0 for _, values in towns) for i in range(3))
    if total != totals[as_of]:
        raise ValueError(f"{as_of}: 町丁の和 {total} が全市の値 {totals[as_of]} と合いません")


def check_match(towns: list, ages: list, as_of: date) -> None:
    """同じ時点の 2 つの表で、町丁の名前と男女の人口が一致することを確かめる。"""
    known = KNOWN_DIFFERENCES.get(as_of, set())
    left = Counter((name, values[1], values[2]) for name, values in towns if name not in known)
    right = Counter((name, values[0][1], values[0][2]) for name, values in ages if name not in known)
    if left != right:
        difference = list((left - right) + (right - left))[:5]
        raise ValueError(f"{as_of}: 町丁別の世帯数と人口と、年齢別人口の町丁が合いません: {difference}")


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


def _text(value: int | None) -> str:
    return "" if value is None else str(value)


def population_rows(towns: list, as_of: date, url: str) -> list[dict]:
    rows = []
    for order, (name, (households, male, female)) in enumerate(towns, 1):
        rows.append(
            _base_row(as_of, order, name)
            | {
                "household_total": _text(households),
                "population_total": _text(None if male is None else male + female),
                "population_male": _text(male),
                "population_female": _text(female),
                "source_url": url,
            }
        )
    return rows


def age_rows(towns: list, as_of: date, url: str) -> list[dict]:
    rows = []
    for order, (name, values) in enumerate(towns, 1):
        groups = [(AGE_TOTAL, None, None), *AGE_BANDS]
        for (group, low, high), (total, male, female) in zip(groups, values, strict=True):
            rows.append(
                _base_row(as_of, order, name)
                | {
                    "age_group": group,
                    "age_from": _text(low),
                    "age_to": _text(high),
                    "population_total": _text(total),
                    "population_male": _text(male),
                    "population_female": _text(female),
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

    result = json.loads(_get(SEARCH_API))["result"]
    if result["count"] != len(result["results"]):
        raise RuntimeError(f"データセットの一覧を取り切れていません: {SEARCH_API}")
    town_files, age_files, total_file = listing(result["results"])

    status: dict[str, str] = {}

    def fetch(item: dict, cached: bool) -> list[list[str]]:
        path = cache / f"{item['id']}.csv"
        if cached and path.exists():
            status[item["id"]] = "cached"
        else:
            path.write_bytes(_get(item["url"]))
            status[item["id"]] = "downloaded"
        return read_csv(path.read_bytes())

    city = parse_city(fetch(total_file, cached=False))
    fetched_at = datetime.now(UTC).isoformat()
    entries, population, by_age = [], [], []

    def record(kind: str, as_of: date, item: dict, count: int) -> None:
        entries.append(
            {
                "kind": kind,
                "as_of_date": as_of.isoformat(),
                "page": item["page"],
                "url": item["url"],
                "fetched_at": fetched_at,
                "status": status[item["id"]],
                "row_count": count,
            }
        )

    town_points, age_points = _select_points(town_files), _select_points(age_files)
    refresh_from = max(town_points).year - REFRESH_YEARS + 1
    if set(town_points) != set(age_points):
        raise ValueError(f"町丁別の 2 つの表の時点が違います: {sorted(set(town_points) ^ set(age_points))}")
    for as_of in town_points:
        cached = as_of.year < refresh_from
        town_item, age_item = town_files[as_of], age_files[as_of]
        towns = parse_town(fetch(town_item, cached), f"{as_of} 町丁別人口・世帯数")
        ages = parse_age(fetch(age_item, cached), as_of, f"{as_of} 年齢別人口")
        check_city(towns, city, as_of, latest=town_points[-1])
        check_match(towns, ages, as_of)
        rows, by_age_rows = population_rows(towns, as_of, town_item["url"]), age_rows(ages, as_of, age_item["url"])
        population += rows
        by_age += by_age_rows
        record("population", as_of, town_item, len(rows))
        record("age", as_of, age_item, len(by_age_rows))
        logger.info(f"  {as_of}: population {len(rows)} rows, age {len(by_age_rows)} rows")
    _write(dest / _OUTPUT_FILENAME, population)
    _write(dest / _AGE_OUTPUT_FILENAME, by_age)
    _write(dest / _SOURCE_FILENAME, entries)
    logger.info(f"  town_population: {len(population)} rows, by_age: {len(by_age)} rows / {len(town_points)} points")
