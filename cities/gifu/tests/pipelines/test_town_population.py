"""岐阜市統計書「町丁別世帯数及び人口」の取得処理のテスト。"""

from datetime import date

import pytest

from pipelines import town_population as tp

AS_OF = date(2024, 10, 1)
LABEL = "（令和6年10月1日現在）"


def _sheet7(body: list[list], label: str = LABEL, two_columns: bool = False) -> list[list]:
    header = ["町　　　名", "世帯数", "人　　　口", "", ""]
    head = [["７．町丁別世帯数及び人口", "", "", "", ""], ["", "", "", "", label], header, ["", "", "総 数", "男", "女"]]
    if two_columns:
        head = [row + row for row in head]
    return head + body


def test_town_rows_reads_symbols_and_normalizes_names():
    rows = tp.town_rows(
        _sheet7([["金　　華", 3.0, 5.0, 2.0, 3.0], ["今町１丁目", "3.0", "5", "－", 5.0], ["御望４丁目", "x ", "x", "x", "x"]]),
        AS_OF,
        "t",
    )
    assert rows == [("金華", ("3", "5", "2", "3")), ("今町1丁目", ("3", "5", "0", "5")), ("御望4丁目", ("", "", "", ""))]


def test_town_rows_reads_left_column_then_right_column_per_page():
    title = ["７．町丁別世帯数及び人口（つづき）"] + [""] * 9
    body = [
        ["a", 1, 1, 1, 0, "c", 1, 1, 1, 0],
        ["b", 1, 1, 1, 0, "d", 1, 1, 1, 0],
        title,
        ["e", 1, 1, 1, 0, "f", 1, 1, 1, 0],
    ]
    rows = tp.town_rows(_sheet7(body, two_columns=True), AS_OF, "t")
    assert [name for name, _ in rows] == ["a", "b", "c", "d", "e", "f"]


@pytest.mark.parametrize(
    ("body", "label", "message"),
    [
        ([["a", 1, 1, 1, 0]], "（令和5年10月1日現在）", "シートの日付"),
        ([["a", 1, "x", 1, 0]], LABEL, "一部の値だけ"),
        ([["a", 1, "約1", 1, 0]], LABEL, "数値として読めない"),
        ([["a", 1, 1, 1, 0, 9]], LABEL, "表の外"),
        ([["a\ue000", 1, 1, 1, 0]], LABEL, "読めない文字"),
    ],
)
def test_town_rows_stops_on_unexpected_cells(body, label, message):
    with pytest.raises(ValueError, match=message):
        tp.town_rows(_sheet7(body, label=label), AS_OF, "t")


def _groups(districts: dict) -> list[tuple[str, tuple]]:
    rows = []
    for name, (values, towns) in districts.items():
        rows.append((name, values))
        rows.extend(towns)
    return rows


@pytest.fixture
def two_districts(monkeypatch):
    monkeypatch.setattr(tp, "DISTRICTS", ["甲", "乙"])


def test_group_districts_takes_districts_in_order(two_districts):
    one = ("1", "2", "1", "1")
    groups = tp.group_districts([("甲", one), ("甲", one), ("乙", one)], AS_OF, "t")
    assert [name for name, _ in groups["甲"]["towns"]] == ["甲"]
    assert groups["乙"]["towns"] == []


def test_group_districts_stops_when_a_district_is_missing_or_a_nameless_row_appears(two_districts):
    one = ("1", "2", "1", "1")
    with pytest.raises(ValueError, match="地区の行が足りません"):
        tp.group_districts([("甲", one), ("丙", one)], AS_OF, "t")
    with pytest.raises(ValueError, match="最初の地区の前"):
        tp.group_districts([("丙", one), ("甲", one), ("乙", one)], AS_OF, "t")
    with pytest.raises(ValueError, match="NAMELESS_ROWS"):
        tp.group_districts([("甲", one), ("", one), ("乙", one)], AS_OF, "t")


def test_check_sums(two_districts):
    groups = tp.group_districts(
        _groups(
            {
                "甲": (("3", "6", "3", "3"), [("a", ("1", "2", "1", "1")), ("b", ("2", "4", "2", "2"))]),
                "乙": (("2", "3", "2", "1"), [("c", ("1", "2", "1", "1")), ("d", ("", "", "", ""))]),
            }
        ),
        AS_OF,
        "t",
    )
    sheet5 = {"甲": ("3", "6"), "乙": ("2", "3")}
    tp.check_sums(groups, ("5", "9", "5", "4"), sheet5, AS_OF, "t")
    with pytest.raises(ValueError, match="全市"):
        tp.check_sums(groups, ("5", "10", "5", "4"), sheet5, AS_OF, "t")
    with pytest.raises(ValueError, match="シート「５」"):
        tp.check_sums(groups, ("5", "9", "5", "4"), {**sheet5, "甲": ("3", "7")}, AS_OF, "t")
    groups["甲"]["towns"].pop()
    with pytest.raises(ValueError, match="町丁の和"):
        tp.check_sums(groups, ("5", "9", "5", "4"), sheet5, AS_OF, "t")


