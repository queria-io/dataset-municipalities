"""open_data_coverage を作る。shared/scripts/build-fdl.sh がこのディレクトリで実行する。

1. 市区町村のデータセット（cities/<dataset>）を読み、checks のテーブルを全市区町村分まとめる
2. 項目・ラベル・市区町村の一覧（リポジトリのファイル）とあわせて build/ に書く
3. dbt でテーブルを作る

市区町村のデータセットは data.queria.io から読む。CITY_CATALOG で読み先を変えられる
（{dataset} がデータセットの名前になる。手元で試すときに使う）。
COVERAGE_REUSE_PUBLISHED_CHECKS=1 で、FDL_WORKING にある公開済みの判定表を再利用する。
"""

import logging
import os
import sys
from datetime import date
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


def copy_reference(con: duckdb.DuckDBPyConnection, checks_date: str) -> None:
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
    directory.copy_directory(con, BUILD, names, checks_date=checks_date)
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



CHECK_COLUMNS = {
    "coverage": ("item", "stage", "stale", "url", "modified", "rows"),
    "issue": ("item", "label", "column_name", "count", "message", "fixed"),
    "source": ("item", "title", "file_name", "url", "page_url", "format", "license", "modified"),
}


def copy_published_checks(con: duckdb.DuckDBPyConnection) -> str:
    """Use the checks already in the local DuckLake checkout."""
    if not (working := os.environ.get("FDL_WORKING")) or not Path(working).is_file():
        raise ValueError("reusing checks requires an existing FDL_WORKING catalog")
    con.execute("ATTACH ? AS prior_checks (TYPE DUCKLAKE, META_TYPE 'sqlite', READ_ONLY)", [working])
    try:
        return export_published_checks(con)
    finally:
        con.execute("DETACH prior_checks")


def export_published_checks(con: duckdb.DuckDBPyConnection) -> str:
    schemas = (
        ("coverage", ("coverages", "issues", "sources")),
        ("main", ("coverage", "issue", "source")),
    )
    for schema, tables in schemas:
        columns = published.columns(con, schema, tables)
        if all(("prior_checks", table) in columns for table in tables):
            break
    else:
        raise ValueError("FDL_WORKING does not contain the published checks tables")

    selections = {}
    for (raw_name, fields), table in zip(CHECK_COLUMNS.items(), tables, strict=True):
        names = columns[("prior_checks", table)]
        code = "local_government_code" if "local_government_code" in names else "lg_code"
        if not {code, *fields} <= names:
            raise ValueError(f"published checks table {schema}.{table} is missing expected columns")
        selected = ", ".join(f'"{name}"' for name in fields)
        selections[raw_name] = (
            f'SELECT "{code}" AS local_government_code, {selected} FROM prior_checks.{schema}.{table}'
        )

    select_coverage = selections["coverage"]
    if "checked" in columns[("prior_checks", tables[0])]:
        select_coverage += " WHERE checked"
    else:
        # Older aggregate tables filled in stage zero for the entire registry.
        # Recover the scope of those checks from governments and items with published sources.
        select_sources = selections["source"]
        select_coverage = (
            f"SELECT c.* FROM ({select_coverage}) AS c "
            f"WHERE EXISTS (SELECT 1 FROM ({select_sources}) AS s "
            "WHERE s.local_government_code = c.local_government_code) "
            f"AND EXISTS (SELECT 1 FROM ({select_sources}) AS s WHERE s.item = c.item)"
        )
    selections["coverage"] = select_coverage

    for name in ("coverage", "source"):
        if not con.execute(f"SELECT EXISTS ({selections[name]})").fetchone()[0]:
            raise ValueError(f"previously published checks {name} has no rows")
    checks_date = previous_checks_date(con)
    for name, select in selections.items():
        con.execute(f"COPY ({select}) TO ? (FORMAT parquet)", [str(BUILD / f"checks_{name}.parquet")])
    log.info("reusing published checks from %s", checks_date)
    return checks_date


def previous_checks_date(con: duckdb.DuckDBPyConnection) -> str:
    has_snapshot = bool(con.execute(
        "SELECT EXISTS (SELECT 1 FROM duckdb_tables() WHERE database_name = 'prior_checks'"
        " AND schema_name = 'coverage' AND table_name = 'web_snapshot')"
    ).fetchone()[0])
    if has_snapshot:
        checks_date, = con.execute(
            "SELECT json_extract_string(snapshot, '$.metadata.checksGeneratedAt') "
            "FROM prior_checks.coverage.web_snapshot"
        ).fetchone()
    else:
        checks_date, = con.execute(
            "SELECT strftime(snapshot_time AT TIME ZONE 'UTC', '%Y-%m-%d') "
            "FROM ducklake_snapshots('prior_checks') ORDER BY snapshot_id DESC LIMIT 1"
        ).fetchone()
    return date.fromisoformat(checks_date).isoformat()


def main() -> None:
    BUILD.mkdir(exist_ok=True)
    con = duckdb.connect()
    con.execute("INSTALL ducklake; LOAD ducklake; INSTALL httpfs; LOAD httpfs; INSTALL sqlite; LOAD sqlite")
    if os.environ.get("COVERAGE_REUSE_PUBLISHED_CHECKS") == "1":
        checks_date = copy_published_checks(con)
    else:
        copy_cities(con)
        checks_date = date.today().isoformat()
    copy_reference(con, checks_date)
    result = dbtRunner().invoke(["build", "--profiles-dir", "."])
    if not result.success:
        raise SystemExit("dbt build failed")


if __name__ == "__main__":
    main()
