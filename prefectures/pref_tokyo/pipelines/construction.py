"""東京都の工事情報（都道の路上工事・都営地下鉄のエレベーター点検と工事）のダウンロード。

どちらも東京都オープンデータカタログ（CKAN）のパッケージに、今の期間の CSV が 1 つだけ載る。
路上工事は 2 か月ごとに別のファイル名で差し替えられ、エレベーターは毎月同じ URL で上書きされるので、
掲載から外れた期間はカタログから取れなくなる。取った原本は捨てずに持ち続け、テーブルは
持っている原本すべてから毎回作り直す。

1. パッケージの CSV を取り、sha256 を付けて data/assets/<sha256>.csv に置く。
   build-fdl.sh が FDL_ASSETS にこのフォルダを渡し、fdl commit がリポジトリに無いものだけを上げる
2. 原本の一覧（construction.source_files）は前のバージョンの一覧を引き継いで足していく。
   手元に無い原本はデータセットのアセットから取る
3. 期間（リソース名の「YYYY年M月」）ごとに一番新しい原本を読み、行を NDJSON にする。
   型変換は dbt 側で行う
4. 路上工事の起点・終点の住所を data/construction/addresses.ndjson に書く。geocode.py が座標にする

データソース:
- 23区内 都道の路上工事情報（東京都建設局）
  https://catalog.data.metro.tokyo.lg.jp/dataset/t000014d2000000028
- 都営地下鉄各駅エレベーター点検・工事日程データ（東京都交通局）
  https://catalog.data.metro.tokyo.lg.jp/dataset/t000018d0000000051
"""

import json
import logging
import os
import re
import unicodedata
from datetime import UTC, datetime
from hashlib import sha256
from pathlib import Path

import duckdb

from municipalities.read import csv_rows
from pipelines.labour_earnings import USER_AGENT
from shared.fetch import fetch, replacing, write_atomic

logger = logging.getLogger("pipelines")

CATALOG = "https://catalog.data.metro.tokyo.lg.jp"
REMOTE = os.environ.get(
    "FDL_REMOTE", "https://data.queria.io/datasets/queria/pref_tokyo/"
)
ASSETS_DIR = Path("data/assets")

#: テーブル名 → (パッケージ ID, 提供組織コード, 提供組織名)
PACKAGES = {
    "road_works": ("t000014d2000000028", "t000014", "東京都建設局"),
    "elevator_inspections": ("t000018d0000000051", "t000018", "東京都交通局"),
}

#: 原典の列名 → 出力の列名
COLUMNS = {
    "road_works": {
        "道路名": "road_name",
        "事業者名": "operator_name",
        "方向": "direction",
        "起点住所": "start_address",
        "終点住所": "end_address",
        "車線制限の状況（制限車線数／現車線数）": "lane_restriction",
        "工事内容": "work_type",
        "工事目的": "purpose",
        "工事開始期間（年）": "start_year",
        "工事開始期間（月）": "start_month",
        "工事終了期間（年）": "end_year",
        "工事終了期間（月）": "end_month",
        "工事開始予定時間1": "start_time_1",
        "工事終了予定時間1": "end_time_1",
        "工事開始予定時間2": "start_time_2",
        "工事終了予定時間2": "end_time_2",
    },
    "elevator_inspections": {
        "路線ID": "railway_id",
        "路線コード": "railway_code",
        "路線名_日本語": "railway_name",
        "路線名_英語": "railway_name_en",
        "駅ID": "station_id",
        "駅コード": "station_code",
        "駅の並び": "station_order",
        "駅名_日本語": "station_name",
        "駅名_英語": "station_name_en",
        "エレベータID": "elevator_id",
        "停止階": "floors",
        "設置場所": "location",
        "緯度": "latitude",
        "経度": "longitude",
        "重量制限": "weight_limit",
        "点検時間帯": "time_of_day",
        "点検日": "inspection_date",
        "点検開始時間": "start_time",
        "点検終了時間": "end_time",
        "バリアフリー1ルート用": "barrier_free_route",
    },
}

