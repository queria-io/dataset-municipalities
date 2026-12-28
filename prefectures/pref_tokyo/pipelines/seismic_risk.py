"""東京都「地震に関する地域危険度測定調査」の町丁目ごとの地域危険度を取得する。

東京都都市整備局が 5 年ごとに公表する調査で、町丁目ごとに建物倒壊危険度・火災危険度・
総合危険度の危険量・順位・ランクと、災害時活動困難度、地盤分類がある。
カタログ（CKAN）のパッケージから最新の回の CSV と SHP（町丁目の境界）を解決し、
CSV を NDJSON に、SHP を拡張子だけの名前（shapefile.*）で保存する。

CSV と SHP は同じ順に同じ町丁目が並ぶ。順番が食い違ったときに黙って別の町丁目の境界を
付けないよう、SHP の属性表（DBF）の区市町名・町丁目名を CSV と行ごとに照合し、
合わなければ止める。
"""

import csv
import io
import json
import logging
import re
import struct
import zipfile
from datetime import UTC, datetime
from pathlib import Path

from pipelines.labour_earnings import USER_AGENT
from shared.fetch import fetch, replacing

logger = logging.getLogger("pipelines")

PACKAGE_URL = (
    "https://catalog.data.metro.tokyo.lg.jp/api/3/action/package_show"
    "?id=t000008d0000000012"
)

_ROUND_RE = re.compile(r"（第(\d+)回）")

# CSV の列名 → 保存する列名
_COLUMNS = {
    "区市町名": "city_name",
    "町丁目名": "town_name",
    "地盤分類": "ground_class",
    "建物倒壊危険度危険量（棟/ha）": "building_collapse_risk",
    "建物倒壊危険度順位": "building_collapse_rank_order",
    "建物倒壊危険度ランク": "building_collapse_rank",
    "火災危険度危険量（棟/ha）": "fire_risk",
    "火災危険度順位": "fire_rank_order",
    "火災危険度ランク": "fire_rank",
    "災害時活動困難度困難係数": "difficulty_coefficient",
    "総合危険度危険量（棟/ha）": "total_risk",
    "総合危険度順位": "total_rank_order",
    "総合危険度ランク": "total_rank",
}

_SOURCE_FILENAME = "source.ndjson"
_OUTPUT_FILENAME = "seismic_risk.ndjson"
_SHAPE_STEM = "shapefile"


def _latest_resources(package: dict) -> tuple[int, str, str]:
    """最新の回（回の数字が最大）の CSV と SHP の URL を返す。"""
    by_round: dict[int, dict[str, str]] = {}
    for r in package["result"]["resources"]:
        m = _ROUND_RE.search(r.get("name") or "")
        fmt = (r.get("format") or "").upper()
        if m and fmt in ("CSV", "SHP"):
            by_round.setdefault(int(m.group(1)), {})[fmt] = r["url"]
    complete = {n: u for n, u in by_round.items() if {"CSV", "SHP"} <= u.keys()}
    if not complete:
        raise RuntimeError("地域危険度の CSV と SHP がそろった回が見つかりません")
    latest = max(complete)
    return latest, complete[latest]["CSV"], complete[latest]["SHP"]


def _parse_csv(raw: bytes) -> list[dict]:
    """CSV（Shift_JIS）を、列名を付け替えた行にする。値は文字列のまま持つ。"""
    reader = csv.DictReader(io.StringIO(raw.decode("cp932")))
    missing = set(_COLUMNS) - set(reader.fieldnames or [])
    if missing:
        raise RuntimeError(f"地域危険度の CSV に列がありません: {sorted(missing)}")
    return [
        {new: row[old].strip() for old, new in _COLUMNS.items()} | {"shape_id": str(i)}
        for i, row in enumerate(reader, start=1)
    ]


