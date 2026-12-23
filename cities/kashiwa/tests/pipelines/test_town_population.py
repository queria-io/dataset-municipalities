"""柏市の町丁別の世帯数・人口と年齢別人口の取得処理のテスト。"""

from datetime import date

import pytest

from pipelines import town_population as tp

URL = "https://example.test/documents/x.csv"


def _csv(rows: list[list], encoding: str = "utf-8-sig") -> bytes:
    return "".join(",".join(f'"{c}"' for c in row) + "\r\n" for row in rows).encode(encoding)


def _monthly(day: str = "2025-12-31", total: tuple = ("1,300", "600", "700", "500"), towns=None) -> bytes:
    towns = towns or [("1040", "あかね町", "1,000", "450", "550", "400"), ("1081", "東１丁目", "300", "150", "150", "100")]
    rows = [tp.POPULATION_HEADER, [day, "0", "総数", *total]]
    return _csv(rows + [[day, *town] for town in towns])


def _age_row(name: str, male: int, female: int, household: int, day: str) -> list:
    ages = [0, 0] * len(tp.AGE_GROUPS)
    ages[0], ages[-1] = male, female
    return ["122173", "1", "千葉県", "柏市", day, name, male + female, male, female, *ages, household, ""]


def _age(day: str = "2021-03-31", towns=(("東１丁目", 10, 20, 12), ("布瀬新田", 0, 0, 0))) -> bytes:
    return _csv([tp.AGE_HEADER] + [_age_row(*town, day) for town in towns], "cp932")


def test_monthly_city_and_towns():
    rows = tp.parse_population(date(2025, 12, 31), URL, _monthly())
    assert [(r["row_type"], r["street_address"], r["population_total"]) for r in rows] == [
        ("市", "", "1300"),
        ("町丁", "あかね町", "1000"),
        ("町丁", "東1丁目", "300"),
    ]
    assert rows[0]["household_total"] == "500" and rows[0]["city_code"] == "12217"


@pytest.mark.parametrize(
    "data",
    [
        _monthly(total=("1,301", "601", "700", "500")),
        _monthly(total=("1,300", "601", "700", "500")),
        _monthly(day="2025-11-30"),
        _monthly(towns=[("1", "東1丁目", "1300", "600", "700", "500"), ("2", "東１丁目", "0", "0", "0", "0")]),
        _monthly(towns=[("1", "あ", "-", "600", "700", "500")]),
    ],
)
def test_monthly_rejects(data):
    with pytest.raises(ValueError):
        tp.parse_population(date(2025, 12, 31), URL, data)


def test_date_typo_is_required():
    assert tp.parse_population(date(2021, 12, 31), URL, _monthly(day="2022-12-31"))[0]["as_of_date"] == "2021-12-31"
    with pytest.raises(ValueError):
        tp.parse_population(date(2021, 12, 31), URL, _monthly(day="2021-12-31"))


def test_age_rows_and_population():
    rows = tp.parse_age(date(2021, 3, 31), URL, _age())
    assert len(rows) == 2 * 19
    assert rows[0]["age_group"] == "総数" and rows[0]["population_total"] == "30" and rows[0]["age_from"] == ""
    assert rows[18]["age_group"] == "85歳以上" and rows[18]["age_to"] == ""
    town = tp.population_from_age(date(2021, 3, 31), URL, _age(day="2021/3/31"))[0]
    assert (town["row_type"], town["street_address"], town["household_total"], town["population_total"]) == (
        "町丁",
        "東1丁目",
        "12",
        "30",
    )


def test_missing_households(monkeypatch):
    data = _age(towns=(("東１丁目", 10, 20, 0),))
    with pytest.raises(ValueError):
        tp.population_from_age(date(2021, 3, 31), URL, data)
    monkeypatch.setitem(tp.AGE_HOUSEHOLDS_MISSING, date(2021, 3, 31), frozenset({"東1丁目"}))
    assert tp.population_from_age(date(2021, 3, 31), URL, data)[0]["household_total"] == ""
    with pytest.raises(ValueError):
        tp.population_from_age(date(2021, 3, 31), URL, _age())


def _page(links: list[tuple[str, str]], sentence: str = tp.PAGE_SENTENCE) -> str:
    anchors = "".join(f'<a href="{href}">{label}</a>' for href, label in links)
    return f'<p>{sentence}。</p><a href="{tp.ABOUT_PATH}#riyoukiuyaku">利用規約</a>{anchors}'


def test_listing_dates():
    monthly = tp.listing(_page([("/d/a.csv", "令和8年11月末（CSV：16KB）")]), tp.POPULATION_PAGE, age=False)
    assert monthly == {date(2026, 11, 30): tp.SITE + "/d/a.csv"}
    age = tp.listing(
        _page([("/d/b.csv", "平成28年4月（CSV：50KB）"), ("/d/c.csv", "令和元年10月（CSV：52KB）")]), tp.AGE_PAGE, age=True
    )
    assert sorted(age) == [date(2016, 3, 31), date(2019, 9, 30)]
    with pytest.raises(RuntimeError):
        tp.listing(_page([("/d/a.csv", "最新（CSV：16KB）")]), tp.POPULATION_PAGE, age=False)


def test_license_checks():
    page = _page([])
    tp.check_data_page(page, tp.POPULATION_PAGE)
    with pytest.raises(RuntimeError):
        tp.check_data_page(_page([], sentence="このページ"), tp.POPULATION_PAGE)
    about = '<a href="/documents/3758/t.pdf">柏市オープンデータ利用規約（PDF：153KB）</a>'
    assert tp.terms_url(about) == tp.SITE + "/documents/3758/t.pdf"
    tp.check_terms("「クリエイティブ・コモン ズ・ライセンス 表示 4.0 国際」商用利 用も可能です。", "u")
    with pytest.raises(RuntimeError):
        tp.check_terms("クリエイティブ・コモンズ・ライセンス表示4.0国際", "u")


def test_select_points():
    points = [date(2015, 9, 30), date(2016, 3, 31), date(2016, 9, 30), date(2016, 12, 31), date(2017, 5, 31)]
    assert tp.select_points(points) == [date(2016, 3, 31), date(2016, 12, 31), date(2017, 5, 31)]
    # 同じ近さなら早いほう
    assert tp.select_points([date(2015, 12, 31), date(2016, 1, 2), date(2016, 6, 30)])[0] == date(2015, 12, 31)


def test_latest_file_with_wrong_date_is_skipped():
    monthly = {date(2021, 12, 31): "typo", date(2026, 10, 31): "oct", date(2026, 11, 30): "nov"}
    files = {"oct": _monthly(day="2026/10/31"), "nov": _monthly(day="2026-10-31")}
    points = tp.population_points(monthly, {}, files.__getitem__)
    assert [p[0] for p in points] == [date(2021, 12, 31), date(2026, 10, 31)]
    files["oct"] = _monthly(day="2026-09-30")
    with pytest.raises(RuntimeError):
        tp.population_points(monthly, {}, files.__getitem__)
    with pytest.raises(RuntimeError):
        tp.population_points({date(2026, 10, 31): "oct"}, {}, files.__getitem__)
