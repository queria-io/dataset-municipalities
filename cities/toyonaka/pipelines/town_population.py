"""豊中市の町丁目別の世帯数・人口と、町丁目別の年齢別人口のダウンロード。

BODIK ODCS の豊中市のデータセット（クリエイティブ・コモンズ 表示 4.0 国際）から、住民基本台帳の集計を取り込む。

- 「住民基本台帳世帯人口数調査」の「町丁目別世帯人口数（csv）」: 1 つの CSV に全時点（2013 年 4 月末から月ごと）。
  町丁目ごとの世帯数と男女別・日本人外国人別の人口。市全体の行は無い。
- 「年齢別人口【町丁目別・校区別等】」の CSV: 町丁目別（2007 年 10 月から 4 月と 10 月。期間で 2 ファイル）、
  町別、豊中市全域。1 行が時点 × 地区 × 1 歳の男女別人口。

取り込む時点は、各年の 1 月 1 日に最も近い時点と最新の時点だけ（_select_points）。型変換は dbt 側で行う。
"""

import csv
import http.client
import io
import json
import logging
import re
import time
import unicodedata
from collections import defaultdict
from datetime import UTC, date, datetime
from pathlib import Path
from urllib.parse import quote
from urllib.request import Request, urlopen

logger = logging.getLogger("pipelines")

USER_AGENT = "dataset-municipalities"

API = "https://data.bodik.jp/api/3/action/package_show?id="
HOUSEHOLD_PACKAGE = "272035_jinkou_jumin"
AGE_PACKAGE = "272035_jinkou_age"
# 取り込むのは商用利用と再配布が許諾された CC BY 4.0 のデータセットだけ
LICENSE_ID = "cc-by-40-intl"

TOWN_RESOURCE = "町丁目別世帯人口数（csv）"
AGE_RESOURCE_PREFIX = "町丁目別人口_"
BLOCK_RESOURCE = "町別人口（csv）"
CITY_RESOURCE = "豊中市全域人口（csv）"
# ファイルが置き換わらない（期間が閉じている）リソース。取得済みなら使う
CLOSED_RESOURCES = ("町丁目別人口_2020年以前（csv）",)

# BODIK は短い間隔の一括アクセスで IP を止める
REQUEST_INTERVAL = 5.0
RETRIES = 3

CITY_CODE = "27203"
CITY_NAME = "豊中市"
ROW_CITY, ROW_TOWN = "市", "町丁"

# 年齢別の原典が持つ地区の和が、市全域の値と一致する最初の時点。
# これより前の町丁目別のファイルには載っていない町丁目があり、和が市全域より少ない
AGE_COMPLETE_FROM = date(2015, 4, 1)
# 年齢別の時点のうち、世帯人口の CSV に同じ日付が無くてもよい期間の終わり
MONTHLY_FROM = date(2014, 4, 1)
AGE_TOP = 100
# 町丁目別の 1 歳ごとの人数が市全域のファイルと合わない過去の時点（町丁目ごとの人口は世帯人口の CSV と合う）。
# この時点は年齢ごとの照合をせず、町丁目ごとの人口の照合だけをする
AGE_SPLIT_DIFFERS = (date(2026, 4, 1),)

_SOURCE_FILENAME = "source.ndjson"
_OUTPUT_FILENAME = "town_population.ndjson"
_AGE_OUTPUT_FILENAME = "town_population_by_age.ndjson"


# ---- 取得 ----


_next_request = 0.0


def _get(url: str) -> bytes:
    """URL の中身。リクエストは REQUEST_INTERVAL 秒以上空ける。403 は取り直さない。"""
    global _next_request
    url = quote(url, safe=":/?=&%")
    for attempt in range(RETRIES):
        time.sleep(max(0.0, _next_request - time.monotonic()))
        _next_request = time.monotonic() + REQUEST_INTERVAL
        try:
            with urlopen(Request(url, headers={"User-Agent": USER_AGENT}), timeout=600) as resp:
                body = resp.read()
                length = resp.headers.get("Content-Length")
            if length is not None and len(body) != int(length):
                raise OSError(f"{url}: 途中で切れています（{len(body)} / {length} バイト）")
            return body
        except (OSError, http.client.HTTPException) as error:
            if getattr(error, "code", None) == 403 or attempt == RETRIES - 1:
                raise
            logger.warning(f"  retry {url}: {error}")
    raise AssertionError("unreachable")


