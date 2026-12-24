import runpy
from datetime import date
from pathlib import Path
from zoneinfo import ZoneInfo

import duckdb
import pytest


def test_coverage_reads_checks_with_old_and_new_codes(tmp_path, monkeypatch):
    script = Path(__file__).resolve().parents[1] / "coverage" / "main.py"
    copy_cities = runpy.run_path(str(script))["copy_cities"]
    build = tmp_path / "build"
    build.mkdir()
    monkeypatch.setitem(copy_cities.__globals__, "CITY_CATALOG", str(tmp_path / "{dataset}.duckdb"))
    monkeypatch.setitem(copy_cities.__globals__, "BUILD", build)
    monkeypatch.setattr(
        copy_cities.__globals__["registry"], "targets", lambda: [
            {"lg_code": "112011", "dataset": "legacy"}, {"lg_code": "102016", "dataset": "current"},
            {"lg_code": "012033", "dataset": "unbuilt"},
            {"lg_code": "999999", "dataset": "merged_into_another"},
        ]
    )
    days = {"legacy": date(2026, 12, 2), "current": date(2026, 12, 23)}
    monkeypatch.setitem(copy_cities.__globals__, "built_on", lambda _, dataset: days[dataset])
    tables = ("coverage", "issue", "source")
    for dataset, name, code in (
        ("legacy", "lg_code", "112011"),
        ("current", "local_government_code", "102016"),
    ):
        with duckdb.connect(tmp_path / f"{dataset}.duckdb") as city:
            city.execute("CREATE SCHEMA checks")
            for table in tables:
                city.execute(f"CREATE TABLE checks.{table} AS SELECT ? AS {name}", [code])

    with duckdb.connect() as con:
        copy_cities(con, ["112011", "102016", "012033"])
        # Each city is copied and its published catalog detached at once
        attached = {name for (name,) in con.execute("SELECT database_name FROM duckdb_databases()").fetchall()}
        assert not attached & {"legacy", "current"}
        for table in tables:
            result = con.execute(
                "SELECT * FROM read_parquet(?) ORDER BY local_government_code",
                [str(build / f"checks_{table}.parquet")],
            )
            assert [column[0] for column in result.description] == ["local_government_code"]
            assert result.fetchall() == [("102016",), ("112011",)]
        assert con.execute(
            "SELECT * FROM read_parquet(?) ORDER BY ALL", [str(build / "checks_checked_on.parquet")],
        ).fetchall() == [("102016", date(2026, 12, 23)), ("112011", date(2026, 12, 2))]


def test_the_day_a_city_was_built_is_in_japan_time(tmp_path):
    script = Path(__file__).resolve().parents[1] / "coverage" / "main.py"
    built_on = runpy.run_path(str(script))["built_on"]
    with duckdb.connect() as con:
        con.execute("INSTALL ducklake; LOAD ducklake")
        con.execute(f"ATTACH 'ducklake:{tmp_path / 'city.db'}' AS city (DATA_PATH '{tmp_path}')")
        con.execute("CREATE TABLE city.t AS SELECT 1 AS a")
        latest = con.execute("SELECT max(snapshot_time) FROM ducklake_snapshots('city')").fetchone()[0]
        assert built_on(con, "city") == latest.astimezone(ZoneInfo("Asia/Tokyo")).date()


