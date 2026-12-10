import duckdb

from scripts.build_theme import item_queries


def test_theme_reads_new_and_legacy_parcel_tables_once():
    with duckdb.connect() as con:
        con.execute("ATTACH ':memory:' AS unrelated")
        con.execute("CREATE TABLE unrelated.main.chiban (parcel_id VARCHAR)")
        con.execute("ATTACH ':memory:' AS legacy")
        con.execute("CREATE SCHEMA legacy.ods")
        con.execute("""
            CREATE TABLE legacy.ods.chiban AS
            SELECT 'old' AS parcel_id, 'old URL' AS "出典URL", ['old correction'] AS "直した箇所"
        """)
        con.execute("ATTACH ':memory:' AS current")
        con.execute("CREATE SCHEMA current.ods")
        con.execute("""
            CREATE TABLE current.ods.parcel_numbers AS
            SELECT 'new' AS parcel_id, 'new URL' AS source_url, ['new correction'] AS corrections
        """)
        con.execute("CREATE TABLE current.ods.chiban AS SELECT * FROM legacy.ods.chiban")

        item = {"id": "chiban", "table": "parcel_numbers"}
        queries = item_queries(con, ["unrelated", "legacy", "current"], item)
        result = con.execute(" UNION ALL BY NAME ".join(queries) + " ORDER BY parcel_id")
        assert [column[0] for column in result.description] == ["parcel_id", "source_url", "corrections"]
        assert result.fetchall() == [
            ("new", "new URL", ["new correction"]),
            ("old", "old URL", ["old correction"]),
        ]
