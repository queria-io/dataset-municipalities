"""北九州市「各月町・世帯・男女・年齢別」のダウンロード。

北九州市のオープンデータカタログ（BODIK。クリエイティブ・コモンズ 表示 = CC BY）から、住民基本台帳による町丁字別の世帯数・男女別人口・
年齢（5 歳階級）別人口を取り込む。

- 区ごとに 1 つのデータセット（門司区・小倉北区・小倉南区・若松区・八幡東区・八幡西区・戸畑区）があり、1989 年 9 月末から毎年 3 月末と 9 月末の
  Excel（1999 年までは 9 月末だけ）がある。1 つのファイルが 1 区の 1 時点で、シートは 1 つ。
- 1 行が 1 町丁字（丁目は別の行）。最初の行は区の合計（1989・1990 年の 9 月末には無い）。列は世帯数・人口（総数・男・女）・
  年齢 5 歳階級（5 歳未満〜85 歳以上）・年齢不詳。
- 個人情報保護のため、世帯数が少ない町丁字（2004 年 9 月末までは 2 以下、以降は 3 以下）と、それとの関連で選ばれた町丁字は、年齢階級の列が
  すべて X（原典の表記は x・X・…。空欄のことも。年齢不詳の列は数値のままのことがある）になる。X の人口は近隣に合算されず、
  区の合計の行には含まれる。値は NULL にする。
- 区の合計の行が無い時点は、同じ時点の「年齢・区・男女別人口」の総数・男・女で補う（世帯数は NULL）。

取り込む時点は、各年の 1 月 1 日に最も近い時点と最新の時点だけ（_select_points）。CI はキャッシュが無く毎回すべての時点を取得する。
型変換は dbt 側で行う。

データソース: 北九州市のオープンデータ（BODIK）
https://data.bodik.jp/organization/401005
"""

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

CATALOG = "https://data.bodik.jp/"
PACKAGE_API = CATALOG + "api/3/action/package_show?id=401005_"
PACKAGE_PAGE = CATALOG + "dataset/401005_"

# 取り込むのは商用利用と再配布が許諾された CC BY のデータセットだけ。BODIK の license_id がこれ以外なら止める
LICENSE_ID = "cc-by"

# BODIK は短い間隔の一括アクセスで IP が一時的に 403 になるため、リクエストの間隔を空け、拒否されたら待ってやり直す
REQUEST_INTERVAL = 1.2
RETRY_WAITS = (30, 90, 180)

# 区名 -> (全国地方公共団体コード（上 5 桁）, データセットの名前, シート名)
WARDS = {
    "門司区": ("40101", "machibetsujinkoumoji", ("門司",)),
    "若松区": ("40103", "machibetsujinkouwakamatsu", ("若松",)),
    "戸畑区": ("40105", "machibetsujinkoutobata", ("戸畑",)),
    "小倉北区": ("40106", "machibetsujinkoukokurakita", ("小北", "小倉北")),
    "小倉南区": ("40107", "machibetsujinkoukokuraminami", ("小南", "小倉南")),
    "八幡東区": ("40108", "machibetsujinkouyahatahigashi", ("八東", "八幡東")),
    "八幡西区": ("40109", "machibetsujinkouyahatanishi", ("八西", "八幡西")),
}
WARD_CODES = {ward: code for ward, (code, _, _) in WARDS.items()}

# 区の合計の行が無い時点に使う「年齢・区・男女別人口」
AGE_WARD_PACKAGE = "nenreibetsujinkou"

ROW_WARD, ROW_TOWN = "区", "町丁"

_ERA_START = {"令和": 2018, "平成": 1988}

_KEYS = [
    "year",
    "as_of_date",
    "row_order",
    "city_code",
    "city_and_county",
    "row_type",
    "street_address",
    "household_total",
    "population_total",
    "population_male",
    "population_female",
    "source_url",
]

_SOURCE_FILENAME = "source.ndjson"
_OUTPUT_FILENAME = "town_population.ndjson"
_AGE_OUTPUT_FILENAME = "town_population_by_age.ndjson"