def test_correct_shifted_district(monkeypatch, two_districts):
    monkeypatch.setattr(
        tp,
        "SHIFTED_DISTRICTS",
        {AS_OF: {"district": "甲", "district_row": ("3", "12", "6", "6"), "first_town": ("6", "3", "3")}},
    )
    monkeypatch.setattr(tp, "NAMELESS_ROWS", {AS_OF: [("", "", "2", "2")]})
    rows = [("甲", ("3", "12", "6", "6")), ("a", ("1", "6", "3", "3")), ("b", ("2", "2", "1", "1"))]
    rows += [("", ("", "", "2", "2")), ("乙", ("0", "0", "0", "0"))]
    groups = tp.group_districts(rows, AS_OF, "t")
    tp.correct(groups, AS_OF, "t")
    assert groups["甲"]["values"] == ("3", "6", "3", "3")
    assert groups["甲"]["towns"] == [["a", ("1", "2", "1", "1")], ["b", ("2", "", "2", "2")]]
    with pytest.raises(ValueError, match="SHIFTED_DISTRICTS"):
        tp.correct(groups, AS_OF, "t")


def test_correct_copied_block(monkeypatch, two_districts):
    monkeypatch.setattr(
        tp,
        "COPIED_BLOCKS",
        {
            AS_OF: {
                "district": "乙",
                "towns": 1,
                "source_district": "甲",
                "source_town": "a",
                "household_total": "9",
                "population_total": "20",
            }
        },
    )
    a, b = ("1", "2", "1", "1"), ("2", "4", "2", "2")
    groups = tp.group_districts([("甲", ("3", "6", "3", "3")), ("a", a), ("b", b), ("乙", a), ("c", b), ("d", a)], AS_OF, "t")
    tp.correct(groups, AS_OF, "t")
    assert groups["乙"]["values"] == ("9", "20", "", "")
    assert groups["乙"]["towns"] == [["c", ("", "", "", "")], ["d", a]]
    with pytest.raises(ValueError, match="COPIED_BLOCKS"):
        tp.correct(groups, AS_OF, "t")


def test_correct_district_row(monkeypatch, two_districts):
    fix = {"wrong": ("1", "9", "1", "1"), "right": ("1", "2", "1", "1")}
    monkeypatch.setattr(tp, "DISTRICT_ROW_CORRECTIONS", {(AS_OF, "甲"): fix})
    town = ("1", "2", "1", "1")
    groups = tp.group_districts([("甲", fix["wrong"]), ("a", town), ("乙", town)], AS_OF, "t")
    tp.correct(groups, AS_OF, "t")
    assert groups["甲"]["values"] == fix["right"]
    with pytest.raises(ValueError, match="DISTRICT_ROW_CORRECTIONS"):
        tp.correct(groups, AS_OF, "t")


def test_city_values_uses_sheet5_households_and_sheet3_population():
    rows3 = [["３．年　齢　別・", " 男　女　別　人　口"], [LABEL], ["総　　数", 9.0, 5.0, 4.0]]
    rows5 = [["５．人口統計及び高齢化状況"], ["(令和6年10月1日現在)"], ["総　数", "", 4.0, 9.0]]
    assert tp.city_values(rows3, rows5, AS_OF, "t") == ("4", "9", "5", "4")
    rows5[2][3] = 8.0
    with pytest.raises(ValueError, match="総人口"):
        tp.city_values(rows3, rows5, AS_OF, "t")


def test_editions_and_license():
    html = '<a href="1038653/index.html">令和7年版岐阜市統計書</a><a href="x.html">令和元年版岐阜市統計書</a>'
    assert list(tp.editions(html)) == [date(2025, 10, 1), date(2019, 10, 1)]
    tp.check_license(f"<p>{tp.LICENSE_SENTENCE}</p>", "u")
    with pytest.raises(ValueError, match="PDL1.0"):
        tp.check_license("<p>無断転載を禁じます</p>", "u")


def test_select_points_takes_the_point_nearest_january_and_the_latest():
    points = [date(2023, 4, 1), date(2023, 10, 1), date(2024, 10, 1), date(2025, 4, 1)]
    assert tp._select_points(points) == [date(2023, 4, 1), date(2023, 10, 1), date(2025, 4, 1)]
