"""open_data_coverage を作る。shared/scripts/build-fdl.sh がこのディレクトリで実行する。

1. 市区町村のデータセット（cities/<dataset>）を読み、checks のテーブルを全市区町村分まとめる
2. 項目・ラベル（リポジトリのファイル）、都道府県・市区町村の一覧（official_sites のデータセット）と取得の記録（municipal-observations ブランチ）を build/ に書く
3. dbt でテーブルを作る

市区町村のデータセットは data.queria.io から読む。CITY_CATALOG で読み先を変えられる
（{dataset} がデータセットの名前になる。手元で試すときに使う）。
COVERAGE_REUSE_PUBLISHED_CHECKS=1 で、FDL_WORKING にある公開済みの判定表を再利用する。
"""

import json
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
from municipalities import (  # noqa: E402
    directory, governments, observation_tables, owner_checks, private_home, published, registry, status,
)

BUILD = Path("build")
CITY_CATALOG = os.environ.get(
    "CITY_CATALOG", "ducklake:https://data.queria.io/datasets/queria/{dataset}/metadata.db"
)


def copy_reference(con: duckdb.DuckDBPyConnection, names: list[dict], checks_date: str) -> None:
    items = registry.items(catalog_only=True)
    labels = yaml.safe_load((ROOT / "labels.yml").read_text())
    con.execute("CREATE TABLE item (item VARCHAR, ods_no INTEGER, name VARCHAR)")
    con.executemany("INSERT INTO item VALUES (?, ?, ?)", [[i["id"], i.get("ods_no"), i["name"]] for i in items])
    con.execute("CREATE TABLE label (label VARCHAR, text VARCHAR, fix VARCHAR, fixable BOOLEAN, requirement VARCHAR,"
                " effect VARCHAR)")
    con.executemany("INSERT INTO label VALUES (?, ?, ?, ?, ?, ?)",
                    [[x["code"], x["text"], x.get("fix"), x["fixable"], x["requirement"], x["effect"]]
                     for x in labels])
    con.execute("CREATE TABLE status_definition (status VARCHAR, position INTEGER, axis VARCHAR, text VARCHAR,"
                " text_en VARCHAR, description VARCHAR, description_en VARCHAR)")
    con.executemany("INSERT INTO status_definition VALUES (?, ?, ?, ?, ?, ?, ?)",
                    [[d["code"], n, d["axis"], d["text"], d["text_en"], d["description"], d["description_en"]]
                     for n, d in enumerate(status.definitions(), 1)])
    # Every prefecture and municipality in Japan; dataset is set only for the ones built
    built = {m["lg_code"] for m in registry.targets()}
    con.execute("CREATE TABLE municipality (lg_code VARCHAR, name VARCHAR, prefecture VARCHAR, level VARCHAR, dataset VARCHAR)")
    con.executemany("INSERT INTO municipality VALUES (?, ?, ?, ?, ?)",
                    [[n["lg_code"], n["name"], n["prefecture"],
                      "prefecture" if registry.is_prefecture(n["lg_code"]) else "municipality",
                      (n["dataset"] or None) if n["lg_code"] in built else None]
                     for n in names])
    directory.copy_directory(con, BUILD, names, checks_date=checks_date)
    for table in ("item", "label", "status_definition", "municipality"):
        con.execute(f"COPY {table} TO '{BUILD}/{table}.parquet' (FORMAT parquet)")


def copy_statuses(con: duckdb.DuckDBPyConnection, entities: list[str]) -> None:
    """The status of every prefecture and municipality and item, from the checks and the catalog survey."""
    items = registry.items(catalog_only=True)
    effects = {x["code"]: x["effect"] for x in yaml.safe_load((ROOT / "labels.yml").read_text())}
    # A file was found when the row has its URL. A document keeps stage 0, so the stage cannot tell
    checks = {(code, item): found for code, item, found in con.execute(
        f"SELECT local_government_code, item, url IS NOT NULL FROM '{BUILD}/checks_coverage.parquet'"
    ).fetchall()}
    issues: dict[tuple[str, str], set[str]] = {}
    for code, item, label in con.execute(
        f"SELECT local_government_code, item, label FROM '{BUILD}/checks_issue.parquet'"
    ).fetchall():
        issues.setdefault((code, item), set()).add(label)
    discovery = {code: set(numbers) for code, numbers in con.execute(
        "SELECT local_government_code, item_numbers FROM catalog_item_discovery"
    ).fetchall()}
    # The pairs whose checks were read, where the dataset had somewhere to look: its catalog, or the
    # sources items.yml lists. A dataset with no catalog still writes a row for every item it applies.
    portals = {t["lg_code"] for t in registry.targets() if t["portal"]}
    sources = {(s["lg_code"], item["id"]) for item in items for s in item.get("sources", [])}
    searched = {(code, item) for code, item in checks if code in portals or (code, item) in sources}
    # Only the recorded items were checked. A file or a catalog match takes precedence.
    searched.update(con.execute(
        "SELECT lg_code, item FROM read_csv(?, all_varchar = true)",
        [str(ROOT / "coverage/reference/site_search.csv")],
    ).fetchall())
    # The judged file broke a fatal rule of the Digital Agency's machine readability rules: harunobu
    # scores level 1 as 0
    malformed = frozenset(con.execute(
        f"SELECT c.local_government_code, c.item FROM '{BUILD}/checks_coverage.parquet' c"
        f" JOIN '{BUILD}/checks_readability.parquet' r USING (local_government_code, item, url)"
        " WHERE r.level = 1 AND r.forced_zero"
    ).fetchall())
    con.execute("CREATE TABLE status (local_government_code VARCHAR, item VARCHAR, status VARCHAR,"
                " conformance VARCHAR, marks VARCHAR[])")
    con.executemany("INSERT INTO status VALUES (?, ?, ?, ?, ?)", status.rows(
        entities, items, effects, checks=checks, issues=issues, searched=searched, discovery=discovery,
        malformed=malformed, websites=status.website_survey(),
    ))
    con.execute(f"COPY status TO '{BUILD}/status.parquet' (FORMAT parquet)")


