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