# 見出し（3 行目の位置）。列は見出しの文字で決め、違えば止める
_HEADER = [
    "",
    "",
    "総数",
    "男",
    "女",
    "5歳未満",
    "5~9歳",
    "10~14",
    "15~19",
    "20~24",
    "25~29",
    "30~34",
    "35~39",
    "40~44",
    "45~49",
    "50~54",
    "55~59",
    "60~64",
    "65~69",
    "70~74",
    "75~79",
    "80~84",
    "85歳以上",
    "年齢不詳",
    "",
]
_COUNT_COLUMNS = {"household_total": 1, "population_total": 2, "population_male": 3, "population_female": 4}
_FIRST_AGE_COLUMN, _LAST_AGE_COLUMN = 5, 23
_MIRROR_COLUMN = 24

# 年齢の列 -> (age_group, age_from, age_to)
_AGE_GROUPS: list[tuple[str, int | None, int | None]] = (
    [("0～4歳", 0, 4)]
    + [(f"{low}～{low + 4}歳", low, low + 4) for low in range(5, 85, 5)]
    + [("85歳以上", 85, None), ("年齢不詳", None, None)]
)
TOTAL_GROUP = ("総数", None, None)

# 年齢の列の、X（秘匿）を表す文字（NFKC・空白除去のあと）。空欄も秘匿の行に混ざる
_SUPPRESSED = {"", "x", "...", "-"}

# 原典に紛れ込んだ名前の無い行。時点・区ごとに、行の位置と、空でないセル（列 -> 値）を限って読み飛ばす。
# 値が違う、またはこの表に無い名前の無い行があれば止まる（原典が直ったら気づけるように）
STRAY_ROWS = {
    ("小倉南区", date(1991, 9, 30)): {
        6: {9: 14265.0, 10: 11593.0, 13: 18941.0, 14: 14164.0, 15: 13770.0, 16: 12585.0, 17: 10303.0, 18: 7852.0, 21: 2306.0, 22: 1340.0}
    },
    ("八幡西区", date(1990, 9, 30)): {142: {23: 0.0}},
}


def _context() -> ssl.SSLContext | None:
    """certifi があればその CA で検証する（無ければ標準の設定）。"""
    try:
        import certifi
    except ImportError:
        return None
    return ssl.create_default_context(cafile=certifi.where())


_last_request = 0.0


def _get(url: str) -> bytes:
    """URL の中身を取得する。前のリクエストから REQUEST_INTERVAL 秒空け、403・429・5xx・接続の失敗は待ってやり直す。"""
    global _last_request
    waits = list(RETRY_WAITS)
    while True:
        delay = _last_request + REQUEST_INTERVAL - time.monotonic()
        if delay > 0:
            time.sleep(delay)
        try:
            with urlopen(Request(url, headers={"User-Agent": USER_AGENT}), timeout=300, context=_context()) as resp:
                return resp.read()
        except (HTTPError, URLError, TimeoutError) as e:
            retryable = not isinstance(e, HTTPError) or e.code in (403, 429) or e.code >= 500
            if not retryable or not waits:
                raise
            wait = waits.pop(0)
            logger.warning(f"  {url}: {e}。{wait} 秒待ってやり直します")
            time.sleep(wait)
        finally:
            _last_request = time.monotonic()


def _json(url: str) -> dict:
    return json.loads(_get(url).decode("utf-8"))


def _compact(value) -> str:
    """全角を半角にそろえ、空白（全角を含む）をすべて除く。"""
    return re.sub(r"\s+", "", unicodedata.normalize("NFKC", "" if value is None else str(value)))


# ---- データセットとファイルの URL ----


def _as_of(label: str) -> date | None:
    """リソースの名前から集計時点を返す。「2026(令和8)年9月30日現在…」「平成31年3月31日現在…」「令和元年…」。日付が無ければ None。"""
    match = re.search(r"(令和|平成)(元|\d+)\)?年(\d{1,2})月(\d{1,2})日", unicodedata.normalize("NFKC", label))
    if not match:
        return None
    era, number, month, day = match.groups()
    return date(_ERA_START[era] + (1 if number == "元" else int(number)), int(month), int(day))


def _check_file_name(url: str, as_of: date, where: str) -> None:
    """ファイル名の年月（2026_09_….xls・201609….xlsx）が集計時点と合うこと。"""
    name = url.rsplit("/", 1)[-1]
    match = re.match(r"(\d{4})_?(\d{2})", name)
    if not match or (int(match.group(1)), int(match.group(2))) != (as_of.year, as_of.month):
        raise RuntimeError(f"{where}: ファイル名の年月が集計時点 {as_of} と合いません: {name}")


