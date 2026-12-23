"""宇都宮市「町丁別人口」の取得処理のテスト。"""

from datetime import date

import pytest

from pipelines import town_population as tp
from pipelines.town_population import (
    _check_terms,
    _number,
    _one,
    _resource_date,
    _select_points,
    listing,
    parse_city,
    parse_towns,
)

URL = "https://example.test/dataset/x/resource/0f4b-1a/download/a.csv"
AS_OF = date(2024, 12, 31)
HEAD = "年月日,地区名,町名,世帯数［世帯］,男［人］,女［人］,合計［人］"


def _csv(*lines: str, encoding: str = "utf-8-sig") -> bytes:
    return "\r\n".join(lines).encode(encoding)


def test_parse_towns():
    data = _csv(HEAD, '2024/12/31,本庁,旭１丁目　　,"1,200",800 ,900,"1,700"', ",,,,,,")
    [row] = parse_towns(AS_OF, URL, data)
    assert row["row_type"] == "町丁"
    assert row["row_order"] == 2
    assert row["street_address"] == "旭1丁目"
    assert [row[k] for k in ("household_total", "population_total", "population_male", "population_female")] == [
        "1200",
        "1700",
        "800",
        "900",
    ]


def test_parse_towns_tab_cp932():
    data = _csv(HEAD.replace(",", "\t"), "2024/12/31\t本庁\t旭町\t1\t2\t3\t5", encoding="cp932")
    assert parse_towns(AS_OF, URL, data)[0]["population_total"] == "5"


def test_parse_towns_without_total_column():
    head = "年月日,地区名,町名,世帯［世帯］,男［人］,女［人］"
    [row] = parse_towns(date(2013, 3, 31), URL, _csv(head, "2013/3/31,本庁,旭町,1,2,3"))
    assert row["population_total"] == "5"
    with pytest.raises(ValueError, match="見出し"):
        parse_towns(AS_OF, URL, _csv(head, "2024/12/31,本庁,旭町,1,2,3"))
    with pytest.raises(ValueError, match="見出し"):
        parse_towns(date(2013, 3, 31), URL, _csv(HEAD, "2013/3/31,本庁,旭町,1,2,3,5"))


@pytest.mark.parametrize(
    "line, message",
    [
        ("2024/11/30,本庁,旭町,1,2,3,5", "年月日"),
        ("2024/12/31,,旭町,1,2,3,5", "地区名"),
        ("2024/12/31,本庁,旭\ue92e町,1,2,3,5", "名前"),
        ("2024/12/31,本庁,旭町,x,2,3,5", "数値"),
        ("2024/12/31,本庁,旭町,,2,3,5", "数値"),
        ("2024/12/31,本庁,旭町,1,2,3", "列の数"),
    ],
)
def test_parse_towns_rejects(line, message):
    with pytest.raises(ValueError, match=message):
        parse_towns(AS_OF, URL, _csv(HEAD, line))


def test_name_correction_must_exist():
    head = HEAD.replace("世帯数", "世帯")
    as_of = date(2019, 3, 31)
    [row] = parse_towns(as_of, URL, _csv(head, "2019/3/31,瑞穂野,平\ue92e町,1,2,3,5"))
    assert row["street_address"] == "平塚町"
    with pytest.raises(ValueError, match="原典にありません"):
        parse_towns(as_of, URL, _csv(head, "2019/3/31,瑞穂野,平塚町,1,2,3,5"))


def test_skip_row_must_exist():
    head = HEAD.replace("世帯数", "世帯")
    as_of = date(2016, 3, 31)
    town = "2016/3/31,本庁,旭町,1,2,3,5"
    assert len(parse_towns(as_of, URL, _csv(head, town, "2016/3/31,,,,,,"))) == 1
    with pytest.raises(ValueError, match="原典にありません"):
        parse_towns(as_of, URL, _csv(head, town))


def test_parse_city():
    head = "年,月,世帯数［世帯］,総人口［人］,男［人］,女［人］"
    city = parse_city(URL, _csv(head, "2024,2,10,5,2,3", "2024,3,,,,"))
    assert city == {date(2024, 2, 29): (10, 5, 2, 3)}
    with pytest.raises(ValueError, match="2 つ"):
        parse_city(URL, _csv(head, "2024,2,10,5,2,3", "2024,2,10,5,2,3"))
    with pytest.raises(ValueError, match="見出し"):
        parse_city(URL, _csv(head.replace("男", "女"), "2024,2,10,5,2,3"))


def test_resource_date():
    assert _resource_date("町丁別人口 (令和5年2月末)") == date(2023, 2, 28)
    assert _resource_date("町丁別人口（平成24年3月末現在）") == date(2012, 3, 31)
    with pytest.raises(ValueError):
        _resource_date("町丁別人口")


def test_listing_prefers_monthly_and_keeps_duplicates():
    def resource(name, url):
        return {"name": name, "url": url}

    files = listing(
        [resource("令和5年3月末", "m")],
        [resource("令和5年3月末現在", "p"), resource("令和4年3月末現在", "a"), resource("令和4年3月末現在", "b")],
    )
    assert _one(files, date(2023, 3, 31))["url"] == "m"
    with pytest.raises(RuntimeError, match="2 件"):
        _one(files, date(2022, 3, 31))


def test_select_points():
    points = [date(2021, 3, 31), date(2022, 3, 31), date(2022, 4, 30), date(2022, 12, 31), date(2023, 1, 31), date(2023, 2, 28)]
    assert _select_points(points) == [date(2021, 3, 31), date(2022, 3, 31), date(2022, 12, 31), date(2023, 2, 28)]


def test_number():
    assert _number(" 1,234 ", "w") == 1234
    for value in ("1,23", "-1", "1.5"):
        with pytest.raises(ValueError):
            _number(value, "w")


def test_check_terms():
    _check_terms("<p>特段の記載が無い限り <a>公共データ利用規約（第1.0 版）（PDL1.0） </a>が適用されています。</p>")
    with pytest.raises(RuntimeError):
        _check_terms("<p>無断転載を禁じます</p>")


def test_package_license(monkeypatch):
    monkeypatch.setattr(tp, "_get", lambda url: b'{"success": true, "result": {"license_id": "notspecified"}}')
    with pytest.raises(RuntimeError, match="ライセンス"):
        tp._package(tp.MONTHLY)
