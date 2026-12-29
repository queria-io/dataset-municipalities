import runpy
from io import BytesIO
from pathlib import Path

import duckdb
import pytest
from openpyxl import Workbook

from municipalities import catalog, judge, owner_checks, readability
from scripts import build_city, build_theme

ITEM = "cultural_property"
CODE = "000000"
URL = "https://example.org/sample.csv"
ROWS = [
    ["文化財一覧"],
    ["名称", "所 有 者 等", "備考", "所有者"],
    ["見本", "見本市・見本太郎", "見本　太郎", "見本家"],
    ["見本", "見本保存会"],
]
MASKED = ["見本", "見本市・個人", "見本　太郎", "個人"]
DESCRIPTION = "全角スペースが含まれています（値: '見本　太郎'）"
HIDDEN = "全角スペースが含まれています（値: '個人'）"


def test_city_changes_only_owners_and_keeps_source_rows(tmp_path, monkeypatch):
    monkeypatch.setattr(build_city, "BUILD", tmp_path)
    item = {"id": ITEM, "columns": [{"name": name} for name in ("名称", "所有者等", "備考")]}
    source = catalog.Source("文化財", "文化財", URL, "CSV", "", URL, "")
    row = {"名称": "見本", "所有者等": "見本市・見本太郎", "備考": "見本　太郎", "_fixes": ["empty_code"]}
    build_city.write_tables({"lg_code": CODE}, [(item, source, judge.Result([], [], [row]))])
    assert duckdb.execute(f"SELECT * FROM '{tmp_path}/ods_{ITEM}.parquet'").fetchall() == [
        ("見本", "見本市・個人", "見本　太郎", URL, ["empty_code", "private_owner"])]
    assert row["所有者等"] == "見本市・見本太郎"


def test_city_checks_use_header_and_cited_column(tmp_path, monkeypatch):
    monkeypatch.setattr(build_city, "BUILD", tmp_path)
    score = readability.Score([], [], [readability.Violation("L1-06", None, cell, DESCRIPTION)
                                      for cell in ("B3", "C3", "D53")])
    monkeypatch.setattr(readability, "score", lambda *_: score)
    files = dict.fromkeys((ITEM, "tourism"), build_city.ReadFile("CSV", b"", ROWS))
    urls = dict.fromkeys(files, URL)
    build_city.write_original_rows(CODE, urls, files)
    build_city.write_readability(CODE, urls, files)
    assert duckdb.execute(f"""
        SELECT cells FROM '{tmp_path}/checks_original_rows.parquet' ORDER BY item, row_number
    """).fetchall() == [(r,) for r in [*ROWS[:2], MASKED, ROWS[3], *ROWS]]
    assert duckdb.execute(f"""
        SELECT description FROM '{tmp_path}/checks_readability_violation.parquet' ORDER BY item, cell_range
    """).fetchall() == [(s,) for s in [HIDDEN, DESCRIPTION, HIDDEN, DESCRIPTION, DESCRIPTION, DESCRIPTION]]


def test_workbook_citations_follow_each_sheets_columns(tmp_path, monkeypatch):
    monkeypatch.setattr(build_city, "BUILD", tmp_path)
    book = Workbook()
    for row in ROWS:
        book.active.append(row)
    other = book.create_sheet("別表")
    other.append(["所有者等", "備考"])
    other.append(["見本　太郎", "見本　太郎"])
    data = BytesIO()
    book.save(data)
    score = readability.Score([], [], [readability.Violation("L1-06", "別表", cell, DESCRIPTION)
                                      for cell in ("A2", "B2")])
    monkeypatch.setattr(readability, "score", lambda *_: score)
    files = {ITEM: build_city.ReadFile("XLSX", data.getvalue(), ROWS)}
    build_city.write_readability(CODE, {ITEM: URL}, files)
    assert duckdb.execute(f"""
        SELECT description FROM '{tmp_path}/checks_readability_violation.parquet' ORDER BY cell_range
    """).fetchall() == [(HIDDEN,), (DESCRIPTION,)]