def copy_observations(con: duckdb.DuckDBPyConnection) -> None:
    """The record of every check, from the archive the Apply workflow leaves (OBSERVATIONS_ARCHIVE
    changes where it is read)."""
    runs = observation_tables.fetch(os.environ.get("OBSERVATIONS_ARCHIVE", observation_tables.ARCHIVE), BUILD / "runs")
    observation_tables.write(con, runs, BUILD)
    log.info("observations: %d runs", len(runs))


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


# The tables about each judged file: the name in the cities' checks schema, its schema, and the name
# this dataset publishes it under in the coverage schema
FILE_CHECKS = {
    "readability": ("local_government_code VARCHAR, item VARCHAR, url VARCHAR, level INTEGER, score INTEGER,"
                    " passed INTEGER, total INTEGER, not_run INTEGER, forced_zero BOOLEAN", "readability"),
    "readability_rule": ("local_government_code VARCHAR, item VARCHAR, url VARCHAR, rule_id VARCHAR,"
                         " level INTEGER, run BOOLEAN, passed BOOLEAN, severity VARCHAR, violations INTEGER",
                         "readability_rules"),
    "readability_violation": ("local_government_code VARCHAR, item VARCHAR, url VARCHAR, rule_id VARCHAR,"
                              " sheet VARCHAR, cell_range VARCHAR, description VARCHAR", "readability_violations"),
    "original_rows": ("local_government_code VARCHAR, item VARCHAR, url VARCHAR, row_number INTEGER,"
                      " cells VARCHAR[]", "original_rows"),
}

# A municipality's dataset may have been built before homes were left out
HIDE_HOMES = {"original_rows": private_home.hide_cells_sql, "readability_violation": private_home.hide_quoted_sql}


def copy_file_checks(con: duckdb.DuckDBPyConnection, sources: dict[str, list[str]]) -> None:
    """The tables about each judged file, from the tables given for each (a version built before a
    table was added has none). Written empty when there are none, so the models always have the columns."""
    for table, (schema, _) in FILE_CHECKS.items():
        con.execute(f"CREATE OR REPLACE TABLE {table} ({schema})")
        for source in sources[table]:
            con.execute(f"INSERT INTO {table} BY NAME SELECT * FROM {source}")
    owner_checks.hide_published(con)
    for table in FILE_CHECKS:
        rows = HIDE_HOMES.get(table, lambda query: query)(f"SELECT * FROM {table}")
        con.execute(f"COPY ({rows}) TO '{BUILD}/checks_{table}.parquet' (FORMAT parquet)")
        log.info("checks.%s: %d tables", table, len(sources[table]))


def copy_rules(con: duckdb.DuckDBPyConnection) -> None:
    """The machine readability rules, in the Digital Agency's words that harunobu ships with."""
    import harunobu

    path = Path(harunobu.__file__).parent / "resources" / "original_rule_descriptions.json"
    rules = json.loads(path.read_text(encoding="utf-8"))
    con.execute("CREATE TABLE readability_rule_definition (rule_id VARCHAR, level INTEGER, name VARCHAR,"
                " description VARCHAR)")
    con.executemany("INSERT INTO readability_rule_definition VALUES (?, ?, ?, ?)", [
        [rule_id, int(rule["level"].removeprefix("Level")), rule["name"], rule["description"]]
        for rule_id, rule in sorted(rules.items())
    ])
    con.execute(f"COPY readability_rule_definition TO '{BUILD}/readability_rule_definition.parquet' (FORMAT parquet)")


