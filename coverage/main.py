"""open_data_coverage を作る。shared/scripts/build-fdl.sh がこのディレクトリで実行する。

1. 市区町村のデータセット（cities/<dataset>）を読み、checks のテーブルを全市区町村分まとめる
2. 項目・ラベル・市区町村の一覧（リポジトリのファイル）とあわせて build/ に書く
3. dbt でテーブルを作る

市区町村のデータセットは data.queria.io から読む。CITY_CATALOG で読み先を変えられる
（{dataset} がデータセットの名前になる。手元で試すときに使う）。
"""

import logging
import os
import sys
from pathlib import Path

import duckdb
import yaml
from dbt.cli.main import dbtRunner

logging.basicConfig(level=logging.INFO, format="%(message)s", force=True)
log = logging.getLogger(__name__)

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from municipalities import directory, published, registry  # noqa: E402

BUILD = Path("build")
CITY_CATALOG = os.environ.get(
    "CITY_CATALOG", "ducklake:https://data.queria.io/datasets/queria/{dataset}/metadata.db"
)


def copy_reference(con: duckdb.DuckDBPyConnection) -> None:
    items = registry.items(catalog_only=True)
    labels = yaml.safe_load((ROOT / "labels.yml").read_text())
    con.execute("CREATE TABLE item (item VARCHAR, ods_no INTEGER, name VARCHAR)")
    con.executemany("INSERT INTO item VALUES (?, ?, ?)", [[i["id"], i.get("ods_no"), i["name"]] for i in items])
    con.execute("CREATE TABLE label (label VARCHAR, text VARCHAR, fixable BOOLEAN, requirement VARCHAR)")
    con.executemany("INSERT INTO label VALUES (?, ?, ?, ?)",
                    [[x["code"], x["text"], x["fixable"], x["requirement"]] for x in labels])
    # Every prefecture and municipality in Japan; dataset is set only for the ones built
    built = {m["lg_code"] for m in registry.targets()}
    con.execute("CREATE TABLE municipality (lg_code VARCHAR, name VARCHAR, prefecture VARCHAR, level VARCHAR, dataset VARCHAR)")
    names = registry.names()
    con.executemany("INSERT INTO municipality VALUES (?, ?, ?, ?, ?)",
                    [[n["lg_code"], n["name"], n["prefecture"],
                      "prefecture" if registry.is_prefecture(n["lg_code"]) else "municipality",
                      (n["dataset"] or None) if n["lg_code"] in built else None]
                     for n in names])
    directory.copy_directory(con, BUILD, names)
    for table in ("item", "label", "municipality"):
        con.execute(f"COPY {table} TO '{BUILD}/{table}.parquet' (FORMAT parquet)")


def attach(con: duckdb.DuckDBPyConnection, dataset: str) -> bool:
    """Attach a municipality's dataset. One not built here yet is left out, and coverage shows it at stage 0:
    either it does not exist, or the published version is still one another repository built, without checks."""
    try:
        con.execute(f"ATTACH '{CITY_CATALOG.format(dataset=dataset)}' AS {dataset} (READ_ONLY)")
    except duckdb.Error as e:
        log.warning("%s: not read (%s)", dataset, e)
        return False
    found = con.execute(
        "SELECT count(*) FROM duckdb_tables() WHERE database_name = ? AND schema_name = 'checks'"
        " AND table_name IN ('coverage', 'issue', 'source')",
        [dataset],
    ).fetchone()[0]
    if found < 3:
        log.warning("%s: not read (no checks tables)", dataset)
        con.execute(f"DETACH {dataset}")
        return False
    return True


def copy_cities(con: duckdb.DuckDBPyConnection) -> None:
    cities = [m["dataset"] for m in registry.targets() if attach(con, m["dataset"])]
    tables = ("coverage", "issue", "source")
    columns = published.columns(con, "checks", tables)
    for table in tables:
        union = " UNION ALL BY NAME ".join(
            published.select_with_renames(
                f"{city}.checks.{table}", columns[(city, table)], {"lg_code": "local_government_code"},
            )
            for city in cities
        )
        con.execute(f"COPY ({union}) TO '{BUILD}/checks_{table}.parquet' (FORMAT parquet)")
        log.info("checks.%s: %d cities", table, len(cities))


def main() -> None:
    BUILD.mkdir(exist_ok=True)
    con = duckdb.connect()
    con.execute("INSTALL ducklake; LOAD ducklake; INSTALL httpfs; LOAD httpfs; INSTALL sqlite; LOAD sqlite")
    copy_reference(con)
    copy_cities(con)
    result = dbtRunner().invoke(["build", "--profiles-dir", "."])
    if not result.success:
        raise SystemExit("dbt build failed")


if __name__ == "__main__":
    main()
