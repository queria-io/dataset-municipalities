import duckdb
import pytest

from municipalities import private_home as home

HOMES = ["個人宅", "見本様宅周辺", "見本宅", "見本宅前", "見本町1-2 見本宅南側", "見本宅（裏）", "自宅", "見本地区の民家"]
OTHERS = ["", "見本市役所", "見本住宅南側", "社宅前", "三宅小学校", "旧見本宅", "見本宅地内", "在宅介護支援センター", "帰宅困難者"]
CASES = [(v, True) for v in HOMES] + [(v, False) for v in OTHERS]


@pytest.mark.parametrize(("value", "expected"), CASES)
def test_python_and_sql_agree(value, expected):
    assert home.is_home(value) is expected
    assert duckdb.execute(f"SELECT {home.home_sql('v')} FROM (SELECT ? AS v)", [value]).fetchone() == (expected,)


ROWS = [
    {"ID": "1", "名称": "見本市役所", "所在地_連結表記": "見本市1-1", "緯度": "35.1", "備考": "", "corrections": []},
    {"ID": "2", "名称": "見本様宅", "所在地_連結表記": "見本市2-2", "緯度": "35.2", "備考": "x", "corrections": ["empty_code"]},
    {"ID": "3", "名称": "消火栓", "所在地_連結表記": "見本市3-3", "緯度": "35.3", "備考": "見本宅前", "corrections": None},
]
HIDDEN = [
    ROWS[0],
    {"ID": "2", "名称": "", "所在地_連結表記": "", "緯度": "", "備考": "", "corrections": ["empty_code", "private_home"]},
    ROWS[2] | {"備考": "", "corrections": ["private_home"]},
]


def test_a_home_keeps_its_row_without_its_place():
    fixed = [home.hide("aed", {**{k: v for k, v in r.items() if k != "corrections"}, "_fixes": r["corrections"] or []})
             for r in ROWS]
    assert [{**{k: v for k, v in r.items() if k != "_fixes"}, "corrections": r["_fixes"]} for r in fixed] == HIDDEN


def test_published_rows_are_hidden_the_same_way():
    with duckdb.connect() as con:
        con.execute('CREATE TABLE t ("ID" VARCHAR, "名称" VARCHAR, "所在地_連結表記" VARCHAR, "緯度" VARCHAR,'
                    ' "備考" VARCHAR, corrections VARCHAR[])')
        con.executemany("INSERT INTO t VALUES (?, ?, ?, ?, ?, ?)", [list(r.values()) for r in ROWS])
        result = con.execute(home.hide_sql("aed", "SELECT * FROM t", list(ROWS[0])) + ' ORDER BY "ID"')
        names = [d[0] for d in result.description]
        assert [dict(zip(names, r)) for r in result.fetchall()] == HIDDEN
        # Hiding rows already hidden changes nothing
        twice = home.hide_sql("aed", home.hide_sql("aed", "SELECT * FROM t", names), names)
        assert [dict(zip(names, r)) for r in con.execute(twice + ' ORDER BY "ID"').fetchall()] == HIDDEN


def test_other_items_are_left_as_published():
    row = {"名称": "見本宅", "_fixes": []}
    assert home.hide("cultural_property", row) is row
    assert home.hide_sql("cultural_property", "SELECT 1", ["名称"]) == "SELECT 1"


def test_first_rows_and_quoted_values():
    cells = [["名称", "住所"], ["見本様宅", "見本市2-2"]]
    quoted = "スペースが含まれています（値: '見本様宅'）"
    assert [home.hide_cells("aed", c) for c in cells] == [cells[0], [home.HIDDEN, ""]]
    assert home.hide_quoted("aed", quoted) == f"スペースが含まれています（値: {home.HIDDEN}）"
    with duckdb.connect() as con:
        con.execute("CREATE TABLE o (item VARCHAR, cells VARCHAR[])")
        con.executemany("INSERT INTO o VALUES (?, ?)", [["aed", c] for c in cells] + [["tourism", cells[1]]])
        assert con.execute(home.hide_cells_sql("SELECT * FROM o")).fetchall() == [
            ("aed", cells[0]), ("aed", [home.HIDDEN, ""]), ("tourism", cells[1])]
        con.execute("CREATE TABLE v AS SELECT 'aed' AS item, ? AS description", [quoted])
        assert con.execute(home.hide_quoted_sql("SELECT * FROM v")).fetchall() == [
            ("aed", home.hide_quoted("aed", quoted))]
