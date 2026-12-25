"""Publish the catalogue directory and title inventory alongside the specification checks."""

import csv
import json
import logging
import os
from collections import defaultdict
from collections.abc import Iterable
from dataclasses import astuple, fields
from datetime import date
from pathlib import Path

import duckdb

from municipalities import discovery, item_files, registered_sites, registry, site_survey
from municipalities.catalog import HARP, SITE, Package, Resource
from municipalities.registered_sites import AgencyList, http_url
from municipalities.site_survey import Site

log = logging.getLogger(__name__)
ROOT = Path(__file__).resolve().parent.parent
REFERENCE = ROOT / "coverage" / "reference"
# When catalogs.csv was written
FIRST_SURVEY = "2026-12-08"
SITE_COLUMNS = [f.name for f in fields(Site)]


def first_survey() -> list[Site]:
    """The sites of catalogs.csv, where the monthly survey starts from."""
    with (ROOT / "catalogs.csv").open(encoding="utf-8", newline="") as source:
        rows = [row for row in csv.DictReader(source) if http_url(row["url"])]
    return [
        Site(row["lg_code"], row["url"], row["title"], None, row["via"], "no_response", FIRST_SURVEY, None, FIRST_SURVEY)
        if row["kind"] == "unreachable" else
        Site(row["lg_code"], row["url"], row["title"], row["kind"], row["via"], "open",
             FIRST_SURVEY, FIRST_SURVEY, FIRST_SURVEY)
        for row in rows
    ]


def previous_sites(con: duckdb.DuckDBPyConnection) -> list[Site]:
    """The sites of the published version, or of catalogs.csv before the first monthly survey,
    without those corrections.csv takes out."""
    names = ["local_government_code", *SITE_COLUMNS[1:]]
    columns = ", ".join(f"{name}::VARCHAR" if name.endswith("_on") else name for name in names)
    published = [Site(*row) for row in previous_rows(con, "publication_sites", columns)]
    withdrawn = registered_sites.withdrawn()
    return [row for row in published or first_survey() if (row.lg_code, row.url) not in withdrawn]


# coverage.registered_catalogs: the columns of the Digital Agency's list, and the keys of AgencyList.rows
AGENCY_COLUMNS = {
    "name": "name", "portal_page_url": "portalPageUrl", "sites": "sites", "api": "api", "license": "license",
    "first_registered_on": "firstRegisteredAt", "updated_on": "updatedAt", "categories": "categories",
}


def previous_list(con: duckdb.DuckDBPyConnection) -> AgencyList:
    """The list of the published version, or the one in the repository before the first monthly survey."""
    columns = ", ".join(f"{name}::VARCHAR" if name.endswith("_on") else name for name in AGENCY_COLUMNS)
    rows = previous_rows(con, "registered_catalogs", f"listed_as_of::VARCHAR, source_url, local_government_code, {columns}")
    if not rows:
        return registered_sites.first_list()
    as_of, url = rows[0][:2]
    return AgencyList(as_of, url, {code: dict(zip(AGENCY_COLUMNS.values(), row)) for _, _, code, *row in rows})


def current_list(previous: AgencyList) -> AgencyList:
    """The list downloaded now. The previous one stays when the Digital Agency's page or file cannot be read."""
    try:
        return registered_sites.download()
    except (OSError, ValueError, KeyError) as e:
        log.warning("::warning::the Digital Agency's list was not updated (%s: %s)", type(e).__name__, e)
        return previous


def write_list(con: duckdb.DuckDBPyConnection, agency: AgencyList) -> None:
    con.execute("""CREATE TABLE registered_catalogs (
        local_government_code VARCHAR, name VARCHAR, portal_page_url VARCHAR,
        sites STRUCT(url VARCHAR, name VARCHAR)[], api VARCHAR, license VARCHAR,
        first_registered_on DATE, updated_on DATE, categories VARCHAR[], listed_as_of DATE, source_url VARCHAR
    )""")
    con.executemany("INSERT INTO registered_catalogs VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", [
        (code, *(row[key] for key in AGENCY_COLUMNS.values()), agency.as_of, agency.url)
        for code, row in agency.rows.items()
    ])


