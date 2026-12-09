import csv

import duckdb
import pytest

from scripts.build_theme import ROOT, registered_union


def test_registered_theme_reads_two_cities_at_their_published_versions(tmp_path):
    city_versions = {"city_a": ("131148", "a1"), "city_b": ("132012", "b2")}
    columns_with_sample = {"local_government_code": "?", "frontage_hull_crs": "'EPSG:6677'"}
    with (ROOT / "items/residential_address.columns.csv").open() as schema:
        columns = [column["name"] for column in csv.DictReader(schema)
                   if column["name"] not in {"source_dataset", "source_version"}]
    values = ", ".join(f"{columns_with_sample.get(name, 'NULL::VARCHAR')} AS {name}" for name in columns)
    targets = []
    for dataset, (code, _) in city_versions.items():
        targets.append({"lg_code": code, "dataset": dataset})
        with duckdb.connect(str(tmp_path / f"{dataset}.duckdb")) as city:
            city.execute("CREATE SCHEMA ods")
            city.execute(f"CREATE TABLE ods.residential_address AS SELECT {values}", [code])

    def resolve(dataset, pin):
        _, version = city_versions[dataset]
        if pin is not None and pin != version:
            raise ValueError("published version did not match the pin")
        return version, str(tmp_path / f"{dataset}.duckdb"), ""

    item = {"id": "residential_address", "city_codes": ["132012", "131148"]}
    with duckdb.connect() as theme:
        query = registered_union(theme, item, targets, {"city_a": "a1"}, resolve)
        assert theme.execute(
            f"SELECT local_government_code, source_dataset, source_version FROM ({query}) ORDER BY 1"
        ).fetchall() == [
            ("131148", "city_a", "a1"), ("132012", "city_b", "b2")
        ]

    with duckdb.connect() as theme, pytest.raises(ValueError, match="did not match the pin"):
        registered_union(theme, item, targets, {"city_a": "a0"}, resolve)

    with duckdb.connect(str(tmp_path / "city_b.duckdb")) as city:
        city.execute("UPDATE ods.residential_address SET frontage_hull_crs = 'EPSG:6668'")
    with duckdb.connect() as theme, pytest.raises(ValueError, match="projected coordinates in metres"):
        registered_union(theme, item, targets, {}, resolve)

    with duckdb.connect(str(tmp_path / "city_b.duckdb")) as city:
        city.execute("DELETE FROM ods.residential_address")
    with duckdb.connect() as theme, pytest.raises(ValueError, match="expected nonempty"):
        registered_union(theme, item, targets, {}, resolve)
