"""札幌市「町名・条丁目別世帯数及び男女別人口（住民基本台帳人口）」のダウンロード。

DATA-SMART CITY SAPPORO（CKAN）の juuki_8 のリソースを API から毎回取り、公開されているすべての時点の CSV を
取り込む。CSV は 1998 年 10 月から 2003 年までは 4 月と 10 月、2003 年 7 月からは 1・4・7・10 月の各 1 日現在で、
市の合計・区の合計・（北区と南区は出張所の小計）・町丁目の行が並ぶ。ここでは行の階層を標準キーにして ndjson にする。
型変換は dbt 側で行う。

公開済みの時点にも訂正が入りうるため、直近 REFRESH_YEARS 年分は毎回取得し直し、
それより古い時点は取得済みのファイルを使う。

データソース: 札幌市 DATA-SMART CITY SAPPORO（CC BY 4.0）
https://ckan.pf-sapporo.jp/dataset/juuki_8
"""

import csv
import io
import json
import logging
import re
import time
import unicodedata
from collections import defaultdict
from datetime import UTC, date, datetime
from pathlib import Path
from urllib.request import Request, urlopen

logger = logging.getLogger("pipelines")

USER_AGENT = "dataset-municipalities"

API_URL = "https://ckan.pf-sapporo.jp/api/3/action/package_show?id=juuki_8"

# 毎回取得し直す直近の年数
REFRESH_YEARS = 2

# 同一ホストへの連続リクエストの間隔（秒）
REQUEST_INTERVAL = 0.3

CITY_CODE = "01100"
CITY_NAME = "札幌市"

# 区名 -> 全国地方公共団体コード（上5桁）
WARD_CODES = {
    "中央区": "01101",
    "北区": "01102",
    "東区": "01103",
    "白石区": "01104",
    "豊平区": "01105",
    "南区": "01106",
    "西区": "01107",
    "厚別区": "01108",
    "手稲区": "01109",
    "清田区": "01110",
}

# 行の階層。市の合計・区の合計・区の小計（北区と南区の出張所別）・町の小計（条丁目の和）・町丁目
LEVEL_CITY, LEVEL_WARD, LEVEL_WARD_SUB, LEVEL_TOWN_SUB, LEVEL_TOWN = 0, 1, 2, 3, 4

_SOURCE_FILENAME = "source.ndjson"
_OUTPUT_FILENAME = "town_population.ndjson"

# リソース名の「令和8年（2026年）10月1日現在」
_DATE_RE = re.compile(r"（(\d{4})年）\s*(\d{1,2})月\s*(\d{1,2})日現在")


def _get(url: str) -> bytes:
    time.sleep(REQUEST_INTERVAL)
    with urlopen(Request(url, headers={"User-Agent": USER_AGENT}), timeout=120) as resp:
        return resp.read()


def _compact(value) -> str:
    """全角を半角にそろえ、空白をすべて除く（「北　区」「全 市 ＴＯＴＡＬ」「大通東２丁目」を比べられる形にする）。"""
    return re.sub(r"\s+", "", unicodedata.normalize("NFKC", "" if value is None else str(value)))


def _decode(data: bytes) -> str:
    """CSV の文字コードは UTF-8（BOM つき）のほか、年によって CP932 がある。"""
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError:
        return data.decode("cp932")


def _rows(text: str) -> list[list[str]]:
    """CSV の行。区切りはカンマのほか、年によってタブがある。"""
    delimiter = "\t" if "\t" in text.splitlines()[0] or "\t" in text.splitlines()[1] else ","
    return [row for row in csv.reader(io.StringIO(text), delimiter=delimiter)]


def _number(value) -> str:
    """数値のセルを文字列にする。空欄は空文字（dbt 側で NULL）。"""
    text = _compact(value).replace(",", "")
    if text == "":
        return ""
    if not re.fullmatch(r"-?\d+", text):
        raise ValueError(f"数値として読めないセルです: {value!r}")
    return text


def _family(name: str) -> str:
    """町丁目の名前から条と丁目の数字を除いた形（「南1条東2丁目」→「南東」）。町の小計の行の名前と一致する。"""
    return re.sub(r"\d+(条|丁目)", "", name)