def _resources(package: str, label: str) -> dict[date, list[str]]:
    """データセットの 集計時点 -> ファイルの URL（同じ時点が複数あれば複数）。CC BY でなければ止める。"""
    where = PACKAGE_API + package
    result = _json(where)
    if not result.get("success"):
        raise RuntimeError(f"{where}: 取得に失敗しました")
    data = result["result"]
    if data.get("license_id") != LICENSE_ID:
        raise RuntimeError(f"{where}: ライセンスが {LICENSE_ID} ではありません: {data.get('license_id')!r}")
    if data.get("state") != "active" or data.get("private"):
        raise RuntimeError(f"{where}: 公開されていません")
    if label not in _compact(data.get("title")):
        raise RuntimeError(f"{where}: データセットの名前に {label} がありません: {data.get('title')!r}")
    found: dict[date, list[str]] = {}
    for resource in data["resources"]:
        as_of = _as_of(resource["name"])
        if as_of is None:
            raise RuntimeError(f"{where}: リソースの名前から時点が読めません: {resource['name']!r}")
        if label not in _compact(resource["name"]):
            raise RuntimeError(f"{where}: リソースの名前に {label} がありません: {resource['name']!r}")
        if resource["format"].lower() not in ("xls", "xlsx"):
            raise RuntimeError(f"{where}: Excel ではないリソースがあります: {resource['name']!r}")
        _check_file_name(resource["url"], as_of, where)
        found.setdefault(as_of, []).append(resource["url"])
    return dict(sorted(found.items()))


def _select_points(points) -> list[date]:
    """各年の1月1日に最も近い時点（183日以内。同じ近さなら早いほう）と、最新の時点だけにする。
    推計では1月1日に最も近い時点しか使わず、全時点の取得は CI の時間とディスクを使いすぎるため。"""
    points = sorted(points)
    selected = set()
    for year in range(points[0].year, points[-1].year + 2):
        january = date(year, 1, 1)
        nearest = min(points, key=lambda as_of: (abs((as_of - january).days), as_of))
        if abs((nearest - january).days) <= 183:
            selected.add(nearest)
    selected.add(points[-1])
    return sorted(selected)


# ---- 値の読み取り ----


def _sheets(path: Path):
    """Excel の (シート名, 行のリスト) を順に返す（.xls は xlrd、.xlsx は openpyxl）。"""
    if path.suffix == ".xls":
        import xlrd

        book = xlrd.open_workbook(path)
        for sheet in book.sheets():
            yield sheet.name, [sheet.row_values(i) for i in range(sheet.nrows)]
    else:
        import openpyxl

        book = openpyxl.load_workbook(path, read_only=True, data_only=True)
        try:
            for sheet in book.worksheets:
                yield sheet.title, [list(row) for row in sheet.iter_rows(values_only=True)]
        finally:
            book.close()


def _count(value, where: str) -> str:
    """世帯数・人口のセルを整数の文字列にする。数値以外は止める（秘匿されるのは年齢の列だけ）。"""
    if isinstance(value, bool) or not isinstance(value, (int, float)) or value != int(value) or value < 0:
        raise ValueError(f"{where}: 世帯数・人口として読めないセルです: {value!r}")
    return str(int(value))


def _age_cell(value, where: str) -> str | None:
    """年齢の列のセル。数値は整数の文字列、秘匿（x・X・…・空欄）は None。それ以外は止める。"""
    if isinstance(value, bool):
        raise TypeError(f"{where}: 数値として読めないセルです: {value!r}")
    if isinstance(value, (int, float)):
        if value != int(value) or value < 0:
            raise ValueError(f"{where}: 人口として読めないセルです: {value!r}")
        return str(int(value))
    text = _compact(value).lower()
    if text in _SUPPRESSED:
        return None
    raise ValueError(f"{where}: 人口として読めないセルです: {value!r}")