def package(name: str) -> dict[str, str]:
    """データセットのリソース名 -> URL。ライセンスが CC BY 4.0 でなければ止める。"""
    result = json.loads(_get(API + name))["result"]
    if result.get("license_id") != LICENSE_ID:
        raise RuntimeError(f"{name}: ライセンスが CC BY 4.0 ではありません: {result.get('license_id')!r}")
    return {resource["name"]: resource["url"] for resource in result["resources"]}


def _fetch_file(url: str, path: Path, cached: bool) -> str:
    """CSV を path に置く。cached で path があれば取得しない。"""
    if cached and path.exists():
        return "cached"
    body = _get(url)
    if not body.removeprefix(b"\xef\xbb\xbf").lstrip(b'"').startswith(b"ID"):
        raise OSError(f"{url}: CSV ではありません")
    path.write_bytes(body)
    return "downloaded"


# ---- CSV の読み取り ----


def _town_name(value: str) -> str:
    """町丁目の名前を、2 つの原典でそろえる。

    全角の数字と互換漢字を NFKC でそろえ、空白、異体字セレクタ、異体字が落ちて残った「?」を除き、
    「蛍」は町名の表記の「螢」にする。
    """
    text = unicodedata.normalize("NFKC", value)
    text = re.sub("[\\s?\ufe00-\ufe0f\U000e0100-\U000e01ef]", "", text)
    return text.replace("蛍", "螢")


def _date(value: str) -> date:
    year, month, day = re.split("[-/]", value.strip())
    return date(int(year), int(month), int(day))


def _count(value: str) -> int:
    number = int(value.strip().replace(",", ""))
    if number < 0:
        raise ValueError(f"人数が負です: {value!r}")
    return number


def _reader(path: Path, columns: list[str]):
    with path.open(encoding="utf-8-sig", newline="") as file:
        reader = csv.reader(file)
        header = next(reader)
        if header != columns:
            raise ValueError(f"{path.name}: 見出しが想定と違います: {header}")
        yield from reader


def read_households(path: Path) -> dict[date, dict[str, tuple[int, int, int, int]]]:
    """時点 -> 町丁目（原典の並び） -> (世帯数, 人口, 男, 女)。内訳の和が合わなければ止める。"""
    columns = ["ID", "基準日", "管轄", "町名（丁目）"]
    columns += [f"世帯数_{k}" for k in ("日本人", "外国人", "複数世帯", "計")]
    columns += [f"人口_{n}_{s}" for n in ("日本人", "外国人", "合計") for s in ("男", "女", "計")]
    columns[-1] = "人口_合計"
    points: dict[date, dict] = defaultdict(dict)
    for row in _reader(path, columns):
        as_of, name = _date(row[1]), _town_name(row[3])
        japanese_h, foreign_h, mixed_h, households, jm, jf, jt, fm, ff, ft, male, female, total = map(_count, row[4:])
        if (
            japanese_h + foreign_h + mixed_h != households
            or (jm + jf, fm + ff, male + female) != (jt, ft, total)
            or (jm + fm, jf + ff) != (male, female)
        ):
            raise ValueError(f"{as_of} {name}: 内訳の和が合いません")
        if name in points[as_of]:
            raise ValueError(f"{as_of} {name}: 行が複数あります")
        points[as_of][name] = (households, total, male, female)
    return dict(points)


def read_ages(path: Path, area_column: str) -> dict[date, dict[str, dict[int, tuple[int, int]]]]:
    """時点 -> 地区（原典の並び） -> 年齢 -> (男, 女)。"""
    points: dict[date, dict] = defaultdict(dict)
    for row in _reader(path, ["ID", "基準日", area_column, "年齢", "男数", "女数", "合計"]):
        as_of, name, age = _date(row[1]), _town_name(row[2]), _count(row[3])
        male, female, total = _count(row[4]), _count(row[5]), _count(row[6])
        if male + female != total:
            raise ValueError(f"{as_of} {name} {age}歳: 男女の和が合いません")
        ages = points[as_of].setdefault(name, {})
        if age in ages:
            raise ValueError(f"{as_of} {name} {age}歳: 行が複数あります")
        ages[age] = (male, female)
    return dict(points)


# ---- 検査と行の組み立て ----


