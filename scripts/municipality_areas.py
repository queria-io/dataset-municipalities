"""Write items/municipality_areas.csv: the extent of each municipality, from the administrative boundaries
of the National Land Numerical Information in the nlftp dataset. Run it when municipalities merge.

    uv run python scripts/municipality_areas.py
"""

import csv
import sys
from pathlib import Path

import duckdb

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from municipalities import dms  # noqa: E402

CATALOG = "https://data.queria.io/datasets/queria/nlftp/"


def main() -> None:
    with duckdb.connect() as con:
        con.execute("INSTALL httpfs; LOAD httpfs; INSTALL ducklake; LOAD ducklake; INSTALL spatial; LOAD spatial")
        con.execute(f"ATTACH 'ducklake:{CATALOG}metadata.db' AS nlftp "
                    f"(READ_ONLY, DATA_PATH '{CATALOG}tables/', OVERRIDE_DATA_PATH true)")
        rows = con.execute("""
            SELECT city_code, floor(min(ST_YMin(geometry)) * 10000) / 10000, floor(min(ST_XMin(geometry)) * 10000) / 10000,
                   ceil(max(ST_YMax(geometry)) * 10000) / 10000, ceil(max(ST_XMax(geometry)) * 10000) / 10000
            FROM nlftp.boundary.municipalities_wards_merged GROUP BY city_code ORDER BY city_code""").fetchall()
    with dms.AREAS.open("w", encoding="utf-8", newline="") as f:
        writer = csv.writer(f, lineterminator="\n")
        writer.writerow(["code", "south", "west", "north", "east"])
        writer.writerows([code, *(f"{side:.4f}" for side in sides)] for code, *sides in rows)


if __name__ == "__main__":
    main()
