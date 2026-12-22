"""Publish the catalogue directory and title inventory alongside the specification checks."""

import csv
import json
import os
from collections import defaultdict
from datetime import date
from pathlib import Path
from urllib.parse import urlsplit

import duckdb

from municipalities import discovery, registry

ROOT = Path(__file__).resolve().parent.parent
REFERENCE = ROOT / "coverage" / "reference"


def http_url(url: str) -> bool:
    try:
        parts = urlsplit(url)
        return parts.scheme in {"http", "https"} and bool(parts.hostname) and parts.username is None
    except ValueError:
        return False


def directory_rows(names: list[dict], baseline: list[dict], catalogs: list[dict]):
    registered = {row["code"]: row for row in baseline}
    catalogs_by_code = defaultdict(list)
    for row in catalogs:
        if http_url(row["url"]):
            catalogs_by_code[row["lg_code"]].append(row)

    for name in names:
        code = name["lg_code"]
        original = registered.get(code, {})
        surveyed = catalogs_by_code[code]
        unreachable = {row["url"] for row in surveyed if row["kind"] == "unreachable"}
        sites = {}
        for row in surveyed:
            if row["kind"] != "unreachable":
                sites.setdefault(row["url"], {"url": row["url"], "name": row["title"]})
        for site in original.get("sites", []):
            if http_url(site["url"]) and site["url"] not in unreachable:
                sites.setdefault(site["url"], site)
        # Reachable entries win when another survey classified the same URL differently.
        dead_site_count = max(original.get("deadSiteCount", 0), len(unreachable - sites.keys()))
        yield (
            code, original.get("name"), original.get("portalPageUrl"), list(sites.values()),
            original.get("api", "unknown"), original.get("license"),
            original.get("firstRegisteredAt"), original.get("updatedAt"),
            original.get("categories", []), dead_site_count, original.get("listed", False),
        )


def previous_rows(con: duckdb.DuckDBPyConnection, table: str, columns: str) -> list[tuple]:
    """Rows of a table in the version already checked out for this build, so a transient
    catalogue outage or an unrelated rebuild cannot undo a prior measurement."""
    if not (working := os.environ.get("FDL_WORKING")):
        return []
    con.execute("ATTACH ? AS previous (TYPE DUCKLAKE, META_TYPE 'sqlite', READ_ONLY)", [working])
    try:
        exists = con.execute("""
            SELECT count(*) FROM duckdb_tables()
            WHERE database_name = 'previous' AND schema_name = 'coverage' AND table_name = ?
        """, [table]).fetchone()[0]
        if not exists:
            return []
        return con.execute(f"SELECT {columns} FROM previous.coverage.{table}").fetchall()
    finally:
        con.execute("DETACH previous")


def previous_discovery(con: duckdb.DuckDBPyConnection) -> dict[str, tuple[list[int], str]]:
    return {
        code: (items, measured_at)
        for code, items, measured_at in previous_rows(
            con, "catalog_item_discovery", "local_government_code, item_numbers, measured_at")
    }


def previous_datasets(con: duckdb.DuckDBPyConnection) -> dict[str, list[tuple]]:
    datasets = defaultdict(list)
    for code, *row in previous_rows(
            con, "catalog_datasets", "local_government_code, title, page_url, formats, modified, host"):
        datasets[code].append(tuple(row))
    return datasets


