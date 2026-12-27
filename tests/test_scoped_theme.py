import duckdb
import pytest

from scripts import build_theme

ITEM = {"id": "town_population", "table": "town_population", "sources": [{"lg_code": "082201"}, {"lg_code": "012025"}]}
TARGETS = [{"lg_code": "082201", "dataset": "tsukuba"}, {"lg_code": "012025", "dataset": "hakodate"}]


@pytest.fixture
def con(monkeypatch):
    con = duckdb.connect()

    def attach(con, dataset):
        con.execute(f"ATTACH ':memory:' AS {dataset}")
        con.execute(f"CREATE SCHEMA {dataset}.ods")
        return True

    monkeypatch.setattr(build_theme, "attach", attach)
    return con


def publish(con, monkeypatch, dataset, code, population):
    attach = build_theme.attach

    def with_table(con, name):
        attach(con, name)
        if name == dataset:
            con.execute(f"CREATE TABLE {name}.ods.town_population AS SELECT ? AS local_government_code, "
                        "DATE '2026-04-01' AS reference_date, ? AS population, 1 AS households, 'https://a.example' AS source_url",
                        [code, population])
        return True

    monkeypatch.setattr(build_theme, "attach", with_table)


def test_a_registered_municipality_without_the_table_is_left_out(con, monkeypatch):
    publish(con, monkeypatch, "tsukuba", "082201", 10)
    assert build_theme.scoped_queries(con, ITEM, TARGETS) == ["SELECT * FROM tsukuba.ods.town_population"]


def test_an_incomplete_snapshot_is_refused(con, monkeypatch):
    publish(con, monkeypatch, "tsukuba", "082201", None)
    with pytest.raises(ValueError, match="tsukuba"):
        build_theme.scoped_queries(con, ITEM, TARGETS)


def test_no_published_table_is_refused(con):
    with pytest.raises(ValueError, match="no publisher"):
        build_theme.scoped_queries(con, ITEM, TARGETS)


def test_a_municipality_registered_with_two_files_is_read_once(con, monkeypatch):
    publish(con, monkeypatch, "tsukuba", "082201", 10)
    item = ITEM | {"sources": [{"lg_code": "082201"}, {"lg_code": "082201"}]}
    assert build_theme.scoped_queries(con, item, TARGETS) == ["SELECT * FROM tsukuba.ods.town_population"]


def test_the_item_of_a_national_dataset_is_found_past_one_without_a_dataset():
    # land_number_crosswalk is only in the municipalities' datasets
    assert build_theme.theme_item("municipal_roadside_land_value")["id"] == "roadside_land_value"