def _town_name(value) -> str:
    """町丁字の名前。空白を除き、数字を半角にそろえる（NFKC）。「ヶ」と「ケ」などは原典のまま。制御文字や外字があれば止める。"""
    name = _compact(value)
    for ch in name:
        if unicodedata.category(ch) in ("Co", "Cn", "Cc", "Cf"):
            raise ValueError(f"町丁字の名前に読めない文字があります: {name!r} U+{ord(ch):04X}")
    return name


def _blank(row: list) -> bool:
    return all(_compact(cell) == "" for cell in row)


def _check_header(rows: list[list], where: str) -> int:
    """「総数」の見出しの行を探し、見出し全体が想定どおりか確かめて、その行の位置を返す。"""
    for index, row in enumerate(rows[:12]):
        if _compact(row[2] if len(row) > 2 else "") == "総数":
            header = [_compact(cell) for cell in row[: len(_HEADER)]]
            if header != _HEADER:
                raise ValueError(f"{where}: 見出しが想定と違います: {header}")
            return index
    raise ValueError(f"{where}: 見出しの行がありません")


def parse_sheet(path: Path, ward: str, as_of: date, where: str) -> dict:
    """区の 1 時点のファイルを {"ward": 区の合計の行 or None, "towns": [町丁字の行]} にする。
    行は {"name", "household_total", "population_total", "population_male", "population_female", "ages": [19 列。秘匿は None]}。"""
    sheets = list(_sheets(path))
    if len(sheets) != 1:
        raise ValueError(f"{where}: シートが 1 つではありません: {[name for name, _ in sheets]}")
    sheet_name, rows = sheets[0]
    if _compact(sheet_name) not in WARDS[ward][2]:
        raise ValueError(f"{where}: シート名が {ward} ではありません: {sheet_name!r}")
    header = _check_header(rows, where)
    title = re.sub(r"[<>《》]", "", _compact(rows[0][0])) if rows and rows[0] else ""
    if title and title != ward:
        raise ValueError(f"{where}: ファイルの区名が {ward} ではありません: {rows[0][0]!r}")

    ward_row, towns, seen = None, [], set()
    stray = STRAY_ROWS.get((ward, as_of), {})
    for index in range(header + 1, len(rows)):
        row = rows[index] + [""] * (len(_HEADER) - len(rows[index]))
        if _blank(row):
            continue
        name = _compact(row[0])
        if not name:
            cells = {j: cell for j, cell in enumerate(row) if _compact(cell) != ""}
            if stray.get(index) != cells:
                raise ValueError(f"{where}: 行 {index + 1} の先頭（町丁字名）が読めません: {cells}")
            continue
        if _compact(row[_MIRROR_COLUMN]) != name:
            raise ValueError(f"{where}: 行 {index + 1} の左右の町丁字名が違います: {row[0]!r} {row[_MIRROR_COLUMN]!r}")
        if "町丁字名" in name or "総数" in name or name.endswith("計"):
            raise ValueError(f"{where}: 行 {index + 1} は見出しか合計の行です: {name!r}")
        at = f"{where} 行 {index + 1} {name}"
        record = {key: _count(row[col], at) for key, col in _COUNT_COLUMNS.items()}
        ages = [_age_cell(row[col], at) for col in range(_FIRST_AGE_COLUMN, _LAST_AGE_COLUMN + 1)]
        if len({a is None for a in ages[:-1]}) != 1:
            raise ValueError(f"{at}: 秘匿された年齢階級と数値が混ざっています: {ages}")
        record["ages"] = ages
        if name == ward:
            if ward_row is not None or towns:
                raise ValueError(f"{where}: 区の合計の行が先頭にありません: 行 {index + 1}")
            record["name"] = ""
            ward_row = record
            continue
        record["name"] = _town_name(row[0])
        if (record["name"]) in seen:
            raise ValueError(f"{at}: 町丁字の名前が重複しています")
        seen.add(record["name"])
        towns.append(record)
    if not towns:
        raise ValueError(f"{where}: 町丁字の行がありません")
    if ward_row is not None and any(a is None for a in ward_row["ages"][:-1]):
        raise ValueError(f"{where}: 区の合計の年齢が秘匿されています")
    return {"ward": ward_row, "towns": towns}


