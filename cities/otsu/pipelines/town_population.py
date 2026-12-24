"""大津市「地域・年齢別人口」のダウンロード。

大津市オープンデータ（BODIK の CKAN、CC BY）から、住民基本台帳による学区別と町丁別の世帯数と人口を取り込む。

- 1 つの時点に 1 つのデータセットがあり、町丁別（題名に「【町丁別】」がある）と学区別（無い）に分かれる。どちらも CSV は
  1 行が 1 区域で、総人口・男性・女性・18 階級の男女別人口・世帯数の列を持つ。
- 学区別の CSV は、全市（市全体）の行と学区の行。町丁別があって学区別が公開されていない時点は、町丁別の市全体の行を
  全市の行にし、学区の行は持たない。
- 町丁別の CSV は町丁の行（時点によっては市全体の行もある）で、「備考」の列が学区の名前。2 つの学区に分かれる町丁は行が 2 つある。
  その時点の 2 行は、町丁の名前の後に学区を付けて区別する（「衣川一丁目（堅田）」）。
- 町丁の世帯数は、空の時点と値がある時点がある。
- 値がすべて X の町丁は秘匿で、人数は学区と全市の値に含まれる。秘匿のある時点には、X の行が無いのに町丁の和が
  学区の値より小さい学区もある。

取り込む時点は、各年の 1 月 1 日に最も近い時点と最新の時点だけ（_select_points）。型変換は dbt 側で行う。
"""

import csv
import io
import json
import logging
import re
import time
import unicodedata
from datetime import UTC, date, datetime
from pathlib import Path
from urllib.request import Request, urlopen

logger = logging.getLogger(__name__)

USER_AGENT = "dataset-municipalities"
CATALOG = "https://data.bodik.jp/"
# 大津市のデータセットの名前は 252018_ で始まる
SEARCH_API = CATALOG + "api/3/action/package_search?fq=name:252018_*&rows=1000&sort=name+asc"
LICENSE_ID = "cc-by"
# BODIK は短い間隔の一括アクセスで IP を止めるので、間隔を空ける
REQUEST_INTERVAL = 5.0

CITY_CODE = "25201"
CITY_NAME = "大津市"

ROW_CITY = "市"
ROW_DISTRICT = "学区"
ROW_TOWN = "町丁"

# 秘匿のある時点で、町丁の和が学区・全市の値より小さくてよい上限。X の町丁 1 つにつき（X が無ければ 1 つ分）。
# 世帯数は原典の説明の「2 世帯以下」。人口は原典に上限が無いので、1 世帯 5 人と置く
_HIDDEN_HOUSEHOLDS = 2
_HIDDEN_PERSONS = 10
# CSV の全市の行の地域名
_CITY_LABEL = "市全体"

AGE_TOTAL = "総数"
_LOWS = range(0, 85, 5)
AGE_BANDS: list[tuple[str, int, int | None]] = [(f"{low}～{low + 4}歳", low, low + 4) for low in _LOWS] + [
    ("85歳以上", 85, None)
]
_AGE_COLUMNS = [
    f"{band}の{sex}性"
    for band in [f"{low}-{low + 4}歳" for low in _LOWS] + ["85歳以上"]
    for sex in ("男", "女")
]
# 値の列。先頭は世帯数・総人口・男性・女性で、その後ろに年齢階級ごとの男・女が続く
_VALUE_COLUMNS = ["世帯数", "総人口", "男性", "女性", *_AGE_COLUMNS]
_VALUE_KEYS = ("household_total", "population_total", "population_male", "population_female")

_SOURCE_FILENAME = "source.ndjson"
_OUTPUT_FILENAME = "town_population.ndjson"
_AGE_OUTPUT_FILENAME = "town_population_by_age.ndjson"


# ---- 取得 ----


_next_request = 0.0


def _get(url: str) -> bytes:
    """URL の中身。リクエストは REQUEST_INTERVAL 秒以上空ける。失敗は取り直さずに止まる。"""
    global _next_request
    time.sleep(max(0.0, _next_request - time.monotonic()))
    with urlopen(Request(url, headers={"User-Agent": USER_AGENT}), timeout=300) as resp:
        body = resp.read()
    _next_request = time.monotonic() + REQUEST_INTERVAL
    return body


