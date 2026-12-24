"""甲府市「住民基本台帳人口・世帯数」の取得処理のテスト。"""

from datetime import date

import pytest

from pipelines import town_population as tp

AS_OF = date(2025, 3, 31)


def _town_rows(header=("町名", "世帯数", "男", "女", "計"), total=(3, 3, 4, 7), label="合　計") -> list[list]:
    """町丁別人口・世帯数の表。値は header の列の順。"""
    values = [
        ("相生１丁目", (1, 1, 2, 3)),
        ("朝日二丁目", (2, 2, 2, 4)),
        ("塔岩町", ("", 0, 0, 0)),
        (label, total),
    ]
    order = [("世帯数", "男", "女", "計").index(name) for name in header[1:]]
    return [list(header)] + [[name] + [row[i] for i in order] for name, row in values]


@pytest.mark.parametrize("header", [("町名", "世帯数", "男", "女", "計"), ("町名", "男", "女", "計", "世帯数")])
def test_parse_town_maps_columns_by_header(header):
    city, towns = tp.parse_town(_town_rows(header), "x")
    assert city == [3, 3, 4, 7]
    assert towns == [("相生1丁目", [1, 1, 2, 3]), ("朝日2丁目", [2, 2, 2, 4]), ("塔岩町", [0, 0, 0, 0])]
    rows = tp.population_rows((city, towns), AS_OF, "u")
    assert [(r["row_order"], r["row_type"], r["street_address"]) for r in rows[:2]] == [
        (1, "市", ""),
        (2, "町丁", "相生1丁目"),
    ]


def test_parse_town_rejects_a_wrong_total():
    with pytest.raises(ValueError, match="合いません"):
        tp.parse_town(_town_rows(total=(4, 3, 4, 7)), "x")


def _age_block(name: str, values: dict[int, tuple]) -> list[list]:
    """町別の年齢の表の 1 町分。0〜60 歳が左、61〜119 歳が右。"""
    rows = [["", "", "", "", "", "", "", "令和7年3月31日現在", ""], [name] + [""] * 8]
    rows.append(["年齢", "男", "女", "合計", "", "年齢", "男", "女", "合計"])
    for i in range(61):
        male, female = values.get(i, (0, 0))
        row = [i, male, female, male + female, ""]
        if i + 61 < 120:
            male, female = values.get(i + 61, (0, 0))
            row += [i + 61, male, female, male + female]
        elif i + 61 == 120:
            row += ["合計", 0, 0, 0]
        else:
            row += [""] * 4
        rows.append(row)
    return rows


def test_parse_age_reads_both_columns():
    rows = _age_block("合計", {0: (1, 2), 119: (1, 0)}) + _age_block("相生１丁目", {60: (3, 4)})
    city, towns = tp.parse_age(rows, AS_OF, "x")
    assert (city[0], city[119], len(city)) == ([1, 2, 3], [1, 0, 1], 120)
    assert towns["相生1丁目"][60] == [3, 4, 7]
    with pytest.raises(ValueError, match="日付"):
        tp.parse_age(rows, date(2024, 3, 31), "x")


def test_match_names_reads_gaiji():
    assert tp.match_names(["上帯\U00102f45町"], ["上帯那町", "下帯那町"]) == {"上帯\U00102f45町": "上帯那町"}
    with pytest.raises(ValueError, match="対応が付きません"):
        tp.match_names(["\U00102f45帯那町"], ["上帯那町", "下帯那町"])


def _ages(**values) -> dict[int, list[int]]:
    """_ages(a0=(男, 女), a1=(男, 女)) の形の年齢の表。"""
    return {int(k[1:]): [m, f, m + f] for k, (m, f) in values.items()}


def _town(**towns) -> tuple:
    rows = [(name, [1, m, f, m + f]) for name, (m, f) in towns.items()]
    return [sum(c) for c in zip(*(v for _, v in rows))], rows


def test_reconcile_clears_the_wrong_town_and_sex():
    city = _ages(a0=(3, 0), a1=(2, 6))
    blocks = {"甲町": _ages(a0=(1, 0), a1=(1, 2)), "乙町": _ages(a0=(0, 0), a1=(2, 4))}
    _, towns = tp.reconcile(blocks, city, _town(甲町=(2, 2), 乙町=(3, 4)), "x")
    assert towns["甲町"] == _ages(a0=(1, 0), a1=(1, 2))
    assert towns["乙町"] == {0: [None, 0, None], 1: [None, 4, None]}


def test_reconcile_does_not_move_a_shift_into_another_town():
    # 全市と町丁別人口は正しく、甲町の年齢は和を保ったまま 1 歳ずれ、丙町は 1 人少ない
    city = _ages(a0=(2, 0), a1=(3, 0), a2=(2, 0))
    town = _town(甲町=(2, 0), 乙町=(2, 0), 丙町=(3, 0))
    shifted = _ages(a0=(0, 0), a1=(1, 0), a2=(1, 0))
    blocks = {"甲町": shifted, "乙町": _ages(a0=(0, 0), a1=(1, 0), a2=(1, 0)), "丙町": _ages(a0=(1, 0), a1=(1, 0))}
    _, towns = tp.reconcile(blocks, city, town, "x")
    assert towns["甲町"] == shifted
    assert [towns["丙町"][a] for a in range(3)] == [[None, 0, None]] * 3


