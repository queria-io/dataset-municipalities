"""福井市「町丁別 人口・世帯数」「町丁別 年齢別人口」の取得処理のテスト。"""

from datetime import date

import pytest

from pipelines import town_population as tp

AS_OF = date(2027, 1, 1)
HEAD = list(tp.POPULATION_HEADS[1])


def _population_row(number: int, name: str, household: int, male: int, female: int) -> list:
    cells = dict.fromkeys(HEAD, 0)
    cells.update({"#property": number, "地区名称": name, "男": male, "女": female, "合計": male + female, "世帯": household})
    return [cells[k] for k in HEAD]


def _sheets(towns=(("足羽上町", 10, 20, 30), ("足羽　１丁目", 1, 2, 3)), districts=None, city=None) -> tuple[tuple, tuple]:
    total = tuple(sum(t[i] for t in towns) for i in (1, 2, 3))
    city = city or total
    districts = districts or [("順化", *total)]
    town_body = [_population_row(i, *t) for i, t in enumerate(towns, 1)]
    district_body = [_population_row(1, tp.CITY_LABEL, *city)]
    district_body += [_population_row(i, *d) for i, d in enumerate(districts, 2)]
    return (HEAD, town_body), (HEAD, district_body)


def _age_row(number: int, name: str, male: list[int] | None, female: list[int] | None = None) -> list:
    if male is None:
        return [number, name] + ["×"] * 72
    total = [m + f for m, f in zip(male, female)]
    cells = []
    for sex in (total, male, female):
        cells += sex + [sum(sex[0:3]), sum(sex[3:13]), sum(sex[13:21])]
    return [number, name] + cells


def _groups(first: int) -> list[int]:
    return [first] + [0] * 20


def _age_sheet(*rows) -> tuple:
    return list(tp.AGE_HEAD), list(rows)


def _population():
    town, district = _sheets()
    return tp.parse_population(AS_OF, town, district)


def test_population_rows_are_city_districts_towns():
    rows = _population()
    assert [(r["row_type"], r["street_address"]) for r in rows] == [
        ("市", ""), ("地区", "順化"), ("町丁", "足羽上町"), ("町丁", "足羽1丁目"),
    ]
    assert rows[0]["population_total"] == "55"
    assert [r["row_order"] for r in rows] == [1, 2, 3, 4]


@pytest.mark.parametrize("kwargs", [{"city": (11, 22, 34)}, {"districts": [("順化", 11, 22, 32)]}])
def test_population_sums_must_match_city(kwargs):
    with pytest.raises(ValueError, match="市の行"):
        tp.parse_population(AS_OF, *_sheets(**kwargs))


def test_gaiji_is_replaced_only_in_periods():
    assert tp.names_of(["米\ue54b１丁目"], tp.TOWN, date(2012, 1, 1)) == ["米松1丁目"]
    with pytest.raises(ValueError, match="外字の有無"):
        tp.names_of(["米\ue54b"], tp.TOWN, date(2015, 1, 1))
    with pytest.raises(ValueError, match="外字の有無"):
        tp.names_of(["米松"], tp.TOWN, date(2012, 1, 1))
    with pytest.raises(ValueError, match="読めない文字"):
        tp.names_of(["米\ue000"], tp.TOWN, date(2012, 1, 1))


def test_variation_selector_is_removed():
    assert tp.names_of(["松\U000e0103蔭町"], tp.TOWN, date(2015, 1, 1)) == ["松蔭町"]


def test_age_rows_and_suppression():
    population = _population()
    sheet = _age_sheet(_age_row(1, "足羽上町", _groups(20), _groups(30)), _age_row(2, "足羽1丁目", None))
    rows, difference = tp.parse_age(AS_OF, sheet, population)
    assert difference == {"towns": 0, "total": 0, "male": 0, "female": 0}
    assert len(rows) == 44
    assert [rows[0][k] for k in ("age_group", "population_total", "row_order")] == ["総数", "50", 3]
    assert rows[1]["age_group"] == "0～4歳" and rows[1]["age_to"] == "4"
    assert rows[21]["age_group"] == "100歳以上" and rows[21]["age_to"] == ""
    assert {r["population_total"] for r in rows[22:]} == {""}