def _town_levels(names: list[str]) -> list[int]:
    """1つの区の町丁目側の行の名前から、町の小計（LEVEL_TOWN_SUB）と町丁目（LEVEL_TOWN）を決める。

    条丁目の行（名前に「N丁目」がある行）の和が、同じ名前から数字を除いた名前の行（「大通東」「南東」）に
    なる。年によって行の順番が違い（2004 年 1 月は小計の行が条丁目の行の途中にある）、
    直前の行の和では決められないので、名前で決める。
    """
    families = {_family(name) for name in names if re.search(r"\d+丁目", name)}
    return [
        LEVEL_TOWN_SUB
        if not re.search(r"\d+丁目", name) and re.sub(r"\((条丁目|丁目)\)$", "", name) in families
        else LEVEL_TOWN
        for name in names
    ]


def _record(as_of: date, order, city_code, city_name, level, name, values, url) -> dict:
    return {
        "as_of_date": as_of.isoformat(),
        "row_order": order,
        "city_code": city_code,
        "city_and_county": city_name,
        "area_level": str(level),
        "street_address": name,
        "household_total": _number(values[0]),
        "population_total": _number(values[1]),
        "population_male": _number(values[2]),
        "population_female": _number(values[3]),
        "source_url": url,
    }


def _layout(rows: list[list[str]]) -> tuple[int, int, int, int, int]:
    """見出しの行から (データの先頭行, 名前・世帯数・総数・男・女の列) を決める。

    2020 年 7 月からは見出しの上に「令和2年7月1日現在」の行があり、1998 年 10 月から 2006 年ごろまでは
    人口の列の見出しが「人口」、そのあとは「総数」。列の順は同じだが、見出しの文字で探す。
    """
    for index, row in enumerate(rows[:10]):
        cells = [_compact(cell) for cell in row]
        if cells and cells[0] in ("区名", "区別"):
            try:
                name = cells.index("町条丁目")
                household = cells.index("世帯数")
                total = cells.index("総数") if "総数" in cells else cells.index("人口")
                male, female = cells.index("男"), cells.index("女")
            except ValueError as e:
                raise ValueError(f"見出しに必要な列がありません: {cells}") from e
            return index + 1, name, household, total, male, female
    raise ValueError("見出しの行（区名・町条丁目・世帯数・人口・男・女）が見つかりません")


def _parse(text: str, as_of: date, url: str) -> list[dict]:
    """1時点の CSV を標準キーの行に変換する。行の順番は原典のまま。10 区がそろわなければエラーにする。"""
    rows = _rows(text)
    first, name_col, household, total, male, female = _layout(rows)
    width = max(name_col, household, total, male, female) + 1

    # 原典の行の並び。区は連続していて、市の合計（全区）が最後にある
    entries: list[dict] = []
    for row in rows[first:]:
        row = list(row) + [""] * (width - len(row))
        ward, name = _compact(row[0]), _compact(row[name_col])
        values = [row[household], row[total], row[male], row[female]]
        if not ward and not name:
            continue
        if ward != "全区" and ward not in WARD_CODES:
            raise ValueError(f"{as_of}: 区として読めません: {row!r}")
        if not any(_compact(v) for v in values):
            # 値のない行は、直前の小計の行の注記（「(篠路出張所を除く北区計)」）か空行
            if name and entries and entries[-1]["name"] == "小計" and entries[-1]["label"] is None:
                entries[-1]["label"] = name.strip("()")
            elif name:
                raise ValueError(f"{as_of}: 値のない行が小計の直後にありません: {row!r}")
            continue
        entries.append({"ward": ward, "name": name, "values": values, "label": None})

    wards = list(dict.fromkeys(e["ward"] for e in entries))
    if sorted(wards[:-1]) != sorted(WARD_CODES) or wards[-1:] != ["全区"]:
        raise ValueError(f"{as_of}: 10 区と最後の市の合計（全区）がそろいません: {wards}")
    if [e["ward"] for e in entries].count("全区") != 1 or entries[-1]["name"] != "全市TOTAL":
        raise ValueError(f"{as_of}: 市の合計の行が最後の1行ではありません")
    for ward in WARD_CODES:
        members = [e for e in entries if e["ward"] == ward]
        start = entries.index(members[0])
        if entries[start : start + len(members)] != members:
            raise ValueError(f"{as_of}: {ward} の行が連続していません")
        if [e["name"] for e in members].count("合計") != 1 or members[-1]["name"] != "合計":
            raise ValueError(f"{as_of}: {ward} の合計の行が最後の1行ではありません")

    # 区ごとに、町の小計と町丁目を名前で決める
    for ward in WARD_CODES:
        body = [e for e in entries if e["ward"] == ward and e["name"] not in ("合計", "小計")]
        for entry, level in zip(body, _town_levels([e["name"] for e in body]), strict=True):
            entry["level"] = level

    records = []
    for order, entry in enumerate(entries, start=1):
        ward, name = entry["ward"], entry["name"]
        if ward == "全区":
            level, street, code, city_name = LEVEL_CITY, "", CITY_CODE, CITY_NAME
        else:
            code, city_name = WARD_CODES[ward], ward
            if name == "合計":
                level, street = LEVEL_WARD, ""
            elif name == "小計":
                level, street = LEVEL_WARD_SUB, entry["label"] or ""
            else:
                level, street = entry["level"], name
        records.append(_record(as_of, order, code, city_name, level, street, entry["values"], url))
    return records


