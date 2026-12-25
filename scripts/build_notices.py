"""Build municipal_notices (notices/): tenders, proposals and subsidies on every municipality's website.

Run by shared/scripts/build-fdl.sh in notices/ (its main.py runs this).

A full crawl (the default):
1. Read the official sites of municipalities, designated cities and Tokyo's special wards from
   the official_sites dataset (OFFICIAL_SITES changes where it is read, for a local trial)
2. Crawl them in parallel, one request every two seconds per website (municipalities/notices.py)
3. List the pages to watch (the list pages found, by municipality and kind) as sources

A watch (SYNC_MODE=watch), every week:
1. Read the published sources and notices (NOTICES_CATALOG changes where they are read)
2. Open only the list pages in sources and add the notices that were not collected before
A watch runs as a full crawl while no sources are published.

Both keep the day a notice was first collected (first_seen_at) from the published table, then
write build/*.parquet and build the tables with dbt.

NOTICES_CODES (space separated local government codes) limits the run, for a local trial.
"""

import logging
import os
import sys
from concurrent.futures import ThreadPoolExecutor
from dataclasses import astuple
from datetime import date
from pathlib import Path

import duckdb
from dbt.cli.main import dbtRunner

logging.basicConfig(level=logging.INFO, format="%(message)s", force=True)
log = logging.getLogger(__name__)

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from municipalities.notices import (  # noqa: E402
    CRAWL_COLUMNS, ISSUE_TYPES, NOTICE_COLUMNS, SOURCE_COLUMNS, Source, crawl, sources, watch, write_tables,
)

BUILD = Path("build")
OFFICIAL_SITES = os.environ.get(
    "OFFICIAL_SITES", "ducklake:https://data.queria.io/datasets/queria/official_sites/metadata.db"
)
NOTICES_CATALOG = os.environ.get(
    "NOTICES_CATALOG", "ducklake:https://data.queria.io/datasets/queria/municipal_notices/metadata.db"
)
TYPES = ("municipality", "designated_city", "special_ward")
CODES = os.environ.get("NOTICES_CODES", "").split()


def connect() -> duckdb.DuckDBPyConnection:
    con = duckdb.connect()
    con.execute("INSTALL ducklake; LOAD ducklake; INSTALL httpfs; LOAD httpfs; INSTALL sqlite; LOAD sqlite")
    return con


def sites() -> list[tuple[str, str]]:
    con = connect()
    con.execute(f"ATTACH '{OFFICIAL_SITES}' AS official_sites (READ_ONLY)")
    try:
        rows = con.execute(
            "SELECT local_government_code, website_url FROM official_sites.websites.official_sites "
            f"WHERE organization_type IN {TYPES} AND local_government_code IS NOT NULL "
            "AND website_url IS NOT NULL ORDER BY local_government_code"
        ).fetchall()
    except duckdb.CatalogException:
        if "OFFICIAL_SITES" not in os.environ:
            raise
        # Local trials can still point to snapshots built with the previous schema.
        rows = con.execute(
            "SELECT lg_code, url FROM official_sites.main.official_site "
            f"WHERE organization_type IN {TYPES} AND url IS NOT NULL ORDER BY lg_code"
        ).fetchall()
    return [r for r in rows if not CODES or r[0] in CODES]


def published(table: str, columns: dict[str, str] | list[str]) -> list[list]:
    """The rows of a published table in the order of columns, dates as text and nulls as "".

    A column the published table does not have yet is empty; no rows when the table is not published."""
    con = connect()
    try:
        con.execute(f"ATTACH '{NOTICES_CATALOG}' AS municipal_notices (READ_ONLY)")
        names = {r[0] for r in con.execute(
            "SELECT column_name FROM duckdb_columns() WHERE database_name = 'municipal_notices' "
            "AND schema_name = 'notices' AND table_name = ?", [table]).fetchall()}
        if not names:
            return []
        select = ", ".join(
            "local_government_code" if c == "lg_code" else c if c in names else f"NULL AS {c}" for c in columns
        )
        rows = con.execute(f"SELECT {select} FROM municipal_notices.notices.{table}").fetchall()
    except duckdb.Error as e:
        log.warning("municipal_notices.%s not read (%s)", table, e)
        return []
    return [["" if v is None else v.isoformat() if isinstance(v, date) else v for v in r]
            for r in rows if not CODES or r[0] in CODES]