def _dbf_names(dbf: bytes, encoding: str = "cp932") -> list[tuple[str, str]]:
    """DBF の 3・4 番目の文字列の列（区市町名・町丁目名）を行ごとに返す。

    先頭の列は ID（数値）で、その次から文字列が並ぶ。
    """
    n_records, header_len, record_len = struct.unpack("<IHH", dbf[4:12])
    fields, pos = [], 32
    while dbf[pos] != 0x0D:
        name = dbf[pos : pos + 11].split(b"\0")[0]
        fields.append((name, dbf[pos + 11 : pos + 12], dbf[pos + 16]))
        pos += 32
    # DBF の列の並び: 先頭は削除フラグ 1 バイト。文字列（C）の列だけを取り出す
    offsets, offset = [], 1
    for _, kind, length in fields:
        offsets.append((kind, offset, length))
        offset += length
    text_cols = [(o, length) for kind, o, length in offsets if kind == b"C"][:2]
    if len(text_cols) < 2:
        raise RuntimeError("SHP の属性表に文字列の列が 2 つありません")
    rows = []
    for i in range(n_records):
        rec = dbf[header_len + i * record_len : header_len + (i + 1) * record_len]
        rows.append(
            tuple(rec[o : o + length].decode(encoding).strip() for o, length in text_cols)
        )
    return rows


def _check_shape_order(zf: zipfile.ZipFile, records: list[dict]) -> None:
    """SHP の行の並びが CSV と同じであることを確かめる。"""
    names = {
        info.filename.encode("cp437").decode("cp932", "ignore")
        if not info.flag_bits & 0x800
        else info.filename: info
        for info in zf.infolist()
    }
    dbf_info = next(i for n, i in names.items() if n.lower().endswith(".dbf"))
    shape = _dbf_names(zf.read(dbf_info))
    expected = [(r["city_name"], r["town_name"]) for r in records]
    if shape != expected:
        diff = next((i for i, (a, b) in enumerate(zip(shape, expected)) if a != b), None)
        raise RuntimeError(f"SHP の並びが CSV と違います（行 {diff}、SHP {len(shape)} 行・CSV {len(expected)} 行）")


def _save_shapefile(zf: zipfile.ZipFile, dest: Path) -> None:
    """SHP 一式を shapefile.<拡張子> の名前で保存する（元の名前は日本語）。"""
    for info in zf.infolist():
        ext = info.filename.rsplit(".", 1)[-1].lower()
        if ext not in ("shp", "shx", "dbf", "prj"):
            continue
        with replacing(dest / f"{_SHAPE_STEM}.{ext}") as partial:
            partial.write_bytes(zf.read(info))


def download_seismic_risk(dest_dir: str) -> None:
    """最新の回の地域危険度を取得し、町丁目ごとの行を NDJSON に、境界を SHP に保存する。"""
    dest = Path(dest_dir)
    dest.mkdir(parents=True, exist_ok=True)

    package = json.loads(fetch(PACKAGE_URL, user_agent=USER_AGENT))
    survey_round, csv_url, shp_url = _latest_resources(package)

    records = _parse_csv(fetch(csv_url, user_agent=USER_AGENT))
    zf = zipfile.ZipFile(io.BytesIO(fetch(shp_url, user_agent=USER_AGENT)))
    _check_shape_order(zf, records)
    _save_shapefile(zf, dest)

    for r in records:
        r["survey_round"] = str(survey_round)
    fetched_at = datetime.now(UTC).isoformat()
    sources = [
        {"kind": "csv", "url": csv_url, "fetched_at": fetched_at, "row_count": str(len(records))},
        {"kind": "shp", "url": shp_url, "fetched_at": fetched_at, "row_count": str(len(records))},
    ]
    with replacing(dest / _OUTPUT_FILENAME) as partial:
        partial.write_text(
            "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in records), encoding="utf-8"
        )
    with replacing(dest / _SOURCE_FILENAME) as partial:
        partial.write_text(
            "".join(json.dumps(s, ensure_ascii=False) + "\n" for s in sources), encoding="utf-8"
        )
    logger.info(f"  seismic_risk: round {survey_round}, {len(records)} rows")
