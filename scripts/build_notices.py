"""Build municipal_notices (notices/): tenders, proposals and subsidies on every prefecture's and municipality's website.

Run by shared/scripts/build-fdl.sh in notices/ (its main.py runs this).

A full crawl (the default):
1. Read the official sites of prefectures, municipalities, designated cities and Tokyo's special wards from
   the official_sites dataset (OFFICIAL_SITES changes where it is read, for a local trial)
2. Crawl them in parallel, one request every two seconds per website (municipalities/notices.py)
3. List the pages to watch (the list pages found, by municipality and kind) as sources

A watch (SYNC_MODE=watch), every week:
1. Read the published sources and notices (NOTICES_CATALOG changes where they are read)
2. Open only the list pages in sources and add the notices that were not collected before
A watch runs as a full crawl while no sources are published.

A rebuild (SYNC_MODE=rebuild, on a push) opens no website: it writes the published rows again with the models
of today. "rebuild <version> <version>..." also brings back the notices those earlier versions of
municipal_notices hold and the published one does not, and the list pages they were on, and moves
first_seen_at back to the first day a notice is in them.

A crawl and a watch keep the day a notice was first collected (first_seen_at) from the published table, and the
published notices they did not find, then write build/*.parquet and build the tables with dbt.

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
from municipalities import versions  # noqa: E402
from municipalities.notices import (  # noqa: E402
    CRAWL_COLUMNS, ISSUE_TYPES, NOTICE_COLUMNS, SOURCE_COLUMNS, Notice, Source, crawl, kind_of, sources, watch, with_known, write_tables,
)

BUILD = Path("build")
OFFICIAL_SITES = os.environ.get(
    "OFFICIAL_SITES", "ducklake:https://data.queria.io/datasets/queria/official_sites/metadata.db"
)
NOTICES_CATALOG = os.environ.get(
    "NOTICES_CATALOG", "ducklake:https://data.queria.io/datasets/queria/municipal_notices/metadata.db"
)
TYPES = ("prefecture", "municipality", "designated_city", "special_ward")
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


def published(table: str, columns: dict[str, str] | list[str], version: str | None = None) -> list[list]:
    """The rows of a published table, of an earlier version if given, in the order of columns, dates as text and nulls as "".

    A column the published table does not have yet is empty; no rows when the table is not published.
    A catalog that cannot be read stops the build: the rows it holds would be lost."""
    con = connect()
    if version:
        earlier = versions.version("municipal_notices", version)
        con.execute(f"ATTACH 'ducklake:{earlier.catalog}' AS municipal_notices "
                    f"(DATA_PATH '{earlier.data_path}', OVERRIDE_DATA_PATH true, READ_ONLY)")
    else:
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
    return [["" if v is None else v.isoformat() if isinstance(v, date) else v for v in r]
            for r in rows if not CODES or r[0] in CODES]


def still_collected(row: list) -> bool:
    """A published row the rules of today would collect as the same kind (a PDF's title was read from its text)."""
    columns = list(NOTICE_COLUMNS)
    kind, page_type, title = (row[columns.index(c)] for c in ("kind", "page_type", "title"))
    return page_type == "pdf" or kind_of(title)[0] == kind


def full(today: str) -> tuple[list[list], list[list], list[list], list[list]]:
    """Crawl every website. first_seen_at and found_at stay as published for what was already known.

    A published list page the crawl did not reach is kept with its notices (with_known)."""
    columns = list(NOTICE_COLUMNS)
    code, kind, url, page_url, seen_at, first = (
        columns.index(c) for c in ("lg_code", "kind", "url", "page_url", "crawled_at", "first_seen_at")
    )
    old_notices = published("notices", NOTICE_COLUMNS)
    for r in old_notices:
        r[first] = r[first] or r[seen_at]
    first_seen = {(r[kind], r[url]): r[first] for r in old_notices}
    listed: dict[tuple[str, str, str], list[list]] = {}
    for r in old_notices:
        listed.setdefault((r[code], r[kind], r[page_url]), []).append(r)
    old_pages: dict[str, list[list]] = {}
    for r in published("sources", SOURCE_COLUMNS):
        old_pages.setdefault(r[0], []).append(r)
    dates = {(r[1], r[2]): r[6:8] for rows in old_pages.values() for r in rows if r[2]}
    targets = sites()
    notices, crawls, issues, pages = [], [], [], []
    with ThreadPoolExecutor(30) as pool:
        for i, c in enumerate(pool.map(lambda s: crawl(*s), targets), 1):
            notices += [[*astuple(n), today, first_seen.get((n.kind, n.url), today)] for n in c.notices]
            issues += [[*astuple(i), today] for i in c.issues]
            found = sources(c.lg_code, c.notices, c.error)
            reached = {(s.kind, s.url) for s in found}
            for s in with_known(found, [Source(*r[:6]) for r in old_pages.get(c.lg_code, [])]):
                known = (s.kind, s.url) not in reached
                found_at, checked_at = dates.get((s.kind, s.url), [today, today])
                pages.append([*astuple(s), found_at if s.url else "", checked_at if known else today])
                if known:
                    got = {(n.kind, n.url) for n in c.notices}
                    notices += [r for r in listed.get((s.lg_code, s.kind, s.url), [])
                                if r[url] != s.url and (r[kind], r[url]) not in got]
            s = c.summary()
            crawls.append([s[k] for k in CRAWL_COLUMNS[:-1]] + [today])
            if i % 50 == 0:
                log.info("%d/%d municipalities", i, len(targets))
    log.info("%d notices from %d municipalities", len(notices), len(targets))
    # A published notice the crawl did not find stays, with the day it was last seen: the page limit
    # hides some from one crawl, and one taken off the website is still read with the next year's
    crawled = {r[code] for r in crawls}
    found = {(r[kind], r[url]) for r in notices}
    notices += [r for r in old_notices if r[code] in crawled and (r[kind], r[url]) not in found and still_collected(r)]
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


def restored(notices: list[list], earlier: list[list]) -> tuple[list[list], list[list]]:
    """notices with first_seen_at moved back to the first day in the earlier versions, and the rows of the
    earlier versions (the newest version first) that notices lacks, each notice once."""
    columns = list(NOTICE_COLUMNS)
    kind, url, seen_at, first = (columns.index(c) for c in ("kind", "url", "crawled_at", "first_seen_at"))
    days: dict[tuple[str, str], str] = {}
    for r in [*notices, *earlier]:
        day = r[first] or r[seen_at]
        days[r[kind], r[url]] = min(days.get((r[kind], r[url]), day), day)
    known = {(r[kind], r[url]) for r in notices}
    lost = {(r[kind], r[url]): r for r in reversed(earlier) if (r[kind], r[url]) not in known and still_collected(r)}
    dated = [[[*r[:first], days[r[kind], r[url]]] for r in rows] for rows in (notices, lost.values())]
    return dated[0], dated[1]


def with_restored(pages: list[list], rows: list[list]) -> list[list]:
    """The published sources and the list pages of the restored rows, dated the day they were last seen."""
    columns = list(NOTICE_COLUMNS)
    code, seen_at = columns.index("lg_code"), columns.index("crawled_at")
    by_code: dict[str, list[list]] = {}
    for r in rows:
        by_code.setdefault(r[code], []).append(r)
    out = [r for r in pages if r[0] not in by_code]
    for lg_code, group in by_code.items():
        current = [r for r in pages if r[0] == lg_code]
        days = {(r[1], r[2]): r[6:8] for r in current}
        day = max(r[seen_at] for r in group)
        lost = [s for s in sources(lg_code, [Notice(*r[:seen_at]) for r in group]) if s.url]
        out += [[*astuple(s), *days.get((s.kind, s.url), [day, day])]
                for s in with_known([Source(*r[:6]) for r in current], lost)]
    return out


def rebuild(ids: list[str]) -> tuple[list[list], list[list], list[list], list[list]]:
    """The published tables, with the notices only the earlier versions hold."""
    # A version ID starts with its time
    earlier = [r for v in sorted(ids, reverse=True)
               for r in published("notices", NOTICE_COLUMNS, v)]
    notices, rows = restored(published("notices", NOTICE_COLUMNS), earlier)
    log.info("%d published notices, %d brought back from %d earlier versions", len(notices), len(rows), len(ids))
    return (notices + rows, published("crawls", CRAWL_COLUMNS), published("issues", ISSUE_TYPES),
            with_restored(published("sources", SOURCE_COLUMNS), rows))


def main() -> None:
    BUILD.mkdir(exist_ok=True)
    today = date.today().isoformat()
    mode, *ids = os.environ.get("SYNC_MODE", "").split() or [""]
    if mode not in ("", "watch", "rebuild"):
        raise SystemExit(f"unknown SYNC_MODE: {mode}")
    pages = published("sources", SOURCE_COLUMNS) if mode == "watch" else []
    tables = rebuild(ids) if mode == "rebuild" else weekly(today, pages) if pages else full(today)
    write_tables(BUILD, *tables)
    result = dbtRunner().invoke(["build", "--profiles-dir", "."])
    if not result.success:
        raise SystemExit("dbt build failed")


if __name__ == "__main__":
    main()
