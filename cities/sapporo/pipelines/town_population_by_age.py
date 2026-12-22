"""札幌市「町名、条丁目別年齢（5歳階級）別人口（住民基本台帳人口）」のダウンロード。

DATA-SMART CITY SAPPORO（CKAN）の juuki_9 のリソースを API から毎回取り、公開されているすべての時点の CSV を
取り込む。CSV は 1998 年から毎年 10 月 1 日現在で、先頭の「全市」の行のあとに、区の行とその区の町丁目の行が並ぶ。
区の列はなく、区の行より後の行がその区に属する。男女別の人口は原典にない。
ここでは行の階層を標準キーにし、年齢階級を列のまま（横持ち）で ndjson にする。縦持ちへの変換と型変換は dbt 側で行う。

年齢の列は 5 歳階級（0～4 歳から 95～99 歳、100 歳以上）のほか、年少人口（0～14 歳）・生産年齢人口（15～64 歳）・
老年人口（65 歳以上）がある。3 区分は 5 歳階級の和なので取り込まない。

データソース: 札幌市 DATA-SMART CITY SAPPORO（CC BY 4.0）
https://ckan.pf-sapporo.jp/dataset/juuki_9
"""

import csv
import io
import json
import logging
import re
from datetime import UTC, date, datetime
from pathlib import Path

from pipelines.town_population import (
    CITY_CODE,
    CITY_NAME,
    LEVEL_CITY,
    LEVEL_WARD,
    REFRESH_YEARS,
    WARD_CODES,
    _compact,
    _fetch_csv,
    _get,
    _resources_by_date,
    _town_levels,
)

logger = logging.getLogger("pipelines")

API_URL = "https://ckan.pf-sapporo.jp/api/3/action/package_show?id=juuki_9"

# 5 歳階級の列。キーは ndjson と dbt の raw、見出しは原典の「0～4歳」「5～ 9」「100歳  以上」を整えたもの
AGE_COLUMNS = {
    "age_0_4": "0~4歳",
    "age_5_9": "5~9歳",
    "age_10_14": "10~14歳",
    "age_15_19": "15~19歳",
    "age_20_24": "20~24歳",
    "age_25_29": "25~29歳",
    "age_30_34": "30~34歳",
    "age_35_39": "35~39歳",
    "age_40_44": "40~44歳",
    "age_45_49": "45~49歳",
    "age_50_54": "50~54歳",
    "age_55_59": "55~59歳",
    "age_60_64": "60~64歳",
    "age_65_69": "65~69歳",
    "age_70_74": "70~74歳",
    "age_75_79": "75~79歳",
    "age_80_84": "80~84歳",
    "age_85_89": "85~89歳",
    "age_90_94": "90~94歳",
    "age_95_99": "95~99歳",
    "age_100_plus": "100歳以上",
}

_SOURCE_FILENAME = "source.ndjson"
_OUTPUT_FILENAME = "town_population_by_age.ndjson"


def _header(cell: str) -> str:
    """見出しの文字をそろえる。波ダッシュの字体（～・〜）と歳の有無、空白の入れ方が年で違う（「5～ 9」「0〜4歳」）。"""
    text = _compact(cell).replace("〜", "~").replace("～", "~")
    return text if text.endswith("以上") or not re.fullmatch(r"\d+~\d+", text) else text + "歳"


def _cell(value) -> str:
    """人口のセルを文字列にする。「-」「－」は該当者なし（0）、「x」は原典の秘匿（空文字、dbt 側で NULL）。"""
    text = _compact(value).replace(",", "")
    if text in ("-", "－"):
        return "0"
    if text == "x":
        return ""
    if not re.fullmatch(r"\d+", text):
        raise ValueError(f"数値として読めないセルです: {value!r}")
    return text


def _parse(text: str, as_of: date, url: str) -> list[dict]:
    """1時点の CSV を標準キーの行に変換する。行の順番は原典のまま。10 区がそろわなければエラーにする。"""
    rows = list(csv.reader(io.StringIO(text)))
    headers = [_header(cell) for cell in rows[0]]
    if headers[:2] != ["地域", "人口"]:
        raise ValueError(f"{as_of}: 見出しが想定と違います: {headers[:3]}")
    columns = {}
    for key, label in AGE_COLUMNS.items():
        if headers.count(label) != 1:
            raise ValueError(f"{as_of}: 見出し {label!r} が {headers.count(label)} 列あります")
        columns[key] = headers.index(label)
    width = max(columns.values()) + 1

    entries: list[dict] = []
    ward = None
    for row in rows[1:]:
        if not any(cell.strip() for cell in row):
            continue
        row = list(row) + [""] * (width - len(row))
        name = _compact(row[0])
        if name == "全市":
            entries.append({"ward": None, "name": name, "row": row, "level": LEVEL_CITY})
        elif name in WARD_CODES:
            ward = name
            entries.append({"ward": ward, "name": name, "row": row, "level": LEVEL_WARD})
        elif ward is None:
            raise ValueError(f"{as_of}: 区の行より前に {name!r} の行があります")
        else:
            entries.append({"ward": ward, "name": name, "row": row})

    wards = [e["name"] for e in entries if e.get("level") == LEVEL_WARD]
    if entries[0]["name"] != "全市" or sorted(wards) != sorted(WARD_CODES):
        raise ValueError(f"{as_of}: 全市の行と 10 区がそろいません: {wards}")

    for ward_name in WARD_CODES:
        towns = [e for e in entries if e["ward"] == ward_name and "level" not in e]
        for entry, level in zip(towns, _town_levels([e["name"] for e in towns]), strict=True):
            entry["level"] = level

    records = []
    for order, entry in enumerate(entries, start=1):
        level = entry["level"]
        if level == LEVEL_CITY:
            code, city_name, street = CITY_CODE, CITY_NAME, ""
        elif level == LEVEL_WARD:
            code, city_name, street = WARD_CODES[entry["ward"]], entry["ward"], ""
        else:
            code, city_name, street = WARD_CODES[entry["ward"]], entry["ward"], entry["name"]
        record = {
            "as_of_date": as_of.isoformat(),
            "row_order": order,
            "city_code": code,
            "city_and_county": city_name,
            "area_level": str(level),
            "street_address": street,
            "population_total": _cell(entry["row"][1]),
        }
        record |= {key: _cell(entry["row"][index]) for key, index in columns.items()}
        record["source_url"] = url
        records.append(record)
    return records


def download_town_population_by_age(dest_dir: str) -> None:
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

    logger.info(f"  town_population_by_age: {len(records)} rows / {len(entries)} dates")
