"""Build one theme dataset (themes/<dataset>): an item's rows of every municipality.

Run by shared/scripts/build-fdl.sh in themes/<dataset>. Reads each municipality's
dataset (cities/<dataset>) from data.queria.io, or from CITY_CATALOG
({dataset} becomes the dataset's name) when trying it locally.
"""

import csv
import json
import logging
import os
import sys
import time
from pathlib import Path

import duckdb
from dbt.cli.main import dbtRunner
from fdl import layout, repo
from fdl.stores import open_store
from pyproj import CRS

logging.basicConfig(level=logging.INFO, format="%(message)s", force=True)
log = logging.getLogger(__name__)

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from municipalities import national_keys, private_home, private_owner, published, registry  # noqa: E402

BUILD = Path("build")
PUBLIC_DATASETS = "https://data.queria.io/datasets/queria"
CITY_CATALOG = os.environ.get(
    "CITY_CATALOG", "ducklake:https://data.queria.io/datasets/queria/{dataset}/metadata.db"
)


def attach(con: duckdb.DuckDBPyConnection, dataset: str) -> bool:
    """Attach a municipality's dataset. One not built yet is left out."""
    try:
        con.execute(f"ATTACH '{CITY_CATALOG.format(dataset=dataset)}' AS {dataset} (READ_ONLY)")
        return True
    except duckdb.Error as e:
        log.warning("%s: not read (%s)", dataset, e)
        return False


ATTEMPTS = 3


def item_tables(item: dict) -> tuple[str, ...]:
    """The names a municipality may publish the item's table under, newest first."""
    return tuple(dict.fromkeys((registry.table(item), item["id"])))


def copy_city(con: duckdb.DuckDBPyConnection, dataset: str, tables: tuple[str, ...], folder: Path) -> bool:
    """Copy a municipality's tables of the item to Parquet files and detach its published catalog at once.
    The files are then attached under the dataset's name, so the rest reads them as if published.
    A city pushed while it is read changes its metadata file and DuckDB stops on the new ETag: that
    city is read again. One not built yet is left out."""
    published_name = f"{dataset}__published"
    for attempt in range(1, ATTEMPTS + 1):
        try:
            con.execute(f"ATTACH '{CITY_CATALOG.format(dataset=dataset)}' AS {published_name} (READ_ONLY)")
        except duckdb.Error as e:
            if "ETag" in str(e) and attempt < ATTEMPTS:
                log.warning("%s: changed while attached, attaching again (%d/%d)", dataset, attempt, ATTEMPTS)
                continue
            log.warning("%s: not read (%s)", dataset, e)
            return False
        try:
            present = [table for (table,) in con.execute(
                "SELECT table_name FROM duckdb_tables() WHERE database_name = ? AND schema_name = 'ods'"
                " AND table_name IN (SELECT unnest(?))",
                [published_name, list(tables)],
            ).fetchall()]
            for table in present:
                path = literal(str(folder / f"{dataset}__{table}.parquet"))
                source = f"{published_name}.ods.{table}"
                query = f"SELECT * FROM {source}"
                if table == private_owner.ITEM:
                    # Keep names out of the intermediate files too, including older city tables.
                    names = {name for name, *_ in con.execute(f"DESCRIBE {source}").fetchall()}
                    query = published.select_with_renames(source, names, {"直した箇所": "corrections"})
                    if "直した箇所" in names:
                        names.add("corrections")
                    query = private_owner.hide_sql(con, query, list(names))
                con.execute(f"COPY ({query}) TO {path} (FORMAT parquet)")
            break
        except duckdb.HTTPException as e:
            if attempt == ATTEMPTS or "ETag" not in str(e):
                raise
            log.warning("%s: changed while read, reading again (%d/%d)", dataset, attempt, ATTEMPTS)
        finally:
            con.execute(f"DETACH {published_name}")
    con.execute(f"ATTACH ':memory:' AS {dataset}")
    con.execute(f"CREATE SCHEMA {dataset}.ods")
    for table in present:
        path = literal(str(folder / f"{dataset}__{table}.parquet"))
        con.execute(f"CREATE VIEW {dataset}.ods.{table} AS SELECT * FROM read_parquet({path})")
    return True


def key_legacy_table(con, query: str, names: set[str], city: str, code: str, item: dict) -> str:
    """Add keys to one published table that predates the national_key column."""
    table = f"legacy_ods_{city}"
    correction = "" if {"corrections", "直した箇所"} & names else ", NULL::VARCHAR[] AS corrections"
    con.execute(
        f"CREATE TEMP TABLE {table} AS SELECT *, row_number() OVER () AS _ods_row, "
        f"NULL::VARCHAR AS national_key{correction} FROM ({query})"
    )
    fields = [column["name"] for column in item["columns"] if column["name"] in names]
    quoted = ['"' + name.replace('"', '""') + '"' for name in fields]
    selected = ", ".join(["_ods_row", "corrections", *quoted])
    positions, rows = [], []
    for position, corrections, *values in con.execute(f"SELECT {selected} FROM {table}").fetchall():
        positions.append(position)
        rows.append(dict(zip(fields, values, strict=True)) | {"_fixes": list(corrections or [])})
    national_keys.assign(item, code, rows)
    con.execute(
        f"UPDATE {table} AS original SET national_key = keyed.key, corrections = keyed.fixes "
        "FROM (SELECT unnest(?::BIGINT[]) AS position, unnest(?::VARCHAR[]) AS key, "
        "unnest(?::VARCHAR[][]) AS fixes) AS keyed WHERE original._ods_row = keyed.position",
        [positions, [row["national_key"] for row in rows], [row["_fixes"] for row in rows]],
    )
    return f"SELECT * EXCLUDE (_ods_row) FROM {table}"