def _title_date(title: str) -> tuple[str, date] | None:
    """データセットの題名 -> (区分, 時点)。対象でない題名は None。"""
    text = re.sub(r"\s+", "", unicodedata.normalize("NFKC", title))
    match = re.fullmatch(r"地域・年齢別人口(【町丁別】)?\((平成|令和)(元|\d+)年(\d+)月(\d+)日時点\)", text)
    if not match:
        return None
    year = {"平成": 1988, "令和": 2018}[match[2]] + (1 if match[3] == "元" else int(match[3]))
    return ROW_TOWN if match[1] else ROW_DISTRICT, date(year, int(match[4]), int(match[5]))


def listing(packages: list[dict]) -> tuple[dict[date, dict], dict[date, dict]]:
    """時点 -> ファイル。町丁別と学区別の 2 つを返す。"""
    files: dict[str, dict[date, dict]] = {ROW_TOWN: {}, ROW_DISTRICT: {}}
    for package in packages:
        key = _title_date(package["title"])
        if key is None:
            continue
        kind, as_of = key
        name = package["name"]
        if package["license_id"] != LICENSE_ID:
            raise RuntimeError(f"{name}: ライセンスが {package['license_id']} です（{LICENSE_ID} だけ取り込みます）")
        urls = [r["url"] for r in package["resources"] if r["format"].upper() == "CSV"]
        if len(urls) != 1:
            raise ValueError(f"{name}: CSV が 1 つではありません: {len(urls)}")
        if as_of in files[kind]:
            raise ValueError(f"{name}: {as_of} のデータセットが複数あります")
        files[kind][as_of] = {"url": urls[0], "page": CATALOG + "dataset/" + name}
    return files[ROW_TOWN], files[ROW_DISTRICT]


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


def _name(value: str) -> str:
    """全角の英数字を半角にそろえ、空白を除いた名前。"""
    return re.sub(r"\s+", "", unicodedata.normalize("NFKC", value))


def _integer(value: str, where: str) -> int | None:
    """人数のセル。空欄は None。"""
    text = value.strip().replace(",", "")
    if not text:
        return None
    if not text.isascii() or not text.isdigit():
        raise ValueError(f"{where}: 値が読めません: {value!r}")
    return int(text)


def read_rows(data: bytes, as_of: date, where: str) -> list[tuple[str, str, list[int | None] | None]]:
    """CSV の行を (地域名, 備考, 値) にする。値は _VALUE_COLUMNS の順で、秘匿（すべて X）の行は None。"""
    reader = csv.DictReader(io.StringIO(data.decode("utf-8-sig"), newline=""))
    missing = {"調査年月日", "地域名", *_VALUE_COLUMNS} - set(reader.fieldnames or [])
    if missing:
        raise ValueError(f"{where}: 列がありません: {sorted(missing)}")
    rows = []
    for row in reader:
        if not any(row.values()):
            continue
        name = _name(row["地域名"])
        spot = f"{where} {name}"
        if not name:
            raise ValueError(f"{where}: 地域名が空の行があります")
        # 学区別の CSV は、学区の行の調査年月日が空。先頭の行には必ずある
        if (row["調査年月日"] or not rows) and row["調査年月日"] != f"{as_of.year}/{as_of.month}/{as_of.day}":
            raise ValueError(f"{spot}: 調査年月日が時点 {as_of} と違います: {row['調査年月日']}")
        cells = [row[column].strip() for column in _VALUE_COLUMNS]
        values = None
        if not all(cell == "X" for cell in cells):
            values = [_integer(cell, spot) for cell in cells]
            if None in values[1:]:
                raise ValueError(f"{spot}: 人数が空です")
            _, total, male, female, *ages = values
            if male + female != total:
                raise ValueError(f"{spot}: 男女の和が人口と合いません")
            if sum(ages[0::2]) != male or sum(ages[1::2]) != female:
                raise ValueError(f"{spot}: 年齢の和が男女の人口と合いません")
        rows.append((name, _name(row.get("備考") or ""), values))
    return rows