ATTEMPTS = 3


def built_on(con: duckdb.DuckDBPyConnection, dataset: str) -> date:
    """The day, in Japan, the attached version of a municipality's dataset was built. Its files are
    downloaded and checked in that build."""
    return con.execute(
        "SELECT CAST(max(snapshot_time) AT TIME ZONE 'Asia/Tokyo' AS DATE) FROM ducklake_snapshots(?)", [dataset]
    ).fetchone()[0]


def copy_city(con: duckdb.DuckDBPyConnection, dataset: str) -> tuple[str, date] | None:
    """Copy a municipality's checks tables into an in-memory database and detach the published one.
    Returns the local database's name and the day the city was checked, or None when the city is not
    read. A city pushed while it is read changes its metadata file and DuckDB stops on the new ETag:
    that city is read again."""
    local = f"{dataset}__local"
    for attempt in range(1, ATTEMPTS + 1):
        if not attach(con, dataset):
            return None
        try:
            con.execute(f"ATTACH ':memory:' AS {local}")
            con.execute(f"CREATE SCHEMA {local}.checks")
            for (table,) in con.execute(
                "SELECT table_name FROM duckdb_tables() WHERE database_name = ? AND schema_name = 'checks'"
                " AND table_name IN (SELECT unnest(?))",
                [dataset, ["coverage", "issue", "source", *FILE_CHECKS]],
            ).fetchall():
                con.execute(f"CREATE TABLE {local}.checks.{table} AS SELECT * FROM {dataset}.checks.{table}")
            return local, built_on(con, dataset)
        except duckdb.HTTPException as e:
            con.execute(f"DETACH DATABASE IF EXISTS {local}")
            if attempt == ATTEMPTS or "ETag" not in str(e):
                raise
            log.warning("%s: changed while read, reading again (%d/%d)", dataset, attempt, ATTEMPTS)
        finally:
            con.execute(f"DETACH {dataset}")
    return None


def copy_checked_on(con: duckdb.DuckDBPyConnection, query: str, values: list | None = None) -> None:
    """The day each municipality was checked, from a query of its code and the day."""
    con.execute("CREATE OR REPLACE TABLE checked_on (local_government_code VARCHAR, checked_on DATE)")
    con.execute(f"INSERT INTO checked_on {query}", values or [])
    con.execute(f"COPY checked_on TO '{BUILD}/checks_checked_on.parquet' (FORMAT parquet)")


def copy_cities(con: duckdb.DuckDBPyConnection, entities: list[str]) -> None:
    targets = [m for m in registry.targets() if m["lg_code"] in set(entities)]
    # Each city is copied and detached at once: a city pushed during the long read rereads only itself
    read = [(m["lg_code"], *city) for m in targets if (city := copy_city(con, m["dataset"]))]
    cities = [local for _, local, _ in read]
    copy_checked_on(con, "SELECT * FROM (VALUES " + ", ".join(["(?, ?)"] * len(read)) + ")",
                    [value for code, _, day in read for value in (code, day)])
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
    present = published.columns(con, "checks", tuple(FILE_CHECKS))
    copy_file_checks(con, {table: [f"{city}.checks.{table}" for city in cities if (city, table) in present]
                           for table in FILE_CHECKS})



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
    # A version published before the day was added has none
    dated = "checked_on" in published.columns(con, "coverage", ("municipalities",)).get(
        ("prior_checks", "municipalities"), ())
    copy_checked_on(con, "SELECT local_government_code, checked_on FROM prior_checks.coverage.municipalities"
                         " WHERE checked_on IS NOT NULL" if dated else "SELECT NULL, NULL WHERE false")
    names = {table: name for table, (_, name) in FILE_CHECKS.items()}
    published_tables = published.columns(con, "coverage", tuple(names.values()))
    copy_file_checks(con, {
        table: [f"prior_checks.coverage.{name}"] if ("prior_checks", name) in published_tables else []
        for table, name in names.items()
    })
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
    names = governments.read()
    entities = [name["lg_code"] for name in names]
    if os.environ.get("COVERAGE_REUSE_PUBLISHED_CHECKS") == "1":
        checks_date = copy_published_checks(con)
    else:
        copy_cities(con, entities)
        checks_date = date.today().isoformat()
    from municipalities.rejected_sources import exclude_checks
    exclude_checks(con, BUILD, FILE_CHECKS)
    copy_reference(con, names, checks_date)
    copy_rules(con)
    copy_statuses(con, entities)
    copy_observations(con)
    result = dbtRunner().invoke(["build", "--profiles-dir", "."])
    if not result.success:
        raise SystemExit("dbt build failed")


if __name__ == "__main__":
    main()