SOURCE_COLUMNS = (
    "table_name",
    "package_id",
    "resource_name",
    "source_url",
    "page_url",
    "period",
    "sha256",
    "bytes",
    "first_seen_at",
    "last_seen_at",
)

_PERIOD_IN_NAME = re.compile(r"(\d{4})年(\d{1,2})月")
_PERIOD_IN_FILE = re.compile(r"^(\d{4})(\d{2})_")


def period_of(resource_name: str, url: str) -> str:
    """リソースの期間の始まり（YYYY-MM）。リソース名の「YYYY年M月」、無ければファイル名の先頭の YYYYMM。"""
    matched = _PERIOD_IN_NAME.search(unicodedata.normalize("NFKC", resource_name))
    if matched:
        return f"{matched.group(1)}-{int(matched.group(2)):02d}"
    matched = _PERIOD_IN_FILE.match(Path(url).name)
    if matched:
        return f"{matched.group(1)}-{matched.group(2)}"
    raise ValueError(f"期間を決められません: {resource_name} {url}")


def csv_resources(package: dict) -> list[dict]:
    """パッケージの CSV のリソース（項目定義書の XLSX などを除く）。"""
    return [
        r
        for r in package["resources"]
        if r.get("format", "").upper() == "CSV" or r["url"].lower().endswith(".csv")
    ]


def parse(text: str, columns: dict[str, str]) -> list[dict]:
    """CSV を出力の列名の行にする。値は原典の文字列のまま。すべて空の行は捨てる。"""
    rows = csv_rows(text)
    if not rows:
        raise ValueError("CSV が空です")
    header = [name.strip() for name in rows[0]]
    missing = [name for name in columns if name not in header]
    if missing:
        raise ValueError(f"見出しに無い列があります: {missing}")
    positions = {columns[name]: header.index(name) for name in columns}
    return [
        {"line_number": str(number)}
        | {
            column: row[i].strip(" \t　") if i < len(row) else ""
            for column, i in positions.items()
        }
        for number, row in enumerate(rows[1:], start=2)
        if any(value.strip() for value in row)
    ]


def previous_sources() -> list[dict]:
    """前のバージョンの construction.source_files。fdl checkout した作業中のカタログから読む。"""
    working = os.environ.get("FDL_WORKING")
    if not working:
        logger.info("  FDL_WORKING が無いので、前のバージョンの原本の一覧は引き継がない")
        return []
    connection = duckdb.connect()
    connection.execute("INSTALL ducklake; LOAD ducklake; INSTALL sqlite; LOAD sqlite")
    data_path = os.environ.get("FDL_DATA_PATH", "").replace("'", "''")
    options = f", DATA_PATH '{data_path}', OVERRIDE_DATA_PATH true" if data_path else ""
    connection.execute(
        f"ATTACH 'ducklake:sqlite:{working.replace(chr(39), chr(39) * 2)}' AS previous (READ_ONLY{options})"
    )
    exists = connection.execute(
        "SELECT count(*) FROM information_schema.tables WHERE table_catalog = 'previous' "
        "AND table_schema = 'construction' AND table_name = 'source_files'"
    ).fetchone()[0]
    if not exists:
        return []
    cursor = connection.execute(
        f"SELECT {', '.join(SOURCE_COLUMNS)} FROM previous.construction.source_files"
    )
    names = [column[0] for column in cursor.description]
    return [
        {name: str(value) if value is not None else "" for name, value in zip(names, row)}
        for row in cursor.fetchall()
    ]


def original(digest: str) -> bytes:
    """原本の中身。手元に無ければデータセットのアセットから取り、sha256 を確かめる。"""
    path = ASSETS_DIR / f"{digest}.csv"
    if path.exists():
        return path.read_bytes()
    body = fetch(f"{REMOTE.rstrip('/')}/assets/{digest}", user_agent=USER_AGENT)
    if sha256(body).hexdigest() != digest:
        raise RuntimeError(f"assets/{digest} の中身が sha256 と合わない")
    write_atomic(path, body)
    return body


