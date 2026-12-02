"""open_data_coverage を作る。shared/scripts/build-fdl.sh がこのディレクトリで実行する。

1. 市区町村のデータセット（cities/<dataset>）を読み、checks と ods のテーブルを全市区町村分まとめる
2. 項目・ラベル・市区町村の一覧（リポジトリのファイル）とあわせて build/ に書く
3. dbt でテーブルを作る

市区町村のデータセットは data.queria.io から読む。CITY_CATALOG で読み先を変えられる
（{dataset} がデータセットの名前になる。手元で試すときに使う）。
"""

import csv
import logging
import os
from pathlib import Path

import duckdb
import yaml
from dbt.cli.main import dbtRunner

logging.basicConfig(level=logging.INFO, format="%(message)s", force=True)
log = logging.getLogger(__name__)

ROOT = Path(__file__).resolve().parent.parent
BUILD = Path("build")
CITY_CATALOG = os.environ.get(
    "CITY_CATALOG", "ducklake:https://data.queria.io/datasets/queria/{dataset}/metadata.db"
)


def copy_reference(con: duckdb.DuckDBPyConnection) -> None:
    items = yaml.safe_load((ROOT / "items/items.yml").read_text())
    labels = yaml.safe_load((ROOT / "labels.yml").read_text())
    con.execute("CREATE TABLE item (item VARCHAR, ods_no INTEGER, name VARCHAR)")
    con.executemany("INSERT INTO item VALUES (?, ?, ?)", [[i["id"], i["ods_no"], i["name"]] for i in items])
    con.execute("CREATE TABLE label (label VARCHAR, text VARCHAR, fixable BOOLEAN, requirement VARCHAR)")
    con.executemany("INSERT INTO label VALUES (?, ?, ?, ?)",
                    [[x["code"], x["text"], x["fixable"], x["requirement"]] for x in labels])
    con.execute(f"CREATE TABLE municipality AS SELECT lg_code, name, prefecture, dataset "
                f"FROM read_csv('{ROOT}/municipalities.csv', all_varchar = true)")
    for table in ("item", "label", "municipality"):
        con.execute(f"COPY {table} TO '{BUILD}/{table}.parquet' (FORMAT parquet)")


def attach(con: duckdb.DuckDBPyConnection, dataset: str) -> bool:
    """Attach a municipality's dataset. One not built yet is left out, and coverage shows it at stage 0."""
    try:
        con.execute(f"ATTACH '{CITY_CATALOG.format(dataset=dataset)}' AS {dataset} (READ_ONLY)")
        return True
    except duckdb.Error as e:
        log.warning("%s: not read (%s)", dataset, e)
        return False


def copy_cities(con: duckdb.DuckDBPyConnection) -> None:
    items = [i["id"] for i in yaml.safe_load((ROOT / "items/items.yml").read_text())]
    cities = [d for d in (m["dataset"] for m in csv.DictReader(open(ROOT / "municipalities.csv")))
              if attach(con, d)]
    for table in ["checks.coverage", "checks.issue", "checks.source"] + [f"ods.{i}" for i in items]:
        union = " UNION ALL BY NAME ".join(f"SELECT * FROM {d}.{table}" for d in cities)
        name = table.replace(".", "_")
        con.execute(f"COPY ({union}) TO '{BUILD}/{name}.parquet' (FORMAT parquet)")
        log.info("%s: %d cities", table, len(cities))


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