def by_municipality(rows: list[list]) -> dict[str, list[list]]:
    """Rows by the local government code in their first column."""
    grouped: dict[str, list[list]] = {}
    for r in rows:
        grouped.setdefault(r[0], []).append(r)
    return grouped


def full(today: str) -> tuple[list[list], list[list], list[list], list[list]]:
    """Crawl every website. first_seen_at and found_at stay as published for what was already known.

    A municipality whose crawl found no notice (the site did not open, or answered with another
    page) keeps its published notices and sources; its row in crawls says what happened."""
    columns = list(NOTICE_COLUMNS)
    kind, url, seen_at, first = (columns.index(c) for c in ("kind", "url", "crawled_at", "first_seen_at"))
    known, watched = published("notices", NOTICE_COLUMNS), published("sources", SOURCE_COLUMNS)
    first_seen = {(r[kind], r[url]): r[first] or r[seen_at] for r in known}
    found_at = {(r[1], r[2]): r[6] for r in watched if r[2]}
    known_of, watched_of = by_municipality(known), by_municipality(watched)
    targets = sites()
    notices, crawls, issues, pages = [], [], [], []
    with ThreadPoolExecutor(30) as pool:
        for i, c in enumerate(pool.map(lambda s: crawl(*s), targets), 1):
            kept = [] if c.notices else known_of.get(c.lg_code, [])
            notices += [[*r[:first], r[first] or r[seen_at]] for r in kept]
            notices += [[*astuple(n), today, first_seen.get((n.kind, n.url), today)] for n in c.notices]
            issues += [[*astuple(i), today] for i in c.issues]
            pages += kept and watched_of.get(c.lg_code) or [
                [*astuple(s), found_at.get((s.kind, s.url), today) if s.url else "", today]
                for s in sources(c.lg_code, c.notices, c.error)
            ]
            s = c.summary()
            crawls.append([s[k] for k in CRAWL_COLUMNS[:-1]] + [today])
            if i % 50 == 0:
                log.info("%d/%d municipalities", i, len(targets))
    log.info("%d notices from %d municipalities", len(notices), len(targets))
    return notices, crawls, issues, pages


def weekly(today: str, pages: list[list]) -> tuple[list[list], list[list], list[list], list[list]]:
    """Open the published list pages again. Everything published is kept; a notice seen again
    gets today as crawled_at, a new one is added with today as first_seen_at."""
    columns = list(NOTICE_COLUMNS)
    kind, url, seen_at = (columns.index(c) for c in ("kind", "url", "crawled_at"))
    notices = {(r[kind], r[url]): r for r in published("notices", NOTICE_COLUMNS)}
    for r in notices.values():
        r[-1] = r[-1] or r[seen_at]
    issues = published("issues", ISSUE_TYPES)
    watched: dict[str, list[Source]] = {}
    for r in pages:
        if r[2]:
            watched.setdefault(r[0], []).append(Source(*r[:6]))
    found_at = {(r[0], r[1], r[2]): r[6] for r in pages}
    known = set(notices)
    checked, added = [r for r in pages if not r[2]], 0
    with ThreadPoolExecutor(30) as pool:
        for i, w in enumerate(pool.map(lambda item: watch(item[0], item[1], known), watched.items()), 1):
            for n in w.seen:
                if (n.kind, n.url) in notices:
                    notices[n.kind, n.url][seen_at] = today
            for n in w.new:
                notices[n.kind, n.url] = [*astuple(n), today, today]
            added += len(w.new)
            issues += [[*astuple(i), today] for i in w.issues]
            checked += [[*astuple(s), found_at[s.lg_code, s.kind, s.url], today] for s in w.sources]
            if i % 50 == 0:
                log.info("%d/%d municipalities", i, len(watched))
    log.info("%d new notices on %d list pages", added, sum(len(v) for v in watched.values()))
    unique_issues = list({tuple(r[:4]): r for r in reversed(issues)}.values())
    return list(notices.values()), published("crawls", CRAWL_COLUMNS), unique_issues, checked


def main() -> None:
    BUILD.mkdir(exist_ok=True)
    today = date.today().isoformat()
    pages = published("sources", SOURCE_COLUMNS) if os.environ.get("SYNC_MODE") == "watch" else []
    tables = weekly(today, pages) if pages else full(today)
    write_tables(BUILD, *tables)
    result = dbtRunner().invoke(["build", "--profiles-dir", "."])
    if not result.success:
        raise SystemExit("dbt build failed")


if __name__ == "__main__":
    main()