def test_age_difference_in_one_direction_is_recorded():
    sheet = _age_sheet(_age_row(1, "足羽上町", _groups(21), _groups(30)), _age_row(2, "足羽1丁目", _groups(3), _groups(3)))
    rows, difference = tp.parse_age(AS_OF, sheet, _population())
    assert difference == {"towns": 2, "total": 2, "male": 2, "female": 0}
    assert rows[0]["population_total"] == "51"


@pytest.mark.parametrize("second", [(_groups(1), _groups(3)), (_groups(3), _groups(2))])
def test_age_differences_of_mixed_direction_stop(second):
    sheet = _age_sheet(_age_row(1, "足羽上町", _groups(21), _groups(30)), _age_row(2, "足羽1丁目", *second))
    with pytest.raises(ValueError, match="正と負"):
        tp.parse_age(AS_OF, sheet, _population())


def test_age_of_copied_date_has_no_record():
    sheet = _age_sheet(_age_row(1, "足羽上町", _groups(21), _groups(30)), _age_row(2, "足羽1丁目", None))
    assert tp.parse_age(AS_OF, sheet, _population(), compare=False)[1] is None


def test_age_blank_is_error_except_listed_dates():
    row = _age_row(1, "足羽上町", _groups(20), _groups(30))
    row[3] = None
    with pytest.raises(ValueError, match="整数"):
        tp.parse_age(AS_OF, _age_sheet(row, _age_row(2, "足羽1丁目", None)), _population())


def test_age_towns_must_match():
    with pytest.raises(ValueError, match="町丁が町丁別の表と違います"):
        tp.parse_age(AS_OF, _age_sheet(_age_row(1, "足羽上町", _groups(20), _groups(30))), _population())


def test_license_is_required():
    page = f'<p>クリエイティブ・コモンズ表示2.1日本<a href="{tp.LICENSE_URL}">ライセンス</a></p>'
    tp._check_license(page, "x")
    with pytest.raises(RuntimeError):
        tp._check_license(page.replace("by/2.1", "by-sa/2.1"), "x")


def test_listing_and_select_points():
    page = "https://example.test/a/p.html"
    html = "".join(
        f'<a href="./f/{name}.xlsx">x</a>'
        for name in ("chocho2025", "chocho202601", "chiku202601", "chochonenrei201010-201610", "chikunenrei2025")
    )
    sheets = tp.listing({page: html})
    assert sheets[tp.TOWN][date(2025, 9, 1)].name == "9月"
    assert sheets[tp.TOWN][date(2026, 1, 1)].name is None
    assert sheets[tp.AGE][date(2015, 10, 1)].name == "2015.10"
    assert date(2025, 1, 1) not in sheets[tp.DISTRICT]
    points = tp._select_points(sheets[tp.AGE])
    assert points[0] == date(2010, 10, 1) and date(2015, 10, 1) in points and len(points) == 7
    with pytest.raises(RuntimeError, match="2 つ"):
        tp.listing({page: html + '<a href="./g/chocho2026.xlsx">x</a>'})


def test_sheet_body_checks_file_name_and_numbers():
    rows = [["#LINK"], ["#file_name", "chocho202601"], [], [], ["#property", "地区名称", None], [], [], [1, "a", None], [3, "b"]]
    head, body = tp.sheet_body({"LinkTable": rows}, None, tp.TOWN, date(2026, 1, 1))
    assert head == ["#property", "地区名称"] and body == [[1, "a"], [3, "b"]]
    with pytest.raises(ValueError, match="ファイル名"):
        tp.sheet_body({"LinkTable": rows}, None, tp.TOWN, date(2026, 2, 1))
