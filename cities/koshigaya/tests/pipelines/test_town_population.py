"""越谷市の町丁別の世帯数・人口と年齢別人口の取得処理のテスト。"""

from datetime import date, datetime

import pytest

from pipelines import town_population as tp

URL = "https://example.test/resource_download/1"
AS_OF = date(2024, 1, 1)
HEADER = ["町（丁）字名", "世帯数", "男", "女", "計"] * 2
BLANK = [None] * 5


def _annual(as_of="令和6年1月1日"):
    """2 ページ・左右 2 段の表。地区の町丁は段とページをまたぐ。"""
    return [
        ["2-7. 町（丁）字別人口・世帯数"],
        [as_of],
        HEADER,
        ["総\u3000数", 16, 20, 22, 42, *BLANK],
        ["（桜井地区）", 6, 7, 8, 15, "大字大泊", 2, 2, 3, 5],
        ["大字大里", 1, 1, 2, 3, None, None, None, None, "（次ページへ続く）"],
        HEADER,
        ["大字平方", 3, 4, 3, 7, "千間台東１丁目", 4, 5, 6, 11],
        ["（新方地区）", 10, 13, 14, 27, "ﾚｲｸﾀｳﾝ１丁目", 6, 8, 8, 16],
        [*BLANK, None, None, None, None, "資料：政策課"],
        ["注）平成27年1月1日分から、", None, None, None, None, *BLANK],
        ["\u3000「東町７丁目」の表示を抹消。", None, None, None, None, *BLANK],
    ]


def test_annual_reading_order_and_names():
    as_of, rows = tp.parse_annual(URL, _annual())
    assert as_of == AS_OF
    assert [(r["row_type"], r["street_address"]) for r in rows] == [
        ("市", ""),
        ("地区", "桜井地区"),
        ("町丁", "大字大里"),
        ("町丁", "大字大泊"),
        ("町丁", "大字平方"),
        ("地区", "新方地区"),
        ("町丁", "千間台東1丁目"),
        ("町丁", "レイクタウン1丁目"),
    ]
    assert [r["row_order"] for r in rows] == list(range(1, 9))
    assert (rows[2]["household_total"], rows[2]["population_male"], rows[2]["population_total"]) == ("1", "1", "3")
    assert rows[0]["city_code"] == "11222"


def test_annual_date_cell():
    assert tp.parse_annual(URL, _annual(datetime(2024, 1, 1)))[0] == AS_OF


@pytest.mark.parametrize(
    ("row", "column", "value", "message"),
    [
        (3, 1, 17, "市の総数"),
        (4, 1, 7, "地区の合計"),
        (4, 6, None, "値の無い|数値"),
        (5, 4, 4, "男 \\+ 女"),
        (4, 5, "大字大里", "地区の合計|2 つ"),
        (2, 1, "世帯", "見出し"),
        (1, 0, None, "時点"),
    ],
)
def test_annual_stops(row, column, value, message):
    rows = _annual()
    rows[row] = list(rows[row])
    rows[row][column] = value
    with pytest.raises(ValueError, match=message):
        tp.parse_annual(URL, rows)


def test_annual_table_is_found_by_title():
    table = [["目次へもどる"], ["2-6.町（丁）字別人口・世帯数"]]
    sheets = {"目次": [["2-6. 町（丁）字別人口・世帯数"]], "2-5": [["2-5. 地区別"]], "2-6": table}
    assert tp.annual_table(sheets) is table
    with pytest.raises(ValueError, match="1 つではありません"):
        tp.annual_table({"2-5": [["2-5. 地区別"]]})


def _standard(as_of="2024-01-01", old=False):
    bands = [f"{g}の{sex}性" for g, _, _ in tp.AGE_BANDS for sex in ("男", "女")]
    if old:
        bands[-2:] = ["85歳の男性以上", "85歳の女性以上"]
    header = ["地域コード", "調査年月日", "地域名", "総人口", "男性", "女性", *bands, "世帯数", "備考"]

    def row(code, name, male, female, households):
        cells = ["0"] * len(bands)
        cells[0], cells[1] = str(male), str(female)
        return [code, as_of, name, str(male + female), str(male), str(female), *cells, str(households), ""]

    return [
        header,
        row("A01", "大字大里", 1, 2, 1),
        row("B01", "大字大泊", 3, 4, 2),
        row("999", "桜井地区", 4, 6, 3),
        row("999", "総数", 4, 6, 3),
    ]


@pytest.mark.parametrize(("as_of", "old"), [("2024-01-01", False), ("2024/1/1", True)])
def test_standard_rows(as_of, old):
    city, districts, towns, ages = tp.parse_standard(AS_OF, URL, _standard(as_of, old))
    mapping = {"大字大里": "桜井地区", "大字大泊": "桜井地区"}
    rows = tp.standard_population(AS_OF, URL, city, districts, towns, mapping)
    assert [(r["row_type"], r["street_address"]) for r in rows] == [
        ("市", ""),
        ("地区", "桜井地区"),
        ("町丁", "大字大里"),
        ("町丁", "大字大泊"),
    ]
    assert len(ages) == 2 * 19
    assert (ages[-1]["age_group"], ages[-1]["age_from"], ages[-1]["age_to"]) == ("85歳以上", "85", "")
    tp.cross_check(ages, rows)