def survey(names: list[dict], registered: dict[str, dict], previous: list[Site]) -> list[Site]:
    """The sites after checking the known ones and looking for new ones."""
    seeds: dict[str, dict[str, tuple[str, str]]] = {name["lg_code"]: {} for name in names}
    for row in previous:
        if row.lg_code in seeds:
            seeds[row.lg_code][row.url] = row.title, row.found_from
    for code, known in seeds.items():
        for site in registered.get(code, {}).get("sites", []):
            known.setdefault(site["url"], (site["name"], "list"))
    withdrawn = registered_sites.withdrawn()
    tops = {name["lg_code"]: name["website_url"] for name in names if name["website_url"]}
    found = site_survey.refresh(seeds, tops, previous, date.today().isoformat())
    return [row for row in found if (row.lg_code, row.url) not in withdrawn]


def directory_rows(names: list[dict], registered: dict[str, dict], surveyed: list[Site]):
    """A site is shown once it has opened, until its page or host is gone. A refusal or no answer
    can be on our side, so it does not take away a site that opened before."""
    by_code = defaultdict(list)
    for row in surveyed:
        by_code[row.lg_code].append(row)

    for name in names:
        code = name["lg_code"]
        original = registered.get(code, {})
        shown = [row for row in by_code[code] if row.last_opened_on and row.status != "not_found"]
        unreachable = {row.url for row in by_code[code]} - {row.url for row in shown}
        sites = {row.url: {"url": row.url, "name": row.title} for row in shown}
        for site in original.get("sites", []):
            if http_url(site["url"]) and site["url"] not in unreachable:
                sites.setdefault(site["url"], site)
        dead_site_count = original.get("deadSiteCount", 0) + len(unreachable)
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


# The tables of the datasets listed and of their files, both written by listed_rows
LISTED_COLUMNS = {
    "catalog_datasets": {
        "local_government_code": "VARCHAR", "title": "VARCHAR", "page_url": "VARCHAR", "formats": "VARCHAR[]",
        "modified": "VARCHAR", "host": "VARCHAR",
    },
    "catalog_files": {
        "local_government_code": "VARCHAR", "dataset_title": "VARCHAR", "dataset_page_url": "VARCHAR",
        "name": "VARCHAR", "url": "VARCHAR", "format": "VARCHAR", "modified": "VARCHAR",
        "license": "VARCHAR", "license_given_for": "VARCHAR", "host": "VARCHAR",
    },
}


def license_of(package: Package, resource: Resource) -> tuple[str | None, str | None]:
    """The license as the catalog writes it, and whether it is given for the file or the dataset."""
    for given_for, of in (("file", resource), ("dataset", package)):
        if text := of.license or next(iter(of.license_terms), ""):
            return text, given_for
    return None, None


def listed_rows(listed: discovery.Listed) -> dict[str, list[tuple]]:
    """The rows of the two tables of LISTED_COLUMNS."""
    return {
        "catalog_datasets": [
            (code, p.title, p.page_url, sorted({r.format for r in p.resources} - {""}), p.modified, host)
            for (code, host), packages in listed.items() for p in packages
        ],
        "catalog_files": [
            (code, p.title, p.page_url, r.name, r.url, r.format, r.modified, *license_of(p, r), host)
            for (code, host), packages in listed.items() for p in packages
            for r in {r.url: r for r in p.resources if http_url(r.url)}.values()
        ],
    }


def refresh_listed(
    names: list[dict], surveyed: list[Site], shared: discovery.Listed, publishers: dict[str, set[str]],
    previous: dict[str, list[tuple]],
) -> dict[str, list[tuple]]:
    """The rows of the two tables after reading every government's catalogs and open data pages.
    What could not be read now keeps its previous rows. The rest of the previous rows go: the
    dataset, its catalog or its registration is gone."""
    # A page of a shared catalogue is not read: the datasets come from the catalogue's API
    registered = [
        target for target in registry.targets()
        if target["portal"] and not (
            target["portal"].startswith((SITE, HARP)) and discovery.target_host(target) in publishers)
    ]
    in_shared = {code for code, _ in shared}
    targets = registered + discovery.own_sites(
        surveyed, {name["lg_code"]: name["website_url"] for name in names if name["website_url"]},
        in_shared | {target["lg_code"] for target in registered})
    pairs = {(target["lg_code"], discovery.target_host(target)) for target in targets}
    known = {row[0] for row in previous["catalog_datasets"]}
    listed = shared | discovery.own_catalogs(discovery.reading_order(
        [t for t in targets if (t["lg_code"], discovery.target_host(t)) not in shared], known))
    unread = {host for host, codes in publishers.items() if not codes}

    def kept(row: tuple) -> bool:
        pair = row[0], row[-1]
        return pair not in listed and (pair in pairs or pair[1] in unread)

    return {
        table: [row for row in previous[table] if kept(row)] + rows for table, rows in listed_rows(listed).items()
    }