def copy_directory(
    con: duckdb.DuckDBPyConnection, build: Path, names: list[dict], *, checks_date: str | None = None,
) -> None:
    baseline = json.loads((REFERENCE / "directory.json").read_text(encoding="utf-8"))
    inventory = json.loads((REFERENCE / "catalog-discovery.json").read_text(encoding="utf-8"))
    with (ROOT / "catalogs.csv").open(encoding="utf-8", newline="") as source:
        catalogs = list(csv.DictReader(source))

    con.execute("""CREATE TABLE directory_reference (
        local_government_code VARCHAR,
        registered_name VARCHAR,
        portal_page_url VARCHAR,
        sites STRUCT(url VARCHAR, name VARCHAR)[],
        api VARCHAR,
        license VARCHAR,
        first_registered_at VARCHAR,
        updated_at VARCHAR,
        categories VARCHAR[],
        dead_site_count INTEGER,
        listed BOOLEAN
    )""")
    directory = list(directory_rows(names, baseline["municipalities"], catalogs))
    con.executemany("INSERT INTO directory_reference VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", directory)

    items = inventory["items"]
    if [row["no"] for row in items] != list(range(1, 32)):
        raise ValueError("catalog discovery item definitions must have numbers 1 to 31")
    con.execute("""CREATE TABLE catalog_items (
        ods_no INTEGER, name VARCHAR, book VARCHAR, keywords VARCHAR[], excludes VARCHAR[]
    )""")
    con.executemany("INSERT INTO catalog_items VALUES (?, ?, ?, ?, ?)",
                    [(r["no"], r["name"], r["book"], r["keywords"], r["excludes"]) for r in items])

    rows = inventory["municipalities"]
    codes = {name["lg_code"][:5]: name["lg_code"] for name in names}
    measured_codes = [r["code5"] for r in rows]
    if len(set(measured_codes)) != len(rows):
        raise ValueError("catalog discovery has duplicate municipality codes")
    if unexpected := set(measured_codes) - codes.keys():
        raise ValueError(f"catalog discovery has unknown municipality codes: {sorted(unexpected)}")
    if any(r["items"] != sorted(set(r["items"])) or not set(r["items"]) <= set(range(1, 32)) for r in rows):
        raise ValueError("catalog discovery has invalid item numbers")
    con.execute("""CREATE TABLE catalog_item_discovery (
        local_government_code VARCHAR, item_numbers INTEGER[], measured_at VARCHAR
    )""")
    combined = {codes[r["code5"]]: (r["items"], inventory["measuredAt"]) for r in rows}
    combined.update(previous_discovery(con))
    datasets = previous_datasets(con)
    if os.environ.get("SYNC_MODE") == "refresh-discovery":
        sites_by_code = {row["code"]: row["sites"] for row in baseline["municipalities"]}
        candidates = [
            {"code": code, "sites": discovery.measurement_sites(sites_by_code.get(code, []), surveyed)}
            for code, _, _, surveyed, *_ in directory
        ]
        refreshed, refreshed_datasets = discovery.refresh(candidates, names, items)
        combined.update(refreshed)
        datasets.update(refreshed_datasets)
        targets = discovery.reading_order(registry.targets(), datasets.keys())
        datasets.update(discovery.own_catalogs(targets, set(refreshed_datasets)))
    code_set = set(codes.values())
    measured = [(code, numbers, date) for code, (numbers, date) in combined.items() if code in code_set]
    if measured:
        con.executemany("INSERT INTO catalog_item_discovery VALUES (?, ?, ?)", measured)
    con.execute("""CREATE TABLE catalog_datasets (
        local_government_code VARCHAR, title VARCHAR, page_url VARCHAR, formats VARCHAR[], modified VARCHAR,
        host VARCHAR
    )""")
    listed_datasets = [(code, *row) for code, rows in datasets.items() if code in code_set for row in rows]
    if listed_datasets:
        con.executemany("INSERT INTO catalog_datasets VALUES (?, ?, ?, ?, ?, ?)", listed_datasets)

    metadata = {key: baseline[key] for key in ("asOf", "sourcePageUrl", "sourceUrl", "survey")}
    metadata.update(
        checksGeneratedAt=checks_date or date.today().isoformat(),
        discoveryMeasuredAt=min((date for _, _, date in measured), default=inventory["measuredAt"]),
        discoveryMethod=inventory["method"],
    )
    con.execute("CREATE TABLE directory_metadata AS SELECT ?::JSON AS metadata", [
        json.dumps(metadata, ensure_ascii=False),
    ])
    for table in ("directory_reference", "catalog_items", "catalog_item_discovery", "catalog_datasets",
                  "directory_metadata"):
        con.execute(f"COPY {table} TO '{build}/{table}.parquet' (FORMAT parquet)")