# ---- 検査と行の組み立て ----


def _total(rows: list[list[int | None]]) -> list[int | None]:
    """列ごとの和。空の値がある列は None。"""
    return [None if None in column else sum(column) for column in zip(*rows)]


def _check_sum(parent: list[int], items: list[tuple], has_households: bool, suppressed: bool, where: str) -> None:
    """町丁の和が parent（学区か全市の値）と合うことを確かめる。

    秘匿の町丁がある時点（suppressed）は、和が parent 以下で、世帯数と人口の差が X の町丁の数（無ければ 1）から決まる
    上限まで。それ以外の時点は一致する。
    """
    shown = [values for _, values in items if values is not None]
    allowance = max(len(items) - len(shown), 1)
    # 値は世帯数、人口、男、女、年齢の順。町丁の世帯数が無い時点は、世帯数を比べない
    rest = [None if i == 0 and not has_households else v - sum(s[i] for s in shown) for i, v in enumerate(parent)]
    compared = [v for v in rest if v is not None]
    if (
        min(compared) < 0
        or (not suppressed and any(compared))
        or (has_households and rest[0] > _HIDDEN_HOUSEHOLDS * allowance)
        or rest[1] > _HIDDEN_PERSONS * allowance
    ):
        raise ValueError(f"{where}: 町丁の和が合いません")


def build_tree(town_rows: list[tuple], district_rows: list[tuple] | None, where: str) -> tuple:
    """(全市の値, [(学区, 値, [(町丁, 値)])])。町丁の和が学区の行と、学区の和が全市の行と合うことを確かめる。

    district_rows が None（学区別が公開されていない時点）のときは、全市の値を町丁別の市全体の行から取り、学区の値は None。
    """
    city_rows = [values for name, _, values in town_rows if name == _CITY_LABEL]
    towns: dict[str, list] = {}
    for name, district, values in town_rows:
        if name == _CITY_LABEL:
            continue
        if not district:
            raise ValueError(f"{where}: {name} の学区がありません")
        towns.setdefault(district, []).append((name, values))
    if district_rows is None:
        if len(city_rows) != 1 or city_rows[0] is None:
            raise ValueError(f"{where}: 学区別が無く、町丁別の全市の行もありません")
        city = city_rows[0]
        districts = [(district, None) for district in towns]
    else:
        if not district_rows or district_rows[0][0] != _CITY_LABEL:
            raise ValueError(f"{where}: 学区別の先頭が全市の行ではありません")
        city = district_rows[0][2]
        districts = [(name, values) for name, _, values in district_rows[1:]]
        names = [name for name, _ in districts]
        if city is None or len(set(names)) != len(names) or any(v is None for _, v in districts):
            raise ValueError(f"{where}: 全市か学区の行が想定と違います")
        if _total([values for _, values in districts]) != city:
            raise ValueError(f"{where}: 学区の和が全市の行と合いません")
        if set(names) != set(towns):
            raise ValueError(f"{where}: 町丁別と学区別の学区が違います: {sorted(set(names) ^ set(towns))}")
        # 町丁別の全市の行は、世帯数が空の時点がある
        if any(v is None or v[1:] != city[1:] or v[0] not in (None, city[0]) for v in city_rows):
            raise ValueError(f"{where}: 町丁別の全市の行が学区別と違います")
    # 町丁の世帯数は、時点の全部の行にあるか、全部の行が空
    households = {values[0] is not None for items in towns.values() for _, values in items if values is not None}
    if len(households) != 1:
        raise ValueError(f"{where}: 町丁の世帯数が一部の行だけ空です")
    has_households = households.pop()
    suppressed = any(values is None for items in towns.values() for _, values in items)
    for district, values in districts:
        items = towns[district]
        if len({name for name, _ in items}) != len(items):
            raise ValueError(f"{where}: {district} 学区の町丁が重複しています")
        if values is not None:
            _check_sum(values, items, has_households, suppressed, f"{where} {district}")
    _check_sum(city, [item for items in towns.values() for item in items], has_households, suppressed, where)
    return city, [(district, values, towns[district]) for district, values in districts]


