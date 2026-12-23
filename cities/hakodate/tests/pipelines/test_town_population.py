"""函館市「町別人口表」「町別5歳階級別人口表」の取得処理のテスト。"""

from datetime import date

import pytest

from pipelines import town_population as tp

AS_OF = date(2024, 12, 31)


def _town_rows(label="(令和6年(2024年)12月末日現在)", subtotal=(3, 7, 3, 4), city=(3, 7, 3, 4)) -> list[list]:
    """2 段組みの町別人口表。左の段に町丁 2 行、右の段に支所の行と全市の行がある。"""
    return [
        ["１．住民基本台帳による人口"] + [""] * 9,
        [""] * 7 + [label, "", ""],
        ["町　　名", "世帯数", "人　　口", "", "", "町　　名", "世帯数", "人　　口", "", ""],
        ["", "", "計", "男", "女", "", "", "計", "男", "女"],
        ["入  舟  町", 1, 3, 1, 2, "本　　庁", "", "", "", ""],
        ["港町１丁目", 2, 4, 2, 2, "管　内　分", *subtotal],
        ["", "", "", "", "", "計", *city],
        ["", "", "", "", "", "うち外国人", 1, 1, 1, 0],
    ]


def test_parse_town_reads_columns_in_order():
    city, branches = tp.parse_town(_town_rows(), AS_OF, "x")
    assert city == [3, 7, 3, 4]
    assert branches == [("本庁", [3, 7, 3, 4], [("入舟町", [1, 3, 1, 2]), ("港町1丁目", [2, 4, 2, 2])])]
    rows = tp.population_rows((city, branches), AS_OF, "u", "x")
    assert [(r["row_order"], r["row_type"], r["street_address"]) for r in rows] == [
        (1, "市", ""),
        (2, "支所", "本庁"),
        (3, "町丁", "入舟町"),
        (4, "町丁", "港町1丁目"),
    ]


def test_parse_town_rejects_another_date():
    with pytest.raises(ValueError, match="日付"):
        tp.parse_town(_town_rows("平成16年12月末現在"), AS_OF, "x")


@pytest.mark.parametrize("subtotal,city", [((3, 8, 3, 4), (3, 7, 3, 4)), ((3, 7, 3, 4), (3, 8, 3, 4))])
def test_population_rows_reject_wrong_sums(subtotal, city):
    tree = tp.parse_town(_town_rows(subtotal=subtotal, city=city), AS_OF, "x")
    with pytest.raises(ValueError, match="合いません"):
        tp.population_rows(tree, AS_OF, "u", "x")


def _age_line(name: str, bands: list[int]) -> list:
    """年齢別の表の 1 行。bands は 0～4歳から 90以上までの 19 個。"""
    row = [""] * 27
    row[0] = name
    row[1] = sum(bands)
    row[2], row[7], row[19] = sum(bands[:3]), sum(bands[3:13]), sum(bands[13:])
    row[4:7], row[9:19], row[21:27] = bands[:3], bands[3:13], bands[13:]
    return row


def _age_rows(bands: list[int]) -> list[list]:
    header = list(tp._AGE_HEADER)
    percent = [""] * 27
    percent[1] = "（100.0）"
    label = ["本　庁", "（100.0）"] + [""] * 25
    return [header, percent, _age_line("総　数", bands), label, _age_line("管内計", bands), _age_line("入 舟 町", bands)]


