import resource
import sys

import pytest

from municipalities import readability

CSV = "名称,緯度,経度\nA小学校,35.1,139.1\nB公民館,35.2,139.2\n".encode()


def test_a_csv_is_scored_at_every_level():
    score = readability.score(CSV, "CSV")
    assert [level.level for level in score.levels] == [1, 2, 3]
    assert all(level.total + level.not_run > 0 for level in score.levels)
    assert {rule.rule_id[:2] for rule in score.rules} == {"L1", "L2", "L3"}
    assert all(rule.passed is False for rule in score.rules if not rule.run)


def test_other_formats_are_not_scored():
    assert readability.score(CSV, "GEOJSON") is None
    assert readability.score(CSV, "XLS") is None


def test_a_file_harunobu_cannot_read_is_not_scored():
    assert readability.score(b"<html><body>Forbidden</body></html>", "CSV") is None


def test_a_rule_passes_when_it_passes_on_every_table_it_ran_on():
    rules = readability.merge([
        ("L1-05", 1, True, True, "critical", 0),
        ("L1-05", 1, True, False, "critical", 2),
        ("L1-09", 1, False, False, "minor", 0),
        ("L1-09", 1, True, True, "minor", 0),
        ("L3-02", 3, False, False, "critical", 0),
    ])
    assert rules == [
        readability.Rule("L1-05", 1, True, False, "critical", 2),
        readability.Rule("L1-09", 1, True, True, "minor", 0),
        readability.Rule("L3-02", 3, False, False, "critical", 0),
    ]


def test_the_counts_of_rules_do_not_grow_with_the_sheets():
    from io import BytesIO

    from openpyxl import Workbook

    rows = [("名称", "緯度", "経度")] + [(f"施設{i}", 35 + i / 100, 139 + i / 100) for i in range(20)]
    files = []
    for sheets in (1, 2):
        book = Workbook()
        for n in range(sheets):
            sheet = book.active if n == 0 else book.create_sheet()
            sheet.title = f"表{n + 1}"
            for row in rows:
                sheet.append(row)
        buffer = BytesIO()
        book.save(buffer)
        files.append(readability.score(buffer.getvalue(), "XLSX"))
    one, two = files
    for a, b in zip(one.levels, two.levels):
        assert (a.passed, a.total, a.not_run) == (b.passed, b.total, b.not_run)
        assert b.total == sum(r.run for r in two.rules if r.level == b.level)


def test_the_places_that_break_a_rule_are_kept_with_their_cell():
    data = "名称,郵便番号\nA小学校,830-0046 \nB公民館,830-0047\n".encode()
    score = readability.score(data, "CSV")
    trailing = [v for v in score.violations if v.rule_id == "L1-06"]
    assert [(v.sheet, v.cell_range) for v in trailing] == [(None, "B2")]
    assert "830-0046" in trailing[0].description
    failed = {r.rule_id for r in score.rules if r.run and not r.passed}
    assert {v.rule_id for v in score.violations} <= failed


def test_only_the_first_places_of_a_rule_are_kept():
    places = [("L1-06", None, f"A{n}", "") for n in range(1, 30)] + [("L1-07", None, "B2", "")]
    kept = readability.kept_violations(places)
    assert [v.cell_range for v in kept if v.rule_id == "L1-06"] == [f"A{n}" for n in range(1, 21)]
    assert [v.cell_range for v in kept if v.rule_id == "L1-07"] == ["B2"]


@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="macOS does not enforce the limit")
def test_a_file_that_takes_too_much_memory_is_left_unscored(monkeypatch):
    from harunobu.core import analyzer
    monkeypatch.setattr(analyzer, "analyze", lambda path, config: bytearray(readability.MAX_MEMORY * 2))
    before = resource.getrlimit(resource.RLIMIT_AS)
    assert readability.score("名称,住所\nA,B\n".encode(), "CSV") is None
    assert resource.getrlimit(resource.RLIMIT_AS) == before
