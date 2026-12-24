"""奈良市の町丁別の世帯数・人口の取得処理のテスト。"""

from datetime import date

import pytest

from pipelines import town_population as tp

URL = "https://example.test/uploaded/attachment/1.xls"
NOTE = "　この表は、住民基本台帳による平成３０年4月1日現在の人口を掲げたものである。"
HEADER = ["町　　名", None, None, "世帯数", "人口", None, None, "町　　名", None, None, "世帯数", "人口", None, None]
SUB_HEADER = [None, None, None, None, "総数", "男", "女"] * 2


def _block(name: str | None = None, *values, district: bool = False) -> list:
    if name is None:
        return [None] * 7
    return ([name, None, None] if district else [None, name, None]) + list(values)


def _sheet(lines: list[tuple[list, list]], note: str = NOTE) -> list[list]:
    return [[None, note], HEADER, SUB_HEADER] + [left + right for left, right in lines]


def _sheets(total: int = 30, male: int = 12, district_total: int = 37) -> list[list[list]]:
    first = _sheet(
        [
            (_block("鼓阪 地区", 16, district_total, 15, 22, district=True), _block("南新町", 4, 5, 2, 3)),
            (_block("都\ue27d町", 10, total, male, 18), _block()),
            (_block("西町", 2, 2, 1, 1), _block()),
            (_block("　資料：市民課", district=True), _block()),
        ]
    )
    second = _sheet(
        [
            (_block("都跡地区", 3, 3, 1, 2, district=True), _block()),
            (_block("南新町", 3.0, 3.0, 1.0, 2.0), _block()),
            ([21.0] + [None] * 6, ["14. 人口"] + [None] * 6),
        ]
    )
    return [first, [[None, "２－７　町別世帯数、人口（つづき）"]] + second]


def test_blocks_are_read_left_to_right_per_page():
    rows = tp.parse_population(2018, URL, _sheets())
    assert [(r["row_type"], r["street_address"], r["population_total"]) for r in rows] == [
        ("地区", "鼓阪地区", "37"),
        ("町丁", "都祁町", "30"),
        ("町丁", "西町", "2"),
        ("町丁", "南新町", "5"),
        ("地区", "都跡地区", "3"),
        ("町丁", "南新町", "3"),
    ]
    assert rows[0]["as_of_date"] == "2018-04-01" and [r["row_order"] for r in rows] == list(range(1, 7))


def test_total_is_fixed_only_when_district_agrees():
    assert tp.parse_population(2018, URL, _sheets(total=20))[1]["population_total"] == "30"
    for sheets in (_sheets(male=13), _sheets(total=20, district_total=27), _sheets(district_total=38)):
        with pytest.raises(ValueError):
            tp.parse_population(2018, URL, sheets)


def test_rejects():
    with pytest.raises(ValueError):
        tp.parse_population(2019, URL, _sheets())
    with pytest.raises(ValueError):
        tp.table_rows([_sheet([(_block("\ue000町", 1, 1, 1, 0), _block())])], URL)
    with pytest.raises(ValueError):
        tp.table_rows([_sheet([(_block("西町", None, None, None, None), _block())])], URL)
    assert tp.table_rows([_sheet([(_block("西町", "－", "－", "－", "－"), _block())])], URL) == [("西町", [0, 0, 0, 0])]
    assert tp.sheet_date(_sheets(), URL) == date(2018, 4, 1)


def _page(links: list[tuple[str, str]], sentence: str = tp.LICENSE_SENTENCE) -> str:
    anchors = "".join(f'<a href="{href}">{label}</a>' for href, label in links)
    return f"<p>{sentence}の下に提供されています。</p>{anchors}"


def test_license_and_links():
    links = [(tp.LICENSE_URL, "ライセンス"), ("/uploaded/attachment/1.xls", "07.町別世帯数、人口 [Excelファイル／1KB]")]
    assert tp.table_url(_page(links), tp.SITE + "/p.html") == tp.SITE + "/uploaded/attachment/1.xls"
    for html in (_page(links, sentence="このページ"), _page(links[1:]), _page(links[:1])):
        with pytest.raises(RuntimeError):
            tp.table_url(html, tp.SITE + "/p.html")
    index = [("/a.html", "奈良市統計書「統計なら」平成28年版(2016年版)"), ("/b.html", "奈良市統計書「統計なら」平成29年版(2017年版)")]
    assert tp.editions(_page(index)) == {2016: tp.SITE + "/a.html", 2017: tp.SITE + "/b.html"}
    with pytest.raises(RuntimeError):
        tp.editions(_page(index[1:]))