def test_age_rows_match_the_town_table():
    bands = [0] * 19
    bands[0], bands[18] = 4, 3
    tree = tp.parse_age(_age_rows(bands), "x")
    population = tp.population_rows(
        ([1, 7, 3, 4], [("本庁", [1, 7, 3, 4], [("入舟町", [1, 7, 3, 4])])]), AS_OF, "u", "x"
    )
    rows = tp.age_rows({"総数": tree}, population, AS_OF, "a", "x")
    assert len(rows) == 3 * 20
    assert [(r["age_group"], r["age_from"], r["age_to"], r["population_total"]) for r in rows[:2]] == [
        ("総数", "", "", "7"),
        ("0～4歳", "0", "4", "4"),
    ]
    assert rows[19]["age_group"] == "90歳以上" and rows[19]["age_to"] == "" and rows[19]["population_total"] == "3"
    assert {r["population_male"] for r in rows} == {""}

    male, female = [0] * 19, [0] * 19
    male[18], female[0] = 3, 4
    trees = {"総数": tree, "男": tp.parse_age(_age_rows(male), "x"), "女": tp.parse_age(_age_rows(female), "x")}
    rows = tp.age_rows(trees, population, AS_OF, "a", "x")
    assert (rows[0]["population_male"], rows[0]["population_female"]) == ("3", "4")

    population[2]["population_total"] = "8"
    with pytest.raises(ValueError, match="町別人口表"):
        tp.age_rows({"総数": tree}, population, AS_OF, "a", "x")


def test_listing():
    past = (
        '<a href="file_contents/2015020600084_hk_docs_2015020600084_files_tyoubetu14.xls">町別</a>'
        '<a href="file_contents/2015020600084_hk_docs_2015020600084_files_tyoubetunenrei14.xls">年齢</a>'
        '<a href="file_contents/2015020600084_hk_docs_2015020600084_files_nenrei14.xls">全市</a>'
    )
    current = '<a href="file_contents/0801.xls">1月</a><a href="file_contents/0804_syuusei.xls">4月</a>'
    town, age = tp.listing(current, past)
    assert set(town) == set(age)
    assert len(town) == 14 and date(2002, 2, 28) in town
    assert town[date(2026, 4, 30)]["url"] == tp.SITE + "/docs/2015020600107/file_contents/0804_syuusei.xls"
    assert age[date(2002, 1, 31)]["url"].endswith("tyoubetunenrei14.xls")
    with pytest.raises(ValueError, match="複数"):
        tp.listing(current + '<a href="file_contents/0804.xls">4月</a>', past)


def test_select_points():
    points = [date(2002, 1, 31), date(2002, 12, 31), date(2003, 6, 30), date(2003, 12, 31), date(2004, 11, 30)]
    assert tp._select_points(points) == [date(2002, 1, 31), date(2002, 12, 31), date(2003, 12, 31), date(2004, 11, 30)]


@pytest.mark.parametrize("wrong", [date(2023, 12, 31), date(2024, 11, 30)])
def test_download_stops_on_a_wrong_point(wrong, tmp_path, monkeypatch):
    """原典の数値が合わない時点があれば、最新の時点でも止まり、何も出力しない。"""
    files = {d: {"url": f"u/{d}.xls", "page": "p", "year": d.year, "monthly": False} for d in (date(2023, 12, 31), date(2024, 11, 30))}

    def parse_point(as_of, *args):
        if as_of == wrong:
            raise ValueError("支所の和が全市の行と合いません")
        return [], []

    monkeypatch.setattr(tp, "_get", lambda url: b"")
    monkeypatch.setattr(tp, "check_license", lambda page, url: None)
    monkeypatch.setattr(tp, "listing", lambda current, past: (files, files))
    monkeypatch.setattr(tp, "_fetch_file", lambda url, path, cached: path.write_bytes(b"") or "downloaded")
    monkeypatch.setattr(tp, "read_book", lambda data: {})
    monkeypatch.setattr(tp, "parse_point", parse_point)
    with pytest.raises(ValueError, match="合いません"):
        tp.download_town_population(str(tmp_path))
    assert not list(tmp_path.glob("*.ndjson"))


def test_check_license():
    page = f'<p><a href="{tp.LICENSE_URL}">このページの本文とデータは クリエイティブ・コモンズ 表示 2.1 日本ライセンスの下に提供されています。</a></p>'
    tp.check_license(page, "u")
    with pytest.raises(RuntimeError):
        tp.check_license(page.replace("表示 2.1", "表示-非営利 2.1"), "u")