def test_coverage_also_masks_older_checks(tmp_path, monkeypatch):
    copy = runpy.run_path(str(Path(__file__).resolve().parents[1] / "coverage/main.py"))["copy_file_checks"]
    monkeypatch.setitem(copy.__globals__, "BUILD", tmp_path)
    with duckdb.connect() as con:
        sources = {}
        for table, (schema, _) in copy.__globals__["FILE_CHECKS"].items():
            con.execute(f"CREATE TABLE old_{table} ({schema})")
            sources[table] = [f"old_{table}"]
        con.executemany("INSERT INTO old_original_rows VALUES (?, ?, ?, ?, ?)",
                        [(CODE, ITEM, URL, i, row) for i, row in enumerate(ROWS, 1)])
        con.executemany("INSERT INTO old_readability_violation VALUES (?, ?, ?, 'L1-06', NULL, ?, ?)",
                        [(CODE, ITEM, URL, cell, DESCRIPTION) for cell in ("B3", "C3")])
        copy(con, sources)
        assert con.execute(f"""
            SELECT cells FROM '{tmp_path}/checks_original_rows.parquet' WHERE row_number = 3
        """).fetchone() == (MASKED,)
        assert con.execute(f"""
            SELECT description FROM '{tmp_path}/checks_readability_violation.parquet' ORDER BY cell_range
        """).fetchall() == [(HIDDEN,), (DESCRIPTION,)]


def test_theme_masks_old_city_before_saving_its_copy(tmp_path, monkeypatch):
    with duckdb.connect(tmp_path / "city.duckdb") as city:
        city.execute("CREATE SCHEMA ods")
        city.execute("""
            CREATE TABLE ods.cultural_property AS SELECT '1' AS ID, '見本太郎' AS 所有者等,
                '見本太郎' AS 備考, ['empty_code'] AS 直した箇所
        """)
    monkeypatch.setattr(build_theme, "CITY_CATALOG", str(tmp_path / "{dataset}.duckdb"))
    with duckdb.connect() as con:
        assert build_theme.copy_city(con, "city", (ITEM,), tmp_path)
        item = {"id": ITEM, "ods_no": 2, "row_name": "名称"}
        query, = build_theme.item_queries(con, ["city"], item, {"city": CODE})
        assert con.execute(f"SELECT 所有者等, 備考, corrections, national_key FROM ({query})").fetchall() == [
            ("個人", "見本太郎", ["empty_code", "private_owner"], f"{CODE}:{ITEM}:id:1")]


def test_checker_quotations_from_real_csv_rules():
    rows = [["名称", "所有者等", "備考"]] + [["見本", "見本　太郎", "備考"]] * 5
    score = readability.score("\n".join(",".join(row) for row in rows).encode(), "CSV")
    owners = owner_checks.columns(rows)
    quotes = [v for v in score.violations if "太郎" in v.description]
    assert quotes
    for violation in quotes:
        hidden = owner_checks.hide_quoted(owners, violation.cell_range, violation.description)
        assert "個人" in hidden and "太郎" not in hidden


def test_each_stacked_table_has_its_own_owner_column():
    rows = [["名称", "所有者等", "備考"], *[["見本", "見本　太郎", "見本　太郎"]] * 60,
            ["名称", "備考", "文化財所有者"], ["見本", "見本　太郎", "見本　太郎"]]
    owners = owner_checks.columns(rows)
    assert owners == {1: {1}, 62: {2}}
    assert [owner_checks.hide_cells(owners, n, rows[n - 1]) for n in (61, 62, 63)] == [
        ["見本", "個人", "見本　太郎"], rows[61], ["見本", "見本　太郎", "個人"]]
    assert [owner_checks.hide_quoted(owners, cell, DESCRIPTION) for cell in ("B61", "C61", "B63", "C63")] == [
        HIDDEN, DESCRIPTION, DESCRIPTION, HIDDEN]
    # A citation can cover rows of both tables
    assert owner_checks.hide_quoted(owners, "B60:B63", DESCRIPTION) == HIDDEN


@pytest.mark.parametrize("heading", ["所有者等", "所有者・管理者", "所有者又は保持者", "所有・保持者（管理者）",
                                     "所有者及び管理団体", "所有者等\n※所有者、管理者・保護団体等"])
def test_owner_headings(heading):
    assert owner_checks.columns([["名称", heading], ["見本", "所有者不明"]]) == {1: {1}}