def item_queries(con: duckdb.DuckDBPyConnection, cities: list[str], item: dict, codes: dict[str, str] | None = None) -> list[str]:
    if "ods_no" in item:
        with (ROOT / "items" / f"{item['id']}.columns.csv").open(encoding="utf-8") as schema:
            item = item | {"columns": list(csv.DictReader(schema))}
    tables = item_tables(item)
    available = published.columns(con, "ods", tables)
    queries = []
    for city in cities:
        for table in tables:
            if names := available.get((city, table)):
                query = published.select_with_renames(
                    f"{city}.ods.{table}", names, {"出典URL": "source_url", "直した箇所": "corrections"},
                )
                if "ods_no" in item and "national_key" not in names:
                    if codes is None:
                        raise ValueError("municipality codes are required for standard ODS tables")
                    query = key_legacy_table(con, query, names, city, codes[city], item)
                if codes and city in codes and {"source_url", "出典URL"} & set(names):
                    from municipalities.rejected_sources import exclude_legacy
                    query = exclude_legacy(query, codes[city], item["id"])
                queries.append(query)
                break
    return queries


# By item: the condition every row of a publisher meets, and the column that names its snapshot
SCOPED_CHECKS = {
    "town_population": ("reference_date IS NOT NULL AND population >= 0 AND households >= 0", "reference_date"),
    "roadside_land_value": ("price > 0 AND price_survey_date IS NOT NULL AND geometry LIKE '%LINESTRING (%'", "fiscal_year"),
}


def scoped_queries(con, item, targets) -> list[str]:
    """The snapshot of each publisher, complete or refused. One not built since it was registered is left out."""
    table = registry.table(item)
    by_code = {target["lg_code"]: target["dataset"] for target in targets}
    queries = []
    # A municipality with several files is registered once for each
    for code in dict.fromkeys(source["lg_code"] for source in item["sources"]):
        dataset = by_code[code]
        if not attach(con, dataset):
            raise ValueError(f"{dataset}: cannot read {table}")
        published_table = f"{dataset}.ods.{table}"
        if not con.execute("SELECT count(*) FROM duckdb_tables() WHERE database_name = ? AND schema_name = 'ods'"
                           " AND table_name = ?", [dataset, table]).fetchone()[0]:
            log.warning("%s: %s is registered but not published yet", dataset, table)
            continue
        complete, snapshot = SCOPED_CHECKS[item["id"]]
        total, valid, dates = con.execute(
            f"SELECT count(*), count(*) FILTER (WHERE local_government_code = ? AND {complete}"
            f" AND source_url IS NOT NULL), count(DISTINCT {snapshot})"
            f" FROM {published_table}",
            [code],
        ).fetchone()
        if not total or total != valid or dates != 1:
            raise ValueError(f"{dataset}: invalid or missing {table} snapshot")
        queries.append(f"SELECT * FROM {published_table}")
    if not queries:
        raise ValueError(f"{item['id']}: no publisher has the table")
    return queries


def literal(value: str) -> str:
    return "'" + value.replace("'", "''") + "'"


def public_source(dataset: str, version_pin: str | None) -> tuple[str, str, str]:
    store = open_store(f"{PUBLIC_DATASETS}/{dataset}/")
    version = repo.head(store, "refs/heads/main")
    if version is None:
        raise ValueError(f"{dataset}: no published main version")
    if version_pin is not None and version.id != version_pin:
        raise ValueError(f"{dataset}: expected main {version_pin}, found {version.id}")
    metadata = f"{store.url.rstrip('/')}/{layout.version_metadata(version)}"
    return version.id, f"ducklake:{metadata}", repo.data_url(store)


def attach_version(con, alias: str, catalog: str, data_path: str) -> None:
    options = f"DATA_PATH {literal(data_path)}, OVERRIDE_DATA_PATH true, " if data_path else ""
    statement = f"ATTACH {literal(catalog)} AS {alias} ({options}READ_ONLY)"
    if not catalog.startswith("ducklake:https://"):
        con.execute(statement)
        return
    # The public metadata can take a moment to become readable after main moves.
    for delay in (2, 4, 8, 16, 32):
        try:
            con.execute(statement)
            return
        except duckdb.IOException:
            log.info("%s: published catalog not readable yet, retrying in %ds", alias, delay)
            time.sleep(delay)
    con.execute(statement)