def test_reconcile_stops_when_the_right_towns_exceed_the_city():
    city = _ages(a0=(2, 0), a1=(1, 0), a2=(0, 0))
    blocks = {"甲町": _ages(a0=(0, 0), a1=(2, 0)), "丙町": _ages()}
    with pytest.raises(ValueError, match="全市の表と合いません"):
        tp.reconcile(blocks, city, _town(甲町=(2, 0), 丙町=(1, 0)), "x")


def test_reconcile_stops_when_two_towns_are_wrong_for_a_sex():
    city = _ages(a0=(3, 0), a1=(1, 0))
    blocks = {"甲町": _ages(a0=(1, 0)), "乙町": _ages(a0=(1, 0))}
    with pytest.raises(ValueError, match="同じ性に複数"):
        tp.reconcile(blocks, city, _town(甲町=(2, 0), 乙町=(2, 0)), "x")


def test_reconcile_stops_when_matching_towns_disagree_by_age():
    blocks = {"甲町": _ages(a0=(0, 1), a1=(1, 0)), "乙町": _ages(a0=(1, 1))}
    with pytest.raises(ValueError, match="全市の表と合いません"):
        tp.reconcile(blocks, _ages(a0=(2, 2), a1=(0, 0)), _town(甲町=(1, 1), 乙町=(1, 1)), "x")


def test_reconcile_fills_an_empty_town():
    city = _ages(a0=(1, 1))
    town = _town(甲町=(1, 1), 塔岩町=(0, 0))
    _, towns = tp.reconcile({"甲町": _ages(a0=(1, 1))}, city, town, "x")
    assert towns["塔岩町"] == _ages(a0=(0, 0))


def test_age_rows_keep_totals_and_put_ages_from_100_together():
    city = _ages(a0=(1, 0), a100=(0, 2), a103=(1, 1))
    towns = {"甲町": {a: [None, v[1], None] for a, v in city.items()}}
    rows = tp.age_rows(city, towns, _town(甲町=(2, 3)), AS_OF, "c", "a")
    assert len(rows) == 2 * 102
    values = ("population_total", "population_male", "population_female", "source_url")
    assert [tuple(r[k] for k in values) for r in (rows[0], rows[101])] == [("5", "2", "3", "c"), ("4", "1", "3", "c")]
    assert [tuple(r[k] for k in values) for r in (rows[102], rows[203])] == [("5", "2", "3", "a"), ("", "", "3", "a")]
    assert (rows[203]["age_group"], rows[203]["age_from"], rows[203]["age_to"]) == ("100歳以上", "100", "")


def _page() -> str:
    head = "".join(f"<th>{m}月</th>" for m in range(1, 13))
    cells = ["<td></td>"] * 12
    cells[0] = '<td><a href="/documents/6178/a.pdf">【PDF】</a><a href="/documents/6178/a.xls">【Excel】</a></td>'
    cells[1] = '<td><a href="/documents/6178/a.xls">【</a><a href="/documents/6178/b.xls">Excel】</a></td>'
    table = f"<table><tr>{head}</tr><tr>{''.join(cells)}</tr></table>"
    return (
        "<p>人口</p><p>7</p><p>世帯数</p><p>3</p><p>男</p><p>3</p><p>女</p><p>4</p><p>※令和8年2月1日現在</p>"
        f"<h3>令和8年　町丁別人口・世帯数（各月末日現在）</h3>{table}"
        f"<h3>令和8年　年齢男女別人口（各月末日現在）</h3>{table}"
        "<h3>令和７年　町別・年齢別・男女別人口（令和７年3月末日現在）</h3>"
        '<table><tr><td><a href="/documents/6178/c.xlsx">【Excel】</a></td></tr></table>'
    )


def test_listing_dates_files_by_heading_and_position():
    town, age, city_age = tp.listing(_page())
    assert town == city_age == {
        date(2026, 1, 31): tp.SITE + "/documents/6178/a.xls",
        date(2026, 2, 28): tp.SITE + "/documents/6178/b.xls",
    }
    assert age == {date(2025, 3, 31): tp.SITE + "/documents/6178/c.xlsx"}
    assert tp.page_totals(_page()) == (date(2026, 2, 1), [3, 3, 4, 7])


def test_listing_rejects_an_unknown_heading():
    with pytest.raises(ValueError, match="見出し"):
        tp.listing("<h3>町丁別人口の新しい表</h3>")


def test_select_points():
    points = [date(2015, 12, 31), date(2016, 1, 31), date(2016, 12, 31), date(2017, 5, 31)]
    assert tp._select_points(points) == [date(2015, 12, 31), date(2016, 12, 31), date(2017, 5, 31)]


def test_check_license():
    link = f'<a href="{tp.LICENSE_URL}">CC</a><a href="/k027/p005772.html">人口</a>'
    tp.check_license(f"<p>{tp.LICENSE_SENTENCE}</p>{link}")
    with pytest.raises(RuntimeError):
        tp.check_license(f"<p>{tp.LICENSE_SENTENCE}</p><a href='/x'>人口</a>")