def city_ages(points: dict) -> dict[date, dict[int, tuple[int, int]]]:
    """市全域のファイルの、時点 -> 年齢 -> (男, 女)。"""
    for as_of, areas in points.items():
        if list(areas) != [f"{CITY_NAME}全域"]:
            raise ValueError(f"{as_of}: 市全域のファイルに想定にない地区があります: {list(areas)}")
    return {as_of: areas[f"{CITY_NAME}全域"] for as_of, areas in points.items()}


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


def _total(ages: dict[int, tuple[int, int]]) -> int:
    return sum(male + female for male, female in ages.values())


def repair_towns(towns: dict, blocks: dict, households: dict, where: str) -> dict:
    """丁目の無い町は、町丁目別と町別の両方に同じ名前の行がある。町丁目別の人口が世帯人口の CSV と違い、
    町別の人口が一致するときは、町別の行を使う（町丁目別のファイルの一部の年齢が欠けた値になることがある）。"""
    repaired = dict(towns)
    for name, ages in towns.items():
        if name not in blocks or name not in households:
            continue
        expected = households[name][1]
        if _total(ages) != expected and _total(blocks[name]) == expected:
            logger.warning(f"  {where} {name}: 町丁目別の {_total(ages)} 人を町別の {expected} 人にする")
            repaired[name] = blocks[name]
    return repaired


def check_ages(as_of: date, towns: dict, city: dict, households: dict | None) -> None:
    """町丁目の和と市全域（年齢・男女ごと）、町丁目の人口と世帯人口の CSV を照合する。"""
    sums: dict[int, list[int]] = defaultdict(lambda: [0, 0])
    for ages in towns.values():
        for age, (male, female) in ages.items():
            sums[age][0] += male
            sums[age][1] += female
    complete = as_of >= AGE_COMPLETE_FROM
    for age in set() if as_of in AGE_SPLIT_DIFFERS else set(sums) | set(city):
        town, whole = tuple(sums.get(age, (0, 0))), city.get(age, (0, 0))
        if (town != whole) if complete else (town[0] > whole[0] or town[1] > whole[1]):
            raise ValueError(f"{as_of} {age}歳: 町丁目の和 {town} と市全域 {whole} が合いません")
    if as_of in AGE_SPLIT_DIFFERS:
        total, whole = sum(m + f for m, f in sums.values()), _total(city)
        if total != whole:
            raise ValueError(f"{as_of}: 町丁目の和 {total} と市全域 {whole} が合いません")
    if households is None:
        if as_of >= MONTHLY_FROM:
            raise ValueError(f"{as_of}: 世帯人口の CSV に同じ時点がありません")
        return
    if complete:
        for name in set(towns) | set(households):
            town = _total(towns.get(name, {}))
            expected = households.get(name, (0, 0))[1]
            if town != expected:
                raise ValueError(f"{as_of} {name}: 年齢別の和 {town} と世帯人口の CSV {expected} が合いません")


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


def population_rows(as_of: date, towns: dict, url: str) -> list[dict]:
    """市の行（町丁目の和。原典に市の行は無い）と町丁目の行。"""
    city = tuple(map(sum, zip(*towns.values())))
    keys = ("household_total", "population_total", "population_male", "population_female")
    entries = [(ROW_CITY, "", city)] + [(ROW_TOWN, name, values) for name, values in towns.items()]
    return [
        _base_row(as_of, order, row_type, name) | dict(zip(keys, map(str, values))) | {"source_url": url}
        for order, (row_type, name, values) in enumerate(entries, 1)
    ]


def age_rows(as_of: date, towns: dict, city: dict, urls: dict[str, str], city_url: str) -> list[dict]:
    """市の行（市全域のファイル）と町丁目の行を、総数、0歳〜99歳、100歳以上の 102 行ずつにする。
    原典に行が無い年齢は 0 人。urls は町丁目 -> 値を取ったファイル。"""
    groups = [("総数", None, None, range(1000))]
    groups += [(f"{age}歳", age, age, [age]) for age in range(AGE_TOP)]
    groups += [(f"{AGE_TOP}歳以上", AGE_TOP, None, range(AGE_TOP, 1000))]
    entries = [(ROW_CITY, "", city, city_url)]
    entries += [(ROW_TOWN, name, ages, urls[name]) for name, ages in towns.items()]
    rows = []
    for order, (row_type, name, ages, url) in enumerate(entries, 1):
        for group, low, high, members in groups:
            values = [value for age, value in ages.items() if age in members]
            male, female = sum(m for m, _ in values), sum(f for _, f in values)
            rows.append(
                _base_row(as_of, order, row_type, name)
                | {
                    "age_group": group,
                    "age_from": "" if low is None else str(low),
                    "age_to": "" if high is None else str(high),
                    "population_total": str(male + female),
                    "population_male": str(male),
                    "population_female": str(female),
                    "source_url": url,
                }
            )
    return rows