def write_rows(con: duckdb.DuckDBPyConnection, build: Path, table: str, columns: dict[str, str],
               rows: Iterable[tuple]) -> None:
    """Create a table with the rows, through a file: inserting a hundred thousand one by one takes minutes."""
    lines = build / f"{table}.jsonl"
    with lines.open("w", encoding="utf-8") as out:
        out.writelines(json.dumps(dict(zip(columns, row)), ensure_ascii=False) + "\n" for row in rows)
    con.execute(f"CREATE TABLE {table} AS SELECT * FROM read_json(?, columns = ?, format = 'newline_delimited')",
                [str(lines), columns])
    lines.unlink()


def copy_directory(
    con: duckdb.DuckDBPyConnection, build: Path, names: list[dict], *, checks_date: str | None = None,
) -> None:
    refresh = os.environ.get("SYNC_MODE") == "refresh-discovery"
    agency = previous_list(con)
    if refresh:
        agency = current_list(agency)
    write_list(con, agency)
    baseline = registered_sites.baseline(agency)
    inventory = json.loads((REFERENCE / "catalog-discovery.json").read_text(encoding="utf-8"))
    registered = baseline["municipalities"]
    surveyed = previous_sites(con)
    if refresh:
        surveyed = survey(names, registered, surveyed)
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
    directory = list(directory_rows(names, registered, surveyed))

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
    if any(r["items"] != sorted(set(r["items"])) or not set(r["items"]) <= set(range(1, 32)) for r in rows):
        raise ValueError("catalog discovery has invalid item numbers")
    con.execute("""CREATE TABLE catalog_item_discovery (
        local_government_code VARCHAR, item_numbers INTEGER[], measured_at VARCHAR
    )""")
    combined = {codes[r["code5"]]: (r["items"], inventory["measuredAt"]) for r in rows if r["code5"] in codes}
    combined.update(previous_discovery(con))
    listed = {table: previous_rows(con, table, ", ".join(columns)) for table, columns in LISTED_COLUMNS.items()}
    if refresh:
        candidates = [
            {"code": code, "sites": discovery.measurement_sites(registered.get(code, {}).get("sites", []), sites)}
            for code, _, _, sites, *_ in directory
        ]
        refreshed, shared, publishers = discovery.refresh(candidates, names, items)
        surveyed += site_survey.newly_listed(publishers, candidates, date.today().isoformat())
        combined.update(refreshed)
        listed = refresh_listed(names, surveyed, shared, publishers, listed)
    code_set = set(codes.values())
    measured = [(code, numbers, date) for code, (numbers, date) in combined.items() if code in code_set]
    if measured:
        con.executemany("INSERT INTO catalog_item_discovery VALUES (?, ?, ?)", measured)
    listed = {table: [row for row in rows if row[0] in code_set] for table, rows in listed.items()}
    for table, columns in LISTED_COLUMNS.items():
        write_rows(con, build, table, columns, listed[table])
    write_rows(con, build, "item_files", item_files.COLUMNS, item_files.rows(
        listed["catalog_datasets"], listed["catalog_files"], registry.items(catalog_only=True),
        item_files.catalog_hosts((row.url, row.kind) for row in surveyed)))

    con.executemany("INSERT INTO directory_reference VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    list(directory_rows(names, registered, surveyed)))
    con.execute("""CREATE TABLE publication_sites (
        local_government_code VARCHAR, url VARCHAR, title VARCHAR, kind VARCHAR, found_from VARCHAR,
        status VARCHAR, first_found_on DATE, last_opened_on DATE, last_checked_on DATE
    )""")
    con.executemany("INSERT INTO publication_sites VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)", list(map(astuple, surveyed)))

    metadata = {key: baseline[key] for key in ("asOf", "sourcePageUrl", "sourceUrl", "survey")}
    metadata.update(
        checksGeneratedAt=checks_date or date.today().isoformat(),
        discoveryMeasuredAt=min((date for _, _, date in measured), default=inventory["measuredAt"]),
        discoveryMethod=inventory["method"],
    )
    con.execute("CREATE TABLE directory_metadata AS SELECT ?::JSON AS metadata", [
        json.dumps(metadata, ensure_ascii=False),
    ])
    for table in ("directory_reference", "catalog_items", "catalog_item_discovery", *LISTED_COLUMNS, "item_files",
                  "directory_metadata", "publication_sites", "registered_catalogs"):
        con.execute(f"COPY {table} TO '{build}/{table}.parquet' (FORMAT parquet)")
