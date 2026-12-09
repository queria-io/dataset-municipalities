"""On the domestic Mac, publish Nakano before rebuilding the national residence theme.

Run from the repository root with uv run python scripts/refresh_nakano_address.py.
Both publishes use the standard Apply and the Mac's existing FDL credential helper.
"""

import argparse
import json
import os
import subprocess

import duckdb

from build_theme import PUBLIC_DATASETS, ROOT, attach_version, public_source

CITY = "tokyo_nakano"
THEME = "municipal_residential_address"


def build(directory: str, dataset: str, pins: dict[str, str] | None = None) -> None:
    env = os.environ | {"FDL_REMOTE": f"{PUBLIC_DATASETS}/{dataset}/"}
    if pins is not None:
        env["CITY_VERSION_PINS"] = json.dumps(pins)
    subprocess.run(
        ["../../shared/scripts/build-fdl.sh"], cwd=ROOT / directory / dataset, env=env, check=True
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--from-city-version", help="Resume with this already published version of Nakano")
    args = parser.parse_args()
    if os.environ.get("GITHUB_ACTIONS") == "true":
        raise SystemExit("Nakano and the national residence theme build on the domestic Mac")

    if args.from_city_version is None:
        build("cities", CITY)
    city_version, city_catalog, city_path = public_source(CITY, args.from_city_version)
    with duckdb.connect() as con:
        for extension in ("httpfs", "sqlite", "ducklake"):
            con.execute(f"LOAD {extension}")
        attach_version(con, "city", city_catalog, city_path)
        for table in ("address_point", "frontage_point", "street_block", "source_file"):
            count, = con.execute(f"SELECT count(*) FROM city.residential.{table}").fetchone()
            if not count:
                raise ValueError(f"{CITY} {city_version}: residential.{table} is empty")
            print(f"{CITY} {city_version}: residential.{table} {count} rows", flush=True)

        build("themes", THEME, {CITY: city_version})
        theme_version, theme_catalog, theme_path = public_source(THEME, None)
        attach_version(con, "national", theme_catalog, theme_path)
        city_count, = con.execute("SELECT count(*) FROM city.ods.residential_address").fetchone()
        national_count, matching_count, source_date = con.execute(
            """SELECT count(*), count(*) FILTER (WHERE source_version = ?), min(source_date)
               FROM national.main.residential_address WHERE source_dataset = ?""",
            [city_version, CITY],
        ).fetchone()
        if not city_count or (national_count, matching_count) != (city_count, city_count):
            raise ValueError(f"{THEME} {theme_version}: incomplete rows from {CITY} {city_version}")
        difference = con.execute(
            """SELECT * FROM city.ods.residential_address
               EXCEPT ALL
               SELECT * EXCLUDE (source_dataset, source_version)
               FROM national.main.residential_address WHERE source_dataset = ?
               LIMIT 1""",
            [CITY],
        ).fetchone()
        if difference is not None:
            raise ValueError(f"{THEME} {theme_version}: rows differ from {CITY} {city_version}")
        print(f"{THEME} {theme_version}: {city_count} rows from {CITY} {city_version} ({source_date})")


if __name__ == "__main__":
    main()