@pytest.mark.parametrize("legacy", [False, True])
def test_reuse_published_checks_keeps_the_checked_pairs(tmp_path, monkeypatch, legacy):
    script = Path(__file__).resolve().parents[1] / "coverage" / "main.py"
    export = runpy.run_path(str(script))["export_published_checks"]
    monkeypatch.setitem(export.__globals__, "BUILD", tmp_path)
    if legacy:
        monkeypatch.setitem(export.__globals__, "previous_checks_date", lambda _: "2026-12-08")

    schema = "main" if legacy else "coverage"
    suffix = "" if legacy else "s"
    code = "lg_code" if legacy else "local_government_code"
    with duckdb.connect() as con:
        con.execute("ATTACH ':memory:' AS prior_checks")
        con.execute("CREATE SCHEMA IF NOT EXISTS prior_checks.coverage")
        con.execute(f"""
            CREATE TABLE prior_checks.{schema}.source{suffix} AS
                SELECT '112011' AS {code}, 'aed' AS item, 'AED' AS title, 'aed.csv' AS file_name,
                       'https://example.com/aed.csv' AS url, 'https://example.com/' AS page_url,
                       'CSV' AS format, NULL::VARCHAR AS license, DATE '2026-12-01' AS modified
        """)
        con.execute(f"""
            CREATE TABLE prior_checks.{schema}.issue{suffix} AS
                SELECT {code}, item, 'missing_column' AS label, 'code' AS column_name,
                       1 AS count, 'column missing' AS message, false AS fixed
                FROM prior_checks.{schema}.source{suffix}
        """)
        coverages = "coverage" if legacy else "coverages"
        con.execute(f"""
            CREATE TABLE prior_checks.{schema}.{coverages} AS
                SELECT code AS {code}, item, stage, checked, false AS stale, 'test' AS name,
                       NULL::VARCHAR AS url, NULL::DATE AS modified, 0 AS rows
                FROM (VALUES ('112011', 'aed', 1, true), ('112011', 'new', 0, false),
                             ('102016', 'aed', 0, false)) AS t(code, item, stage, checked)
        """)
        if legacy:
            con.execute("ALTER TABLE prior_checks.main.coverage DROP COLUMN checked")
        else:
            con.execute("""
                CREATE TABLE prior_checks.coverage.web_snapshot AS
                    SELECT '{"metadata":{"checksGeneratedAt":"2026-12-08"}}' AS snapshot
            """)
            con.execute("""
                CREATE TABLE prior_checks.coverage.municipalities AS
                    SELECT * FROM (VALUES ('112011', DATE '2026-12-02'), ('102016', NULL))
                        AS t(local_government_code, checked_on)
            """)
        assert export(con) == "2026-12-08"
        rows = con.execute(
            "SELECT * FROM read_parquet(?)", [str(tmp_path / "checks_coverage.parquet")],
        )
        assert [column[0] for column in rows.description] == [
            "local_government_code", "item", "stage", "stale", "url", "modified", "rows",
        ]
        assert rows.fetchall() == [("112011", "aed", 1, False, None, None, 0)]
        assert con.execute(
            "SELECT * FROM read_parquet(?)", [str(tmp_path / "checks_checked_on.parquet")],
        ).fetchall() == ([] if legacy else [("112011", date(2026, 12, 2))])
        for table in ("issue", "source"):
            assert con.execute(
                "SELECT local_government_code, item FROM read_parquet(?)",
                [str(tmp_path / f"checks_{table}.parquet")],
            ).fetchall() == [("112011", "aed")]


def test_reuse_published_checks_stops_when_tables_are_missing():
    script = Path(__file__).resolve().parents[1] / "coverage" / "main.py"
    export = runpy.run_path(str(script))["export_published_checks"]
    with duckdb.connect() as con:
        con.execute("ATTACH ':memory:' AS prior_checks")
        with pytest.raises(ValueError, match="does not contain the published checks tables"):
            export(con)


def test_a_city_changed_while_read_is_read_again(tmp_path, monkeypatch):
    script = Path(__file__).resolve().parents[1] / "coverage" / "main.py"
    copy_city = runpy.run_path(str(script))["copy_city"]
    monkeypatch.setitem(copy_city.__globals__, "CITY_CATALOG", str(tmp_path / "{dataset}.duckdb"))
    with duckdb.connect(tmp_path / "city.duckdb") as city:
        city.execute("CREATE SCHEMA checks")
        for table in ("coverage", "issue", "source"):
            city.execute(f"CREATE TABLE checks.{table} AS SELECT '112011' AS local_government_code")

    class Changing:
        """A connection whose first copy meets a city pushed meanwhile."""
        def __init__(self, con):
            self.con, self.failed = con, False

        def execute(self, sql, *args):
            if sql.startswith("CREATE TABLE") and not self.failed:
                self.failed = True
                raise duckdb.HTTPException('ETag on reading file "city/metadata.db" was initially "a"')
            return self.con.execute(sql, *args)

    monkeypatch.setitem(copy_city.__globals__, "built_on", lambda *_: date(2026, 12, 23))
    with duckdb.connect() as con:
        assert copy_city(Changing(con), "city") == ("city__local", date(2026, 12, 23))
        assert con.execute("SELECT count(*) FROM city__local.checks.coverage").fetchone() == (1,)
        assert "city" not in {n for (n,) in con.execute("SELECT database_name FROM duckdb_databases()").fetchall()}
