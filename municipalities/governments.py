"""The prefectures and municipalities of Japan, from the official_sites dataset.

names.csv only gives their dataset names, which never change once published.
"""

import logging
import os

import duckdb

from municipalities import registry

log = logging.getLogger(__name__)
OFFICIAL_SITES = os.environ.get(
    "OFFICIAL_SITES", "ducklake:https://data.queria.io/datasets/queria/official_sites/metadata.db"
)


def read() -> list[dict]:
    """lg_code, name, prefecture, dataset ("" when names.csv has none) and website_url (None when unknown)."""
    with duckdb.connect() as con:
        con.execute("INSTALL ducklake; LOAD ducklake; INSTALL httpfs; LOAD httpfs")
        con.execute(f"ATTACH '{OFFICIAL_SITES}' AS official_sites (READ_ONLY)")
        rows = con.execute("""
            SELECT local_government_code, name, prefecture, website_url
            FROM official_sites.websites.official_sites
            WHERE organization_type IN ('prefecture', 'designated_city', 'special_ward', 'municipality')
            ORDER BY local_government_code
        """).fetchall()
    return with_datasets(rows)


def with_datasets(rows: list[tuple]) -> list[dict]:
    datasets = {name["lg_code"]: name["dataset"] for name in registry.names()}
    for code, name, *_ in rows:
        if code not in datasets:
            log.warning("::warning::%s %s is not in names.csv: run scripts/names.py", code, name)
    return [
        {"lg_code": code, "name": name, "prefecture": prefecture, "dataset": datasets.get(code, ""), "website_url": url}
        for code, name, prefecture, url in rows
    ]