def registered_union(con, item, targets, pins, resolve=public_source) -> str:
    """Read a complete set of explicitly registered city tables at immutable versions."""
    by_code = {target["lg_code"]: target["dataset"] for target in targets}
    codes = sorted(set(item["city_codes"]))
    if not codes or set(codes) - by_code.keys():
        raise ValueError(f"{item['id']}: missing registered city datasets")
    if set(pins) - {by_code[code] for code in codes}:
        raise ValueError(f"{item['id']}: a pinned dataset is not registered")
    with (ROOT / "items" / f"{item['id']}.columns.csv").open(encoding="utf-8") as schema:
        columns = [column["name"] for column in csv.DictReader(schema)
                   if column["name"] not in {"source_dataset", "source_version"}]
    select_columns = ", ".join(columns)

    parts = []
    for index, code in enumerate(codes):
        dataset = by_code[code]
        version, catalog, data_path = resolve(dataset, pins.get(dataset))
        alias = f"city_{index}"
        attach_version(con, alias, catalog, data_path)
        table = f"{alias}.ods.{registry.table(item)}"
        total, valid = con.execute(
            f"SELECT count(*), count(*) FILTER (WHERE local_government_code = ?) FROM {table}", [code]
        ).fetchone()
        if not total or total != valid:
            raise ValueError(f"{dataset}: expected nonempty {table} with municipality code {code}")
        con.execute(f"SELECT {select_columns} FROM {table} LIMIT 0")
        if item["id"] == "residential_address":
            for name, in con.execute(f"SELECT DISTINCT frontage_hull_crs FROM {table}").fetchall():
                crs = CRS.from_user_input(name)
                if not crs.is_projected or any(axis.unit_conversion_factor != 1 for axis in crs.axis_info):
                    raise ValueError(f"{dataset}: {name} does not have projected coordinates in metres")
        parts.append(
            f"SELECT {select_columns}, {literal(dataset)} AS source_dataset, "
            f"{literal(version)} AS source_version FROM {table}"
        )
        log.info("%s %s: %d rows at %s", item["id"], dataset, total, version)
    return " UNION ALL BY NAME ".join(parts)


def verify_national_keys(con, union: str, item_id: str) -> None:
    blank, duplicate = con.execute(
        "SELECT count(*) FILTER (WHERE national_key IS NULL OR trim(national_key) = ''), "
        "count(national_key) - count(DISTINCT national_key) "
        f"FROM ({union})"
    ).fetchone()
    if blank or duplicate:
        raise ValueError(f"{item_id}: {blank} blank national keys, {duplicate} duplicate national keys")


def theme_item(theme: str) -> dict:
    """The item of a national dataset. An item kept only in the municipalities' datasets names none."""
    return next(i for i in registry.items() if i.get("dataset") == theme)


def main() -> None:
    item = theme_item(Path.cwd().name)
    BUILD.mkdir(exist_ok=True)
    con = duckdb.connect()
    con.execute("INSTALL ducklake; LOAD ducklake; INSTALL httpfs; LOAD httpfs; INSTALL sqlite; LOAD sqlite")
    targets = registry.targets()
    if "city_codes" in item:
        pins = json.loads(os.environ.get("CITY_VERSION_PINS", "{}"))
        if not isinstance(pins, dict) or any(not isinstance(pin, str) or not pin for pin in pins.values()):
            raise ValueError("CITY_VERSION_PINS must map dataset names to published version IDs")
        union = registered_union(con, item, targets, pins)
    elif item.get("sources_only"):
        union = " UNION ALL BY NAME ".join(scoped_queries(con, item, targets))
    else:
        # Each city is copied and detached at once: a city pushed during the long read rereads only itself
        folder = BUILD / "cities"
        folder.mkdir(exist_ok=True)
        cities = [m["dataset"] for m in targets if copy_city(con, m["dataset"], item_tables(item), folder)]
        codes = {m["dataset"]: m["lg_code"] for m in targets}
        queries = item_queries(con, cities, item, codes)
        if not queries:
            raise SystemExit(f"no city published the {item['id']} table")
        union = " UNION ALL BY NAME ".join(queries)
        log.info("%s: %d cities", item["id"], len(queries))
    if item["id"] in private_home.ITEMS:
        # A municipality's dataset may have been built before homes were left out
        columns = [name for name, *_ in con.execute(f"DESCRIBE {union}").fetchall()]
        union = private_home.hide_sql(item["id"], union, columns)
    parquet = literal(str(BUILD / f"{item['id']}.parquet"))
    con.execute(f"COPY ({union}) TO {parquet} (FORMAT parquet)")
    if "ods_no" in item:
        verify_national_keys(con, f"SELECT national_key FROM read_parquet({parquet})", item["id"])
    result = dbtRunner().invoke(["build", "--profiles-dir", "."])
    if not result.success:
        raise SystemExit("dbt build failed")


if __name__ == "__main__":
    main()
