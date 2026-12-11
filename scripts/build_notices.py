"""Build municipal_notices (notices/): tenders, proposals and subsidies on every municipality's website.

Run by shared/scripts/build-fdl.sh in notices/ (its main.py runs this).

1. Read the official sites of municipalities, designated cities and Tokyo's special wards from
   the official_sites dataset (OFFICIAL_SITES changes where it is read, for a local trial)
2. Crawl them in parallel, one request every two seconds per website (municipalities/notices.py)
3. Write build/notice.parquet, build/crawl.parquet and build/issue.parquet, and build the tables with dbt

NOTICES_CODES (space separated lg_codes) limits the crawl, for a local trial.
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
from municipalities.notices import CRAWL_COLUMNS, NOTICE_COLUMNS, crawl, write_tables  # noqa: E402

BUILD = Path("build")
OFFICIAL_SITES = os.environ.get(
    "OFFICIAL_SITES", "ducklake:https://data.queria.io/datasets/queria/official_sites/metadata.db"
)
TYPES = ("municipality", "designated_city", "special_ward")


def sites() -> list[tuple[str, str]]:
    con = duckdb.connect()
    con.execute("INSTALL ducklake; LOAD ducklake; INSTALL httpfs; LOAD httpfs; INSTALL sqlite; LOAD sqlite")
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
    codes = os.environ.get("NOTICES_CODES", "").split()
    return [r for r in rows if not codes or r[0] in codes]


def main() -> None:
    BUILD.mkdir(exist_ok=True)
    targets = sites()
    today = date.today().isoformat()
    notices, crawls, issues = [], [], []
    with ThreadPoolExecutor(30) as pool:
        for i, c in enumerate(pool.map(lambda s: crawl(*s), targets), 1):
            notices += [[*astuple(n), today] for n in c.notices]
            issues += [[*astuple(i), today] for i in c.issues]
            s = c.summary()
            crawls.append([s[k] for k in CRAWL_COLUMNS[:-1]] + [today])
            if i % 50 == 0:
                log.info("%d/%d municipalities", i, len(targets))
    write_tables(BUILD, notices, crawls, issues)
    log.info("%d notices from %d municipalities", len(notices), len(targets))
    result = dbtRunner().invoke(["build", "--profiles-dir", "."])
    if not result.success:
        raise SystemExit("dbt build failed")


if __name__ == "__main__":
    main()
