"""The date a catalog gives for a file registered in items.yml, which names the file without its date."""

import functools
import logging
import os
import re
from dataclasses import replace

import duckdb

from municipalities import catalog

log = logging.getLogger(__name__)

COVERAGE_CATALOG = os.environ.get(
    "COVERAGE_CATALOG", "ducklake:https://data.queria.io/datasets/queria/open_data_coverage/metadata.db"
)
DATAEYE_PAGE = re.compile(r"(https?://[^/]+)/datasets/(\d+)/?")


@functools.lru_cache(maxsize=1)
def listed(code: str) -> dict[str, str]:
    """The dates of the municipality's files by URL, from the published list of every catalog's files."""
    con = duckdb.connect()
    try:
        con.execute("INSTALL ducklake; LOAD ducklake; INSTALL httpfs; LOAD httpfs; INSTALL sqlite; LOAD sqlite")
        con.execute(f"ATTACH '{COVERAGE_CATALOG}' AS open_data_coverage (READ_ONLY)")
        return dict(con.execute(
            "SELECT url, max(modified) FROM open_data_coverage.coverage.catalog_files "
            "WHERE local_government_code = ? AND modified <> '' GROUP BY url", [code]
        ).fetchall())
    except duckdb.Error as e:
        log.warning("open_data_coverage not read (%s)", e)
        return {}


def on_page(source: catalog.Source) -> str:
    """The date on the file's dataset page, in the catalogs whose list has none of their files."""
    page = DATAEYE_PAGE.fullmatch(source.page_url)
    if not page or catalog.kind(page[1]) != "dataeye":
        return ""
    try:
        return catalog.dataeye_dataset(page[1], page[2]).modified
    except (OSError, TypeError) as e:  # refused, or a page without a dataset
        log.warning("%s: no date read (%s)", source.page_url, e)
        return ""


def enrich(code: str, source: catalog.Source) -> catalog.Source:
    if source.modified:
        return source
    return replace(source, modified=listed(code).get(source.url) or on_page(source))