def collect_sources(previous: list[dict], now: str) -> list[dict]:
    """掲載中の CSV を取って原本を置き、前の一覧に足した原本の一覧を返す。"""
    sources = {(row["source_url"], row["sha256"]): row for row in previous}
    for table, (package_id, _, _) in PACKAGES.items():
        package = json.loads(
            fetch(
                f"{CATALOG}/api/3/action/package_show?id={package_id}",
                user_agent=USER_AGENT,
            )
        )["result"]
        resources = csv_resources(package)
        if not resources:
            raise RuntimeError(f"{table}: パッケージ {package_id} に CSV がありません")
        for resource in resources:
            body = fetch(resource["url"], user_agent=USER_AGENT)
            digest = sha256(body).hexdigest()
            path = ASSETS_DIR / f"{digest}.csv"
            if not path.exists():
                write_atomic(path, body)
            seen = sources.get((resource["url"], digest))
            sources[(resource["url"], digest)] = {
                "table_name": table,
                "package_id": package_id,
                "resource_name": resource["name"],
                "source_url": resource["url"],
                "page_url": f"{CATALOG}/dataset/{package_id}",
                "period": period_of(resource["name"], resource["url"]),
                "sha256": digest,
                "bytes": str(len(body)),
                "first_seen_at": seen["first_seen_at"] if seen else now,
                "last_seen_at": now,
            }
    return sorted(
        sources.values(),
        key=lambda row: (row["table_name"], row["period"], row["first_seen_at"]),
    )


def latest_per_period(sources: list[dict]) -> list[dict]:
    """テーブルと期間ごとに、一番新しく取った原本。"""
    latest: dict[tuple[str, str], dict] = {}
    for row in sources:
        key = (row["table_name"], row["period"])
        if key not in latest or row["first_seen_at"] >= latest[key]["first_seen_at"]:
            latest[key] = row
    return list(latest.values())


def records_of(source: dict) -> list[dict]:
    """原本の行に、期間と取得元を付ける。"""
    text = original(source["sha256"]).decode("utf-8-sig")
    rows = parse(text, COLUMNS[source["table_name"]])
    if not rows:
        raise RuntimeError(f"{source['source_url']} から行を取り出せません")
    return [
        row
        | {
            "period": source["period"],
            "source_url": source["source_url"],
            "source_sha256": source["sha256"],
        }
        for row in rows
    ]


def addresses_of(records: list[dict]) -> list[dict]:
    """路上工事の起点・終点の住所（geocode.py が読む形）。"""
    org_code, org_title = PACKAGES["road_works"][1:]
    addresses = sorted(
        {
            row[column]
            for row in records
            for column in ("start_address", "end_address")
            if row[column]
        }
    )
    return [
        {"_org_code": org_code, "_org_title": org_title, "address": address}
        for address in addresses
    ]


def write_ndjson(path: Path, rows: list[dict]) -> None:
    with replacing(path) as partial:
        with partial.open("w", encoding="utf-8") as f:
            f.writelines(json.dumps(row, ensure_ascii=False) + "\n" for row in rows)


def download_construction(dest_dir: str) -> None:
    """工事情報の原本を取り、原本の一覧・テーブルごとの行・路上工事の住所を NDJSON に出力する。"""
    dest = Path(dest_dir)
    dest.mkdir(parents=True, exist_ok=True)
    ASSETS_DIR.mkdir(parents=True, exist_ok=True)

    previous = previous_sources()
    logger.info(f"  前のバージョンから原本 {len(previous)} 件")
    sources = collect_sources(previous, datetime.now(UTC).isoformat())
    write_ndjson(dest / "source_files.ndjson", sources)

    latest = latest_per_period(sources)
    for table in PACKAGES:
        records = [
            record
            for source in latest
            if source["table_name"] == table
            for record in records_of(source)
        ]
        write_ndjson(dest / f"{table}.ndjson", records)
        logger.info(f"  {table}: {len(records)} rows")
        if table == "road_works":
            write_ndjson(dest / "addresses.ndjson", addresses_of(records))