def _resource_date(resource: dict) -> date:
    """リソース名の「（2026年）10月1日現在」を日付にし、ファイル名（jou202610.csv）と照らす。"""
    match = _DATE_RE.search(resource["name"])
    if not match:
        raise ValueError(f"リソース名に時点がありません: {resource['name']!r}")
    year, month, day = (int(g) for g in match.groups())
    filename = resource["url"].rsplit("/", 1)[-1]
    if day != 1 or not re.fullmatch(rf"[a-z]+{year}{month:02d}\.csv", filename):
        raise ValueError(f"リソース名の時点とファイル名が合いません: {resource['name']!r} {filename!r}")
    return date(year, month, day)


def _resources_by_date(resources: list[dict]) -> dict[date, list[dict]]:
    by_date: dict[date, list[dict]] = defaultdict(list)
    for resource in resources:
        by_date[_resource_date(resource)].append(resource)
    return dict(sorted(by_date.items()))


def _fetch_csv(cache: Path, as_of: date, resources: list[dict], refresh: bool) -> tuple[str, str, str]:
    """1時点の CSV の (中身, 出典 URL, 状態) を返す。同じ時点のリソースが複数あるときは全部取得して中身を照らす。"""
    path = cache / f"{as_of:%Y%m}.csv"
    url = resources[0]["url"]
    if path.exists() and not refresh and len(resources) == 1:
        return _decode(path.read_bytes()), url, "cached"
    contents = {_get(r["url"]) for r in resources}
    if len(contents) != 1:
        raise ValueError(f"{as_of}: 同じ時点のリソースの中身が違います: {[r['url'] for r in resources]}")
    data = contents.pop()
    tmp = path.with_suffix(".tmp")
    tmp.write_bytes(data)
    tmp.replace(path)
    return _decode(data), url, "downloaded"


def download_town_population(dest_dir: str) -> None:
    """公開されているすべての時点の CSV を取得し、標準キーに正規化した NDJSON を出力する。

    取り込んだ時点と取得元 URL は source.ndjson に記録する。
    """
    dest = Path(dest_dir)
    cache = dest / "csv"
    cache.mkdir(parents=True, exist_ok=True)

    resources = json.loads(_get(API_URL).decode("utf-8"))["result"]["resources"]
    by_date = _resources_by_date(resources)
    if not by_date:
        raise RuntimeError(f"リソースが見つかりません: {API_URL}")
    refresh_from = date(max(by_date).year - (REFRESH_YEARS - 1), 1, 1)
    logger.info(f"  as_of_date: {min(by_date)} - {max(by_date)} ({len(by_date)} dates)")

    fetched_at = datetime.now(UTC).isoformat()
    entries = []
    records = []
    for as_of, group in by_date.items():
        text, url, status = _fetch_csv(cache, as_of, group, as_of >= refresh_from)
        parsed = _parse(text, as_of, url)
        records.extend(parsed)
        entries.append(
            {
                "as_of_date": as_of.isoformat(),
                "url": url,
                "fetched_at": fetched_at,
                "status": status,
                "row_count": len(parsed),
            }
        )
        logger.info(f"  {as_of}: {len(parsed)} rows ({status})")

    with (dest / _OUTPUT_FILENAME).open("w", encoding="utf-8") as f:
        for record in records:
            f.write(json.dumps(record, ensure_ascii=False) + "\n")

    with (dest / _SOURCE_FILENAME).open("w", encoding="utf-8") as f:
        for entry in entries:
            f.write(json.dumps(entry, ensure_ascii=False) + "\n")

    logger.info(f"  town_population: {len(records)} rows / {len(entries)} dates")
