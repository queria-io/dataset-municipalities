"""川越市の町字別の世帯数・人口と年齢別人口の取得処理のテスト。"""

from datetime import date

import pytest

from pipelines import town_population as tp

URL = "https://example.test/resource_download/1"
AS_OF = date(2024, 1, 1)


def _table(*rows, header=("町　字　名", "世帯数（世帯）", "人口（人）", "男（人）", "女（人）")):
    return [list(header), *[list(row) for row in rows]]


def _rows():
    return _table(
        ("[本庁]", None, None, None, None),
        ("旭町１丁目", 10, 20, 9, 11),
        ("大字的場※９", "1", "1,002", "501", "501"),
        ("本庁管内　計", 11, 1022, 510, 512),
        ("大字的場④", 2, 3, 1, 1),
        ("霞ケ関地区　計", 2, 3, 1, 1),
        ("合計", 13, 1025, 511, 513),
        (None, None, None, None, None),
        ("※複数の地区で重複している町字集計（再掲）", None, None, None, None),
        ("町　字　名", "世帯数（世帯）", "人口（人）", "男（人）", "女（人）"),
        ("大字的場（※合計）", 3, 1005, 502, 502),
    )


def test_district_table_rows_order_and_names():
    rows = tp.parse_district_table(AS_OF, URL, _rows())
    assert [(r["row_type"], r["street_address"]) for r in rows] == [
        ("市", ""),
        ("地区", "本庁管内"),
        ("町丁", "旭町1丁目"),
        ("町丁", "大字的場"),
        ("地区", "霞ケ関地区"),
        ("町丁", "大字的場"),
    ]
    assert [r["row_order"] for r in rows] == [1, 2, 3, 4, 5, 6]
    assert rows[3]["population_total"] == "1002"
    assert rows[0]["city_code"] == "11201"


@pytest.mark.parametrize(
    ("index", "column", "value", "message"),
    [
        (2, 2, 21, "地区の合計"),
        (7, 1, 14, "市の合計"),
        (11, 2, 1006, "再掲"),
        (2, 3, 30, "男 \\+ 女"),
        (2, 1, "x", "数値として読めない"),
        (0, 2, "世帯", "見出し"),
    ],
)
def test_district_table_stops(index, column, value, message):
    rows = _rows()
    rows[index][column] = value
    with pytest.raises(ValueError, match=message):
        tp.parse_district_table(AS_OF, URL, rows)


def _block(name, ages=(1, 1, 0)):
    cells = [[name, str(a), "0", "0", "0"] for a in range(100)] + [[name, "100以上", "0", "0", "0"]]
    cells[30] = [name, "30", *map(str, ages)]
    return cells + [[name, "合計", *map(str, ages)]]


HEADER = [["町字名", "年齢", "人口", "男", "女"]]


def test_single_ages():
    rows = tp.parse_single_ages(AS_OF, URL, HEADER + _block("旭町１丁目"))
    assert len(rows) == 102
    assert (rows[0]["age_group"], rows[0]["age_from"], rows[0]["population_total"]) == ("総数", "", "1")
    assert (rows[-1]["age_group"], rows[-1]["age_from"], rows[-1]["age_to"]) == ("100歳以上", "100", "")


def test_single_ages_stops():
    with pytest.raises(ValueError, match="行ずつ"):
        tp.parse_single_ages(AS_OF, URL, HEADER + _block("旭町")[1:])
    wrong = _block("旭町")
    wrong[-1] = ["旭町", "合計", "2", "1", "1"]
    with pytest.raises(ValueError, match="年齢の和"):
        tp.parse_single_ages(AS_OF, URL, HEADER + wrong)
    with pytest.raises(ValueError, match="AGE_DUPLICATE_TOWNS"):
        tp.parse_single_ages(AS_OF, URL, HEADER + _block("旭町") + _block("旭町"))


def _standard(day="2025-01-01", total=3):
    header = ["全国地方公共団体コード", "調査年月日", "地域名", "総人口", "男性", "女性"]
    header += [f"{g}の{s}" for g, _, _ in tp.AGE_BANDS for s in ("男性", "女性")] + ["世帯数", "備考"]
    cells = ["0"] * (2 * len(tp.AGE_BANDS))
    cells[0], cells[1] = "1", "2"
    return [header, ["112011", day, "旭町1丁目", str(total), "1", "2", *cells, "2", ""]]


def test_standard():
    population, ages = tp.parse_standard(date(2025, 1, 1), URL, _standard())
    assert [(r["row_type"], r["household_total"], r["population_total"]) for r in population] == [("町丁", "2", "3")]
    assert [a["age_group"] for a in ages][:3] == ["総数", "0-4歳", "5-9歳"]
    assert (len(ages), ages[-1]["age_group"], ages[-1]["age_to"]) == (19, "85歳以上", "")


