from datetime import date

import pytest

from municipalities import judge


def test_source_summary_requires_all_conditions():
    item = {"row_name": "名称", "identifiers": [], "summary_rows": [{"番号": "", "場所": "計"}]}
    columns = [{"name": n, "format": "文字列", "requirement": "必須"} for n in ("名称", "場所")]
    rows = [["番号", "名称", "場所"], ["1", "会館", "計"], ["", "", "計"], ["", "公園", "入口"]]

    def run():
        return judge.judge(item, columns, {}, rows, "132098", "", date(2026, 1, 1))

    result = run()
    assert [r["名称"] for r in result.rows] == ["会館", "公園"]
    assert [(i.label, i.count) for i in result.issues] == [("total_row", 1)]
    rows[0][0] = "別の列"
    with pytest.raises(ValueError):
        run()
