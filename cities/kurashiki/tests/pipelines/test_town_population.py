"""倉敷市「町名別5歳区切り人口」の取得処理のテスト。"""

from datetime import date

import pytest

from pipelines import town_population as tp

AS_OF = date(2024, 12, 31)


def _line(name: str, households: int, male: int, female: int, groups: int = 16, right: bool = False) -> str:
    ages = [male + female] + [0] * (groups - 1)
    cells = [name + "　　", str(households), str(male), str(female), f'"{male + female:,} "', *map(str, ages)]
    return ",".join(cells + ([name] if right else []))


def _csv(groups: int = 16, right: bool = False, date_label: str = "（令和6年12月末現在）", village: int = 4) -> bytes:
    bands = tp.AGE_BANDS_75 if groups == 16 else tp.AGE_BANDS_100
    header = ["区分", "世帯数", "男", "女", "計"] + [f"{low}～{high}" if high is not None else f"{low}以上" for _, low, high in bands]
    line = lambda *args: _line(*args, groups=groups, right=right)  # noqa: E731
    return "\r\n".join(
        [
            f",,,,,人口統計　,,{date_label},",
            ",".join(header + (["区分"] if right else [])),
            line("東町", 1, 1000, 2),
            line("　東地区", 1, 1000, 2),
            line("　　倉敷地区", 1, 1000, 2),
            line("真備町妹", 2, 1, 3),
            line("　　真備地区", 2, 1, village - 1),
            line("　　倉敷市合計", 3, 1001, village + 1),
            "\x1a",
        ]
    ).encode("cp932")


@pytest.mark.parametrize("groups,right", [(16, False), (21, True)])
def test_parse_point_orders_totals_before_details(groups, right):
    population, by_age = tp.parse_point(_csv(groups, right), AS_OF, "u")
    assert [(r["row_order"], r["row_type"], r["street_address"], r["population_total"]) for r in population] == [
        (1, "市", "", "1006"),
        (2, "地区", "倉敷地区", "1002"),
        (3, "小地区", "東地区", "1002"),
        (4, "町丁", "東町", "1002"),
        (5, "地区", "真備地区", "4"),
        (6, "町丁", "真備町妹", "4"),
    ]
    assert len(by_age) == 6 * (groups + 1)
    assert (by_age[0]["age_group"], by_age[0]["age_from"], by_age[0]["population_male"]) == ("総数", "", "")
    top = by_age[groups]
    assert (top["age_group"], top["age_to"]) == ("75歳以上" if groups == 16 else "100歳以上", "")


def test_parse_point_rejects_another_date():
    with pytest.raises(ValueError, match="日付"):
        tp.parse_point(_csv(date_label="（令和5年12月末現在）"), AS_OF, "u")


def test_parse_point_rejects_wrong_sums():
    with pytest.raises(ValueError, match="合いません"):
        tp.parse_point(_csv(village=5), AS_OF, "u")


def test_listing():
    page = '<a href="../x/t0612.csv" target="_blank">令和6年12月末現在 （CSV）<img alt="x"></a><a href="t1312.csv">平成13年12月末現在</a>'
    files = tp.listing(page, "https://example.jp/a/b.html")
    assert files[date(2024, 12, 31)]["url"] == "https://example.jp/x/t0612.csv"
    assert date(2001, 12, 31) in files
    with pytest.raises(ValueError, match="複数"):
        tp.listing(page + '<a href="y.csv">令和6年12月末現在</a>', "https://example.jp/a/b.html")


def test_select_points():
    points = [date(2001, 6, 30), date(2001, 9, 30), date(2001, 12, 31), date(2002, 9, 30), date(2002, 12, 31), date(2003, 3, 31)]
    assert tp._select_points(points) == [date(2001, 6, 30), date(2001, 12, 31), date(2002, 12, 31), date(2003, 3, 31)]


def test_check_license():
    page = (
        f'<p>資料は住民基本台帳人口です。</p><p><a href="{tp.LICENSE_URL}" rel="license">クリエイティブ・コモンズ 表示 4.0 国際 ライセンス</a>'
        "の下に提供されています。</p>"
    )
    tp.check_license(page, "u")
    for broken in (page.replace("表示 4.0", "表示-非営利 4.0"), page.replace("住民基本台帳", "推計")):
        with pytest.raises(RuntimeError):
            tp.check_license(broken, "u")