def _write(path: Path, rows) -> None:
    with path.open("w", encoding="utf-8") as file:
        for row in rows:
            file.write(json.dumps(row, ensure_ascii=False) + "\n")


def download_town_population(dest_dir: str) -> None:
    """CSV を取得し、標準キーに正規化した NDJSON を出力する。取り込んだ時点と取得元 URL は source.ndjson に記録する。"""
    dest = Path(dest_dir)
    cache = dest / "files"
    cache.mkdir(parents=True, exist_ok=True)

    resources = package(HOUSEHOLD_PACKAGE) | package(AGE_PACKAGE)
    age_names = sorted(n for n in resources if n.startswith(AGE_RESOURCE_PREFIX) and n.endswith("（csv）"))
    needed = [TOWN_RESOURCE, BLOCK_RESOURCE, CITY_RESOURCE, *age_names]
    if not age_names or not set(needed) <= set(resources):
        raise RuntimeError(f"ファイルが見つかりません: {needed}")
    paths, statuses = {}, {}
    for name in needed:
        url = resources[name]
        paths[name] = cache / url.rsplit("/", 1)[-1]
        statuses[name] = _fetch_file(url, paths[name], name in CLOSED_RESOURCES)

    households = read_households(paths[TOWN_RESOURCE])
    blocks = read_ages(paths[BLOCK_RESOURCE], "町目別")
    city = city_ages(read_ages(paths[CITY_RESOURCE], "町目別"))
    ages: dict[date, dict] = {}
    age_resource: dict[date, str] = {}
    for name in age_names:
        for as_of, towns in read_ages(paths[name], "町丁目別").items():
            if as_of in ages:
                raise ValueError(f"{as_of}: 町丁目別の年齢別人口が 2 つのファイルにあります")
            ages[as_of], age_resource[as_of] = towns, name

    fetched_at = datetime.now(UTC).isoformat()
    entries: list[dict] = []

    def record(kind: str, as_of: date, name: str, count: int) -> None:
        entries.append(
            {
                "kind": kind,
                "as_of_date": as_of.isoformat(),
                "page": "https://data.bodik.jp/dataset/" + (HOUSEHOLD_PACKAGE if kind == "population" else AGE_PACKAGE),
                "url": resources[name],
                "fetched_at": fetched_at,
                "status": statuses[name],
                "row_count": count,
            }
        )

    # 市全域の年齢別人口がある時点では、町丁目の和の男女別の人口も市全域と一致することを確かめる
    for as_of, towns in households.items():
        if as_of >= AGE_COMPLETE_FROM and as_of in city:
            expected = tuple(map(sum, zip(*city[as_of].values())))
            actual = tuple(map(sum, zip(*(v[2:] for v in towns.values()))))
            if actual != expected:
                raise ValueError(f"{as_of}: 世帯人口の町丁目の和 {actual} と市全域 {expected} が合いません")

    population = []
    for as_of in _select_points(households):
        rows = population_rows(as_of, households[as_of], resources[TOWN_RESOURCE])
        population += rows
        record("population", as_of, TOWN_RESOURCE, len(rows))

    by_age = []
    for as_of in _select_points(ages):
        towns = repair_towns(ages[as_of], blocks.get(as_of, {}), households.get(as_of, {}), str(as_of))
        check_ages(as_of, towns, city[as_of], households.get(as_of))
        urls = {
            town: resources[age_resource[as_of] if values is ages[as_of][town] else BLOCK_RESOURCE]
            for town, values in towns.items()
        }
        rows = age_rows(as_of, towns, city[as_of], urls, resources[CITY_RESOURCE])
        by_age += rows
        record("age", as_of, age_resource[as_of], len(rows))

    _write(dest / _OUTPUT_FILENAME, population)
    _write(dest / _AGE_OUTPUT_FILENAME, by_age)
    _write(dest / _SOURCE_FILENAME, entries)
    logger.info(f"  town_population: {len(population)} rows, by_age: {len(by_age)} rows")