def parse_age_ward(path: Path, where: str) -> dict[str, dict[str, str]]:
    """「年齢・区・男女別人口」から、区ごとの総数・男・女の人口を返す。"""
    sheets = list(_sheets(path))
    if len(sheets) != 1:
        raise ValueError(f"{where}: シートが 1 つではありません")
    rows = sheets[0][1]
    header = [_compact(cell) for cell in rows[0]]
    sexes = [_compact(cell) for cell in rows[2]]
    total = next((row for row in rows[:8] if _compact(row[0]) == "総数"), None)
    if total is None:
        raise ValueError(f"{where}: 総数の行がありません")
    result = {}
    for ward in WARDS:
        if header.count(ward) != 1:
            raise ValueError(f"{where}: 区の見出しが 1 つではありません: {ward}")
        col = header.index(ward)
        if sexes[col : col + 3] != ["総数", "男", "女"]:
            raise ValueError(f"{where}: {ward} の見出しが総数・男・女ではありません")
        values = [_count(total[col + i], where) for i in range(3)]
        result[ward] = dict(zip(("population_total", "population_male", "population_female"), values, strict=True))
    return result


# ---- 行の組み立て ----


def _population_records(as_of: date, blocks: dict[str, dict], urls: dict[str, str], fills: dict[str, dict], fill_url: str | None) -> list[dict]:
    """区の合計の行の次に、その区の町丁の行を並べて、標準キーの行を作る。"""
    records = []
    for ward, code in WARD_CODES.items():
        block = blocks[ward]
        lines = []
        if block["ward"] is not None:
            lines.append((ROW_WARD, block["ward"], urls[ward]))
        else:
            fill = fills[ward]
            lines.append((ROW_WARD, {"name": "", "household_total": "", **fill}, fill_url))
        lines += [(ROW_TOWN, town, urls[ward]) for town in block["towns"]]
        for row_type, row, url in lines:
            records.append(
                {
                    "year": str(as_of.year),
                    "as_of_date": as_of.isoformat(),
                    "row_order": len(records) + 1,
                    "city_code": code,
                    "city_and_county": ward,
                    "row_type": row_type,
                    "street_address": row["name"],
                    "household_total": row["household_total"],
                    "population_total": row["population_total"],
                    "population_male": row["population_male"],
                    "population_female": row["population_female"],
                    "source_url": url,
                }
            )
    return records


def _age_records(as_of: date, blocks: dict[str, dict], urls: dict[str, str]) -> list[dict]:
    """区の合計の行（ある時点だけ）と町丁の年齢別人口を、総数・5 歳階級・年齢不詳の行にして、標準キーで並べる。"""
    records = []
    row_order = 0
    for ward, code in WARD_CODES.items():
        block = blocks[ward]
        lines = [(ROW_WARD, block["ward"])] if block["ward"] is not None else []
        lines += [(ROW_TOWN, town) for town in block["towns"]]
        for row_type, row in lines:
            row_order += 1
            groups = [(TOTAL_GROUP, row["population_total"])] + list(zip(_AGE_GROUPS, row["ages"], strict=True))
            for (age_group, age_from, age_to), value in groups:
                records.append(
                    {
                        "year": str(as_of.year),
                        "as_of_date": as_of.isoformat(),
                        "row_order": row_order,
                        "city_code": code,
                        "city_and_county": ward,
                        "row_type": row_type,
                        "street_address": row["name"],
                        "age_group": age_group,
                        "age_from": "" if age_from is None else str(age_from),
                        "age_to": "" if age_to is None else str(age_to),
                        "population_total": "" if value is None else value,
                        "source_url": urls[ward],
                    }
                )
    return records


def parse_point(
    as_of: date,
    files: dict[str, tuple[str, Path]],
    age_ward_file: tuple[str, Path] | None = None,
) -> tuple[list[dict], list[dict]]:
    """1 時点の (町丁字別の世帯数と人口の行, 年齢別人口の行)。files は 区名 -> (URL, パス)。
    区の合計の行が無い区があるときは age_ward_file（年齢・区・男女別人口）の総数・男・女で補う。"""
    blocks = {ward: parse_sheet(files[ward][1], ward, as_of, files[ward][0]) for ward in WARDS}
    urls = {ward: files[ward][0] for ward in WARDS}
    fills, fill_url = {}, None
    if any(block["ward"] is None for block in blocks.values()):
        if age_ward_file is None:
            raise ValueError(f"{as_of}: 区の合計の行が無く、補う年齢・区・男女別人口もありません")
        fill_url, fill_path = age_ward_file
        fills = parse_age_ward(fill_path, fill_url)
        for ward, block in blocks.items():
            if block["ward"] is None:
                total = sum(int(t["population_total"]) for t in block["towns"])
                if total != int(fills[ward]["population_total"]):
                    raise ValueError(f"{as_of} {ward}: 町丁字の人口の和 {total} が年齢・区・男女別人口の総数と違います")
    return _population_records(as_of, blocks, urls, fills, fill_url), _age_records(as_of, blocks, urls)


