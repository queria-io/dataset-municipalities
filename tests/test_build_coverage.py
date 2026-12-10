import runpy
from pathlib import Path

import duckdb


def test_coverage_reads_checks_with_old_and_new_codes(tmp_path, monkeypatch):
    script = Path(__file__).resolve().parents[1] / "coverage" / "main.py"
    copy_cities = runpy.run_path(str(script))["copy_cities"]
    build = tmp_path / "build"
    build.mkdir()
    monkeypatch.setitem(copy_cities.__globals__, "CITY_CATALOG", str(tmp_path / "{dataset}.duckdb"))
    monkeypatch.setitem(copy_cities.__globals__, "BUILD", build)
    monkeypatch.setattr(
        copy_cities.__globals__["registry"], "targets", lambda: [{"dataset": "legacy"}, {"dataset": "current"}]
    )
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
        copy_cities(con)
        for table in tables:
            result = con.execute(
                "SELECT * FROM read_parquet(?) ORDER BY local_government_code",
                [str(build / f"checks_{table}.parquet")],
            )
            assert [column[0] for column in result.description] == ["local_government_code"]
            assert result.fetchall() == [("102016",), ("112011",)]