def split_names(tree: list[tuple]) -> set[str]:
    """この時点で 2 つ以上の学区に行がある町丁の名前。時点ごとに調べるので、後の時点が増えても過去の行の名前は変わらない。"""
    districts: dict[str, set[str]] = {}
    for district, _, items in tree:
        for name, _ in items:
            districts.setdefault(name, set()).add(district)
    return {name for name, found in districts.items() if len(found) > 1}


def _text(value: int | None) -> str:
    return "" if value is None else str(value)


def point_rows(tree: tuple, as_of: date, town_url: str, city_url: str) -> tuple[list, list]:
    """1 つの時点の (人口の行, 年齢別の行)。全市、学区、その町丁の順。"""
    city, districts = tree
    split = split_names(districts)
    entries = [(ROW_CITY, "", city, city_url)]
    for district, values, items in districts:
        if values is not None:
            entries.append((ROW_DISTRICT, district, values, city_url))
        entries += [
            (ROW_TOWN, f"{name}（{district}）" if name in split else name, v, town_url) for name, v in items
        ]
    population, by_age = [], []
    for order, (row_type, name, values, url) in enumerate(entries, 1):
        values = values or [None] * len(_VALUE_COLUMNS)
        base = {
            "year": str(as_of.year),
            "as_of_date": as_of.isoformat(),
            "row_order": order,
            "city_code": CITY_CODE,
            "city_and_county": CITY_NAME,
            "row_type": row_type,
            "street_address": name,
        }
        population.append(base | dict(zip(_VALUE_KEYS, map(_text, values[:4]))) | {"source_url": url})
        ages = values[4:]
        groups = [(AGE_TOTAL, None, None, values[1], values[2], values[3])]
        for (group, low, high), male, female in zip(AGE_BANDS, ages[0::2], ages[1::2]):
            groups.append((group, low, high, None if male is None else male + female, male, female))
        for group, low, high, total, male, female in groups:
            by_age.append(
                base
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
    return population, by_age


def _write(path: Path, rows: list[dict]) -> None:
    path.write_text("".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows), encoding="utf-8")


def download_town_population(dest_dir: str) -> None:
    """各時点の CSV を取得し、標準キーに正規化した NDJSON を出力する。取り込んだ時点と取得元 URL は source.ndjson に記録する。"""
    dest = Path(dest_dir)
    dest.mkdir(parents=True, exist_ok=True)

    result = json.loads(_get(SEARCH_API))["result"]
    if result["count"] != len(result["results"]):
        raise RuntimeError(f"データセットの一覧を取り切れていません: {len(result['results'])} / {result['count']}")
    town_files, district_files = listing(result["results"])
    if not town_files:
        raise RuntimeError("町丁別のデータセットが見つかりません")
    points = _select_points(town_files)

    trees, entries = [], []
    for as_of in points:
        rows = {}
        for kind, item in (("town", town_files[as_of]), ("district", district_files.get(as_of))):
            if item is None:
                continue
            rows[kind] = read_rows(_get(item["url"]), as_of, f"{as_of} {kind}")
            entries.append(
                {
                    "kind": kind,
                    "as_of_date": as_of.isoformat(),
                    "page": item["page"],
                    "url": item["url"],
                    "fetched_at": datetime.now(UTC).isoformat(),
                    "status": "downloaded",
                    "row_count": len(rows[kind]),
                }
            )
        trees.append((as_of, build_tree(rows["town"], rows.get("district"), f"{as_of}")))

    population, by_age = [], []
    for as_of, tree in trees:
        town_url = town_files[as_of]["url"]
        city_url = district_files.get(as_of, town_files[as_of])["url"]
        rows_, ages = point_rows(tree, as_of, town_url, city_url)
        population += rows_
        by_age += ages
        logger.info(f"  {as_of}: population {len(rows_)} rows, age {len(ages)} rows")
    _write(dest / _OUTPUT_FILENAME, population)
    _write(dest / _AGE_OUTPUT_FILENAME, by_age)
    _write(dest / _SOURCE_FILENAME, entries)
    logger.info(f"  town_population: {len(population)} rows, by_age: {len(by_age)} rows / {len(points)} points")