# ---- 取得 ----


def _write(path: Path, rows: list[dict]) -> None:
    with path.open("w", encoding="utf-8") as f:
        for row in rows:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")


def _fetch_file(url: str, path: Path) -> None:
    temporary = path.with_suffix(path.suffix + ".part")
    temporary.write_bytes(_get(url))
    temporary.replace(path)


def _download(urls: list[str], path: Path) -> str:
    """ファイルを取得する。同じ時点のリソースが複数あるときは、すべて取得して中身が同じことを確かめる（違えば止める）。"""
    _fetch_file(urls[0], path)
    for other in urls[1:]:
        copy = path.with_suffix(path.suffix + ".copy")
        _fetch_file(other, copy)
        same = copy.read_bytes() == path.read_bytes()
        copy.unlink()
        if not same:
            raise RuntimeError(f"{path.name}: 同じ時点のリソースの中身が違います: {urls}")
    return urls[0]


def download_town_population(dest_dir: str) -> None:
    """各時点のファイルを取得し、標準キーに正規化した NDJSON を出力する。

    取り込んだ時点と取得元 URL は source.ndjson に記録する。
    """
    dest = Path(dest_dir)
    files_dir = dest / "files"
    files_dir.mkdir(parents=True, exist_ok=True)

    resources = {ward: _resources(package, ward) for ward, (_, package, _) in WARDS.items()}
    first = next(iter(resources.values()))
    points = _select_points(first)
    for ward, found in resources.items():
        if set(points) - set(found):
            raise RuntimeError(f"{ward}: 取り込む時点のファイルがありません: {sorted(set(points) - set(found))}")
    age_ward = None
    fetched_at = datetime.now(UTC).isoformat()
    logger.info(f"  points: {len(points)} ({points[0]} - {points[-1]})")

    rows, age_rows, entries = [], [], []
    for as_of in points:
        files, statuses = {}, []
        for ward, (_, package, _) in WARDS.items():
            path = files_dir / f"{package}_{as_of.isoformat()}{Path(resources[ward][as_of][0]).suffix}"
            url = _download(resources[ward][as_of], path)
            files[ward] = (url, path)
            statuses.append((PACKAGE_PAGE + package, url))
        fill = None
        if any(parse_sheet(path, ward, as_of, url)["ward"] is None for ward, (url, path) in files.items()):
            if age_ward is None:
                age_ward = _resources(AGE_WARD_PACKAGE, "年齢・区・男女別")
            if as_of not in age_ward:
                raise RuntimeError(f"{AGE_WARD_PACKAGE}: {as_of} のファイルがありません")
            path = files_dir / f"{AGE_WARD_PACKAGE}_{as_of.isoformat()}{Path(age_ward[as_of][0]).suffix}"
            fill = (_download(age_ward[as_of], path), path)
            statuses.append((PACKAGE_PAGE + AGE_WARD_PACKAGE, fill[0]))
        population, age = parse_point(as_of, files, fill)
        rows.extend(population)
        age_rows.extend(age)
        for page, url in statuses:
            entries.append(
                {
                    "as_of_date": as_of.isoformat(),
                    "page": page,
                    "url": url,
                    "fetched_at": fetched_at,
                    "status": "downloaded",
                    "row_count": len(population),
                }
            )
        logger.info(f"  {as_of}: {len(population)} rows / {len(age)} age rows")

    _write(dest / _OUTPUT_FILENAME, rows)
    _write(dest / _AGE_OUTPUT_FILENAME, age_rows)
    _write(dest / _SOURCE_FILENAME, entries)
    logger.info(f"  town_population: {len(rows)} rows / {len(points)} points")
    logger.info(f"  town_population_by_age: {len(age_rows)} rows / {len(points)} points")