def test_standard_stops():
    with pytest.raises(ValueError, match="調査年月日"):
        tp.parse_standard(date(2025, 1, 1), URL, _standard(day="2024-01-01"))
    with pytest.raises(ValueError, match="年齢階級の和"):
        tp.parse_standard(date(2025, 1, 1), URL, _standard(total=4))
    renamed = _standard()
    renamed[0][-3] = "90歳以上の女性"
    with pytest.raises(ValueError, match="見出し"):
        tp.parse_standard(date(2025, 1, 1), URL, renamed)


def test_cross_check():
    population, ages = tp.parse_standard(date(2025, 1, 1), URL, _standard())
    tp.cross_check(ages, population)
    with pytest.raises(ValueError, match="町ごとに合いません"):
        tp.cross_check(ages, [dict(population[0], population_total="4")])
    with pytest.raises(ValueError, match="町ごとに合いません"):
        tp.cross_check(ages, [])


def test_license_and_terms():
    cell = '<tr><th scope="row">ライセンス</th><td><span>{}</span></td></tr>'
    tp.check_license(cell.format("PDL1.0（公共データ利用規約第1.0版）"), URL)
    with pytest.raises(RuntimeError, match="ライセンス"):
        tp.check_license(cell.format("CC BY-NC"), URL)
    with pytest.raises(RuntimeError, match="ライセンス"):
        tp.check_license("<p>PDL1.0（公共データ利用規約第1.0版）</p>", URL)
    tp.check_terms("<p>「公共データ利用規約（第1.0版）」<br>（PDL1.0）が適用されています。</p>".replace("「", "").replace("」", ""))
    with pytest.raises(RuntimeError):
        tp.check_terms("<p>利用規約</p>")


def test_redirect_target():
    page = """<meta http-equiv="refresh" content="0;url='{}'" />"""
    good = "https://saitama-data2023.s3.ap-northeast-1.amazonaws.com/a.csv?x=1&amp;y=2"
    assert tp.redirect_target(page.format(good).encode()).endswith("a.csv?x=1&y=2")
    assert tp.redirect_target(b"a,b\n1,2\n") is None
    with pytest.raises(RuntimeError, match="転送先"):
        tp.redirect_target(page.format("https://example.test/a.csv").encode())


def test_listing_prefers_corrected_and_utf8():
    resources = {
        "【川越市】人口統計": [(1, "【川越市】町字別・男女別人口、世帯数"), (2, "【川越市】人口の推移")],
        "【川越市】住民基本台帳人口平成28年1月1日現在": [
            (3, "町字別・年齢別人口(平成28年1月1日現在)UTF-8"),
            (4, "【平成26年7月23日訂正版】町字別・年齢別人口(平成28年1月1日現在)UTF-8"),
            (5, "町字別・男女別人口と世帯数(平成28年1月1日現在)UTF-8"),
            (6, "町字別・男女別人口と世帯数(平成28年1月1日現在)Shift_JIS"),
        ],
        "【川越市】地域・年齢別人口": [(7, "地域・年齢別人口(令和2年1月1日時点)UTF-8")],
    }
    found = tp.listing(resources)
    assert found["monthly"] == 1
    assert found["age"] == {date(2016, 1, 1): 4}
    assert found["pop"] == {date(2016, 1, 1): 5}
    assert found["standard"] == {date(2020, 1, 1): 7}


def _jan(*years):
    return {date(y, 1, 1): y for y in years}


def test_sheet_date():
    assert tp.sheet_date("R8.2") == date(2026, 2, 1)
    with pytest.raises(ValueError):
        tp.sheet_date("Sheet1")


def test_points_fix_the_source_of_january():
    yearly, standard = _jan(2023, 2024, 2025), _jan(2023, 2024, 2025, 2026)
    months = [date(2026, 1, 1), date(2026, 2, 1), date(2026, 3, 1)]
    january = {
        date(2023, 1, 1): "yearly",
        date(2024, 1, 1): "yearly",
        date(2025, 1, 1): "standard",
        date(2026, 1, 1): "standard",
    }
    assert tp.points(yearly, standard, months) == {**january, date(2026, 3, 1): "monthly"}
    # XLSX が翌年の 1 月のシートだけになっても、1 月 1 日の時点は変わらない
    assert tp.points(yearly, standard, [date(2027, 1, 1)]) == january
    # その年の自治体標準の CSV が出ると、古い XLSX の月は使わない
    assert tp.points(yearly, standard | _jan(2027), months) == {**january, date(2027, 1, 1): "standard"}
    with pytest.raises(ValueError, match="1 月 1 日ではない"):
        tp.points(yearly, {date(2026, 4, 1): 1})


def test_names():
    assert tp._name("大字的場※９") == "大字的場"
    assert tp._name("中台１丁目④") == "中台1丁目"
    with pytest.raises(ValueError):
        tp._name("※")
