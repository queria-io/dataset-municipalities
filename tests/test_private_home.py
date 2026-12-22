import duckdb
import pytest

from municipalities import private_home as home

CASES = [
    ("見本宅", "個人宅"),
    ("見本様宅周辺", "個人宅周辺"),
    ("見本　太郎宅前", "個人宅前"),
    ("見本　宅南側", "個人宅南側"),
    ("見本宅手前", "個人宅手前"),
    ("見本宅地先町道", "個人宅地先町道"),
    ("西１ｍ見本宅東側（1区）", "西１ｍ個人宅東側（1区）"),
    ("見本町1-2見本宅南側", "見本町1-2個人宅南側"),
    ("見本集会所（見本宅横）", "見本集会所（個人宅横）"),
    ("見本宅南東3.5m（1区2号）", "個人宅南東3.5m（1区2号）"),
    ("見本住宅見本宅前", "見本住宅個人宅前"),
    ("値: '見本　太郎宅'", "値: '個人宅'"),
    # Nothing here names a person
    *((v, v) for v in ("", "見本市役所", "見本住宅南側", "社宅前", "三宅小学校", "旧見本宅", "見本宅地内", "帰宅困難者",
                       "Y宅前", "見本Y様宅前", "個人宅", "自宅前", "見本地区の民家", "災害により自宅で生活できない方", "在宅介護支援センター")),
]


@pytest.mark.parametrize(("value", "expected"), CASES)
def test_only_names_are_replaced_in_python_and_sql(value, expected):
    assert home.redact(value) == expected
    assert home.redact(expected) == expected
    assert duckdb.execute(f"SELECT {home.redact_sql('v')} FROM (SELECT ? AS v)", [value]).fetchone() == (expected,)


COLUMNS = ("ID", "名称", "名称_カナ", "所在地_連結表記", "設置位置", "緯度", "corrections")
ROWS = [
    ("1", "見本市役所", "ミホン", "見本市1-1", "1階", "35.1", []),
    ("2", "見本様宅", "ミホン", "見本市2-2", "玄関", "35.2", ["empty_code"]),
    ("3", "見本　太郎", "ミホン", "見本市3-3", "自宅前", "35.3", None),
    ("4", "見本公園", "ミホン", "見本市4-4", "見本宅横", "35.4", []),
]
EXPECTED = [
    ROWS[0],
    ("2", "個人宅", "", "見本市2-2", "玄関", "35.2", ["empty_code", "private_home"]),
    ("3", "個人宅", "", "見本市3-3", "自宅前", "35.3", ["private_home"]),
    ("4", "見本公園", "ミホン", "見本市4-4", "個人宅横", "35.4", ["private_home"]),
]


def test_a_row_keeps_its_address_and_coordinates():
    rows = [dict(zip(COLUMNS[:-1], r)) | {"_fixes": r[-1] or []} for r in ROWS]
    assert [tuple(home.hide("aed", r).values()) for r in rows] == EXPECTED


def test_published_rows_are_changed_the_same_way():
    with duckdb.connect() as con:
        columns = ", ".join(f'"{c}" VARCHAR{"[]" if c == "corrections" else ""}' for c in COLUMNS)
        con.execute(f"CREATE TABLE t ({columns})")
        con.executemany("INSERT INTO t VALUES (?, ?, ?, ?, ?, ?, ?)", ROWS)
        once = home.hide_sql("aed", "SELECT * FROM t", list(COLUMNS))
        assert con.execute(once + ' ORDER BY "ID"').fetchall() == EXPECTED
        twice = home.hide_sql("aed", once, list(COLUMNS))
        assert con.execute(twice + ' ORDER BY "ID"').fetchall() == EXPECTED


def test_other_items_are_left_as_published():
    row = {"名称": "見本宅", "_fixes": []}
    assert home.hide("cultural_property", row) is row
    assert home.hide_sql("cultural_property", "SELECT 1", ["名称"]) == "SELECT 1"


def test_first_rows_and_quoted_values():
    rows = [
        ("aed", ["名称", "設置位置"], ["名称", "設置位置"]),
        ("aed", ["見本　太郎", "自宅前"], ["個人宅", ""]),
        ("fire_hydrant", ["消火栓", "見本宅前"], ["消火栓", "個人宅前"]),
        ("tourism", ["見本宅", ""], ["見本宅", ""]),
    ]
    assert [home.hide_cells(item, cells) for item, cells, _ in rows] == [new for *_, new in rows]
    quoted = "スペースが含まれています（値: '見本　太郎宅'）"
    with duckdb.connect() as con:
        con.execute("CREATE TABLE o (item VARCHAR, cells VARCHAR[])")
        con.executemany("INSERT INTO o VALUES (?, ?)", [row[:2] for row in rows])
        assert con.execute(home.hide_cells_sql("SELECT * FROM o")).fetchall() == [(i, new) for i, _, new in rows]
        con.execute("CREATE TABLE v AS SELECT 'aed' AS item, ? AS description", [quoted])
        assert con.execute(home.hide_quoted_sql("SELECT * FROM v")).fetchall() == [
            ("aed", home.hide_quoted("aed", quoted))]
    assert "見本" not in home.hide_quoted("aed", quoted)
