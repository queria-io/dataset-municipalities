from datetime import date

from municipalities import judge


def events(header, *rows):
    names = ["イベント名", "所在地_連結表記", "所在地_都道府県", "所在地_市区町村", "所在地_町字", "所在地_番地以下"]
    columns = [{"name": n, "requirement": "必須" if i < 2 else "任意", "format": "文字列"}
               for i, n in enumerate(names)]
    return judge.judge({"id": "event", "identifiers": [], "row_name": "イベント名"}, columns, {},
                       [header, *rows], "252018", "", date(2026, 12, 29))


HEADER = ["イベント名", "所在地_都道府県", "所在地_市区町村", "所在地_町字", "所在地_番地以下"]
ROW = ["講演", "滋賀県", "大津市", "○○町", "1-2"]


def test_split_address_preserves_parts_and_reports_missing_source_column():
    result = events(HEADER, ROW, ["配信", "滋賀県", "大津市", "", ""])
    first, second = result.rows
    assert first["所在地_連結表記"] == "滋賀県大津市○○町1-2"
    assert first["所在地_町字"] == "○○町"
    assert "supplemented_column" in first["_fixes"]
    assert second["所在地_連結表記"] == ""
    assert "supplemented_column" not in second["_fixes"]
    assert any(i.label == "missing_column" and i.column == "所在地_連結表記" for i in result.issues)


def test_no_guess_or_override():
    assert not events(HEADER, ROW[:3]).rows
    assert not events(HEADER[:-1], ROW[:-1]).rows
    for value in ("会場未定", ""):
        assert events(HEADER + ["所在地_連結表記"], ROW + [value]).rows[0]["所在地_連結表記"] == value