def test_standard_stops():
    rows = _standard()
    rows[1][3] = "9"
    with pytest.raises(ValueError, match="年齢階級の和"):
        tp.parse_standard(AS_OF, URL, rows)
    with pytest.raises(ValueError, match="調査年月日"):
        tp.parse_standard(AS_OF, URL, _standard("2024-02-01"))
    city, districts, towns, _ = tp.parse_standard(AS_OF, URL, _standard())


def _values(households, male, female):
    return dict(zip(tp.VALUE_KEYS, (households, male + female, male, female)))


def _districts(*towns):
    """(町丁の名前, 値) の一覧から、総数と、桜井地区（1・2 番目）と新方地区（残り）の合計。"""
    districts = [("桜井地区", tp._sum([v for _, v in towns[:2]])), ("新方地区", tp._sum([v for _, v in towns[2:]]))]
    return tp._sum([v for _, v in towns]), districts


TOWNS = [("大字大里", _values(1, 1, 2)), ("新町", _values(2, 3, 4)), ("大字弥十郎", _values(3, 5, 6))]
MAPPING = {"大字大里": "桜井地区", "大字弥十郎": "新方地区"}


def test_unknown_town_is_placed_by_the_remainder():
    city, districts = _districts(*TOWNS)
    rows = tp.standard_population(AS_OF, URL, city, districts, TOWNS, MAPPING)
    assert [r["street_address"] for r in rows] == ["", "桜井地区", "大字大里", "新町", "新方地区", "大字弥十郎"]


@pytest.mark.parametrize("key", tp.VALUE_KEYS)
def test_unknown_town_stops_when_the_remainder_differs(key):
    city, districts = _districts(*TOWNS)
    districts[0][1][key] += 1
    with pytest.raises(ValueError, match="地区が分かりません"):
        tp.standard_population(AS_OF, URL, city, districts, TOWNS, MAPPING)


def test_unknown_town_stops_when_two_districts_have_remainders():
    towns = [*TOWNS, ("別の町", _values(1, 1, 1))]
    city, districts = _districts(*towns)
    with pytest.raises(ValueError, match="地区が分かりません"):
        tp.standard_population(AS_OF, URL, city, districts, towns, MAPPING)


def test_unknown_town_without_people_stops():
    towns = [TOWNS[0], ("新町", _values(0, 0, 0)), TOWNS[2]]
    city, districts = _districts(*towns)
    with pytest.raises(ValueError, match="地区が分かりません"):
        tp.standard_population(AS_OF, URL, city, districts, towns, MAPPING)


def test_district_names_come_from_the_yearbook():
    towns = [("越ヶ谷1丁目", _values(1, 1, 2))]
    total = towns[0][1]
    rows = tp.standard_population(AS_OF, URL, total, [("越ケ谷地区", total)], towns, {"越ケ谷1丁目": "越ヶ谷地区"})
    assert rows[1]["street_address"] == "越ヶ谷地区"
    with pytest.raises(ValueError, match="統計年報に無い地区"):
        tp.standard_population(AS_OF, URL, total, [("別の地区", total)], towns, {"越ケ谷1丁目": "越ヶ谷地区"})


def test_population_points():
    annual = [date(2025, 1, 1), date(2026, 1, 1)]
    standard = [date(2025, 1, 1), date(2025, 4, 1), date(2026, 1, 1), date(2026, 11, 1)]
    assert tp.population_points(annual, standard) == {
        date(2025, 1, 1): "annual",
        date(2026, 1, 1): "standard",
        date(2026, 11, 1): "standard",
    }
    with pytest.raises(ValueError, match="1 月 1 日ではない"):
        tp.population_points([date(2025, 4, 1)], standard)


def test_nearest_points():
    months = [date(2025, 4, 1), date(2025, 10, 1), date(2026, 1, 1), date(2026, 2, 1), date(2026, 11, 1)]
    assert tp.nearest_points(months) == [date(2025, 4, 1), date(2026, 1, 1), date(2026, 11, 1)]


def test_listing():
    resources = {
        "【越谷市】越谷市統計年報令和7年版": [(1, "令和7年版2.人口"), (2, "令和7年版3.事業所")],
        "【越谷市】越谷市統計年報平成23年版": [(3, "平成23年版《2.人口》")],
        tp.STANDARD_DATASET: [(4, "2026年1月1日")],
    }
    assert tp.listing(resources) == ([1, 3], {date(2026, 1, 1): 4})
    resources[tp.STANDARD_DATASET].append((5, "2026年1月1日"))
    with pytest.raises(RuntimeError, match="2 つ"):
        tp.listing(resources)


def test_next_page():
    link = f'<a href="{tp.SITE}/datasets?organization_id=43&amp;page=2" rel="next">'
    assert tp.next_page(link) == f"{tp.SITE}/datasets?organization_id=43&page=2"
    assert tp.next_page("<a href='x'>") is None
    with pytest.raises(RuntimeError, match="次のページ"):
        tp.next_page('<a href="https://example.test/datasets" rel="next">')
