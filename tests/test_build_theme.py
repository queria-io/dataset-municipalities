import duckdb

from scripts.build_theme import cities_with_item


def test_theme_reads_cities_with_its_table_only():
    with duckdb.connect() as con:
        con.execute("ATTACH ':memory:' AS legacy")
        con.execute("CREATE TABLE legacy.main.chiban (parcel_id VARCHAR)")
        con.execute("ATTACH ':memory:' AS another_item")
        con.execute("CREATE SCHEMA another_item.ods")
        con.execute("CREATE TABLE another_item.ods.aed (facility_id VARCHAR)")
        con.execute("ATTACH ':memory:' AS ready_city")
        con.execute("CREATE SCHEMA ready_city.ods")
        con.execute("CREATE TABLE ready_city.ods.chiban (parcel_id VARCHAR)")
        assert cities_with_item(con, ["legacy", "another_item", "ready_city"], "chiban") == ["ready_city"]
