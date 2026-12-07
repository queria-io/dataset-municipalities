"""Build one theme dataset (themes/<dataset>): an item's rows of every municipality.

Run by shared/scripts/build-fdl.sh in themes/<dataset>. Reads each municipality's
dataset (cities/<dataset>) from data.queria.io, or from CITY_CATALOG
({dataset} becomes the dataset's name) when trying it locally.
"""

import logging
import os
import sys
from pathlib import Path

import duckdb
import yaml
from dbt.cli.main import dbtRunner

logging.basicConfig(level=logging.INFO, format="%(message)s", force=True)
log = logging.getLogger(__name__)

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from municipalities import registry  # noqa: E402

BUILD = Path("build")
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


def main() -> None:
    theme = Path.cwd().name
    item = next(i for i in yaml.safe_load((ROOT / "items/items.yml").read_text()) if i["dataset"] == theme)
    BUILD.mkdir(exist_ok=True)
    con = duckdb.connect()
    con.execute("INSTALL ducklake; LOAD ducklake; INSTALL httpfs; LOAD httpfs; INSTALL sqlite; LOAD sqlite")
    cities = [m["dataset"] for m in registry.targets() if attach(con, m["dataset"])]
    union = " UNION ALL BY NAME ".join(f"SELECT * FROM {d}.ods.{item['id']}" for d in cities)
    con.execute(f"COPY ({union}) TO '{BUILD}/{item['id']}.parquet' (FORMAT parquet)")
    log.info("%s: %d cities", item["id"], len(cities))
    result = dbtRunner().invoke(["build", "--profiles-dir", "."])
    if not result.success:
        raise SystemExit("dbt build failed")


if __name__ == "__main__":
    main()
