import duckdb
import pytest

from municipalities import registry
from scripts import build_theme
from scripts.build_theme import item_queries, verify_national_keys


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


def test_standard_theme_keys_legacy_and_updated_city_tables():
    item = next(item for item in registry.items() if item["id"] == "aed")
    with duckdb.connect() as con:
        con.execute("ATTACH ':memory:' AS legacy")
        con.execute("CREATE SCHEMA legacy.ods")
        con.execute("""
            CREATE TABLE legacy.ods.aed AS SELECT * FROM (VALUES
                ('1', 'Alpha', 'A', ['existing']), ('1', 'Beta', 'B', []),
                ('2', 'Gamma', 'C', []), (NULL, 'Delta', 'D', NULL)
            ) AS t("ID", "名称", "所在地_連結表記", "直した箇所")
        """)
        con.execute("ATTACH ':memory:' AS current")
        con.execute("CREATE SCHEMA current.ods")
        con.execute("""
            CREATE TABLE current.ods.aed AS
            SELECT '2' AS "ID", '041009:aed:id:2' AS national_key, []::VARCHAR[] AS corrections
        """)
        queries = item_queries(con, ["legacy", "current"], item, {"legacy": "011002", "current": "041009"})
        union = " UNION ALL BY NAME ".join(queries)
        verify_national_keys(con, union, item["id"])
        rows = con.execute(f'SELECT "ID", national_key, corrections FROM ({union}) ORDER BY national_key').fetchall()
        assert len(rows) == 5
        assert ("2", "011002:aed:id:2", []) in rows
        assert ("2", "041009:aed:id:2", []) in rows
        assert any(key.startswith("011002:aed:derived:") and fixes == ["existing", "national_key_duplicate_id"]
                   for _, key, fixes in rows)
        assert any(original is None and fixes == ["national_key_missing_id"] for original, _, fixes in rows)
        with pytest.raises(ValueError, match="2 blank national keys, 1 duplicate national keys"):
            verify_national_keys(con, "SELECT * FROM (VALUES (NULL), (''), ('x'), ('x')) AS t(national_key)", "aed")


@pytest.mark.parametrize("step", ["ATTACH", "COPY"])
def test_copy_city_reads_a_city_again_when_it_changes_while_read(tmp_path, monkeypatch, step):
    with duckdb.connect(tmp_path / "city.duckdb") as city:
        city.execute("CREATE SCHEMA ods")
        city.execute("CREATE TABLE ods.aed AS SELECT '1' AS \"ID\"")
        city.execute("CREATE TABLE ods.other AS SELECT 1 AS x")
    monkeypatch.setattr(build_theme, "CITY_CATALOG", str(tmp_path / "{dataset}.duckdb"))

    class Changing:
        """A connection whose first attach or copy meets a city pushed meanwhile."""
        def __init__(self, con):
            self.con, self.failed = con, False

        def execute(self, sql, *args):
            if sql.startswith(step) and "__published" in sql and not self.failed:
                self.failed = True
                raise duckdb.HTTPException('ETag on reading file "city/metadata.db" was initially "a"')
            return self.con.execute(sql, *args)

    with duckdb.connect() as con:
        assert build_theme.copy_city(Changing(con), "city", ("aed",), tmp_path)
        assert con.execute('SELECT "ID" FROM city.ods.aed').fetchall() == [("1",)]
        databases = {name for (name,) in con.execute("SELECT database_name FROM duckdb_databases()").fetchall()}
        assert "city__published" not in databases
        tables = {name for (name,) in con.execute(
            "SELECT table_name FROM duckdb_columns() WHERE database_name = 'city'").fetchall()}
        assert tables == {"aed"}
        assert not build_theme.copy_city(con, "missing", ("aed",), tmp_path)
