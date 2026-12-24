"""松江市「町丁別世帯数・人口調表」「町丁別・年齢別人口集計表」の取得処理のテスト。"""

from datetime import date

import pytest

from pipelines import town_population as tp

AS_OF = date(2024, 12, 31)


def _town_rows(label="2024年12月末現在", area=(3, 7, 3, 4), city=(3, 7, 3, 4)) -> list[list]:
    """町丁 3 行（1 行は人口 0）の町丁別世帯数・人口調表。"""
    return [
        ["松江市町丁別世帯数・人口調表", "", "", "", "", ""],
        ["", "", "", label, "", ""],
        ["町　　名", "", "世帯数", "人　　口", "", ""],
        ["", "", "（注2）", "計", "男", "女"],
        ["【総　数】", "", *city],
        ["", "（うち日本人）", 3, 6, 3, 3],
        ["殿町", "", 1, 3, 1, 2],
        ["東本町１丁目", "", "2", "4", "2", "2"],
        ["北陵町", "", 0, 0, 0, 0],
        ["【橋北計】", "", *area],
        ["", "", "", "資料：住民基本台帳", "", ""],
        ["注1）住民基本台帳法の改正により", "", "", "", "", ""],
        ["基本台帳法の適用対象になった", "", "", "", "", ""],
    ]


def test_parse_town_reads_rows():
    city, areas = tp.parse_town(_town_rows(), AS_OF, "x")
    assert city == [3, 7, 3, 4]
    towns = [("殿町", [1, 3, 1, 2]), ("東本町1丁目", [2, 4, 2, 2]), ("北陵町", [0, 0, 0, 0])]
    assert areas == [("橋北", [3, 7, 3, 4], towns)]
    rows = tp.population_rows((city, areas), AS_OF, "u", "x")
    assert [(r["row_order"], r["row_type"], r["street_address"]) for r in rows] == [
        (1, "市", ""),
        (2, "地域", "橋北"),
        (3, "町丁", "殿町"),
        (4, "町丁", "東本町1丁目"),
        (5, "町丁", "北陵町"),
    ]


@pytest.mark.parametrize("label", ["2023年12月末現在", "平成16年12月末現在"])
def test_parse_town_rejects_another_date(label):
    with pytest.raises(ValueError, match="日付"):
        tp.parse_town(_town_rows(label), AS_OF, "x")


def test_parse_town_rejects_a_town_without_values():
    rows = _town_rows()
    rows[6] = ["殿町", "", "", "", "", ""]
    with pytest.raises(ValueError, match="読めません"):
        tp.parse_town(rows, AS_OF, "x")


@pytest.mark.parametrize("area,city", [((3, 8, 3, 4), (3, 7, 3, 4)), ((3, 7, 3, 4), (3, 8, 3, 4))])
def test_population_rows_reject_wrong_sums(area, city):
    tree = tp.parse_town(_town_rows(area=area, city=city), AS_OF, "x")
    with pytest.raises(ValueError, match="合いません"):
        tp.population_rows(tree, AS_OF, "u", "x")


def _age_line(name: str, male: int, female: int) -> list:
    """年齢別の表の 1 行。全員が 0～4歳。"""
    return [name, male, female, male + female] + [0] * 60 + [male, female, male + female]


def _age_rows(*lines: list) -> list[list]:
    header = ["　年齢\r\n町名"]
    for label in [f"{low}～" for low in range(0, 105, 5)] + ["合計"]:
        header += [label, "", ""]
    sub = [""] + ["男", "女", "合計"] + ["男", "女", "計"] * 21
    return [["町丁別・年齢別人口集計表"], ["", "2024年12月末現在"], header, sub, *lines]


def _population() -> list[dict]:
    return tp.population_rows(tp.parse_town(_town_rows(), AS_OF, "x"), AS_OF, "u", "x")


def test_age_rows_follow_the_town_table():
    lines = [_age_line("東本町１丁目", 2, 2), _age_line("殿町", 1, 2), _age_line("総合計", 3, 4)]
    tree = tp.parse_age(_age_rows(*lines), AS_OF, "x")
    rows = tp.age_rows(tree, _population(), AS_OF, "a", "x")
    assert len(rows) == 3 * 22
    assert [(r["row_order"], r["street_address"]) for r in rows[::22]] == [(1, ""), (3, "殿町"), (4, "東本町1丁目")]
    assert [(r["age_group"], r["age_from"], r["age_to"], r["population_total"]) for r in rows[:2]] == [
        ("総数", "", "", "7"),
        ("0～4歳", "0", "4", "7"),
    ]
    assert rows[21]["age_group"] == "100歳以上" and rows[21]["age_to"] == ""


@pytest.mark.parametrize(
    "lines,message",
    [
        ([_age_line("殿町", 1, 2), _age_line("北陵町", 2, 2), _age_line("総合計", 3, 4)], "町丁がありません"),
        ([_age_line("殿町", 3, 4), _age_line("総合計", 3, 4)], "合いません"),
        ([_age_line("新町", 3, 4), _age_line("総合計", 3, 4)], "無い町丁"),
    ],
)
def test_age_rows_reject_a_mismatch(lines, message):
    tree = tp.parse_age(_age_rows(*lines), AS_OF, "x")
    with pytest.raises(ValueError, match=message):
        tp.age_rows(tree, _population(), AS_OF, "a", "x")


def test_parse_listing():
    page = """<h3>統計データ一覧</h3>
    <p><b>【統計タイトル】町丁別世帯数・人口調表</b></p><p>検索結果:21件</p>
    <table><tr><th>No</th></tr>
    <tr><td style="text-align: right;">1</td><td>町丁別世帯数・人口調表（２０２４年１２月）</td><td></td>
    <td><a onclick="window.open(&#39;/data/download/12?count=1&#39;)">x</a></td></tr></table>
    <a data-pagenum="2" href="#">2</a>"""
    assert tp.parse_listing(page, "町丁別世帯数・人口調表") == (21, 2, [(AS_OF, "12")])
    with pytest.raises(ValueError, match="一覧ではありません"):
        tp.parse_listing(page, "町丁別・年齢別人口集計表（５歳刻み）")


class _Listing:
    """一覧のページを返すだけのクライアント。pages はページごとの [(月, ファイルの ID)]。"""

    def __init__(self, count: int, pages: list[list[tuple[int, str]]]) -> None:
        self.count, self.pages = count, pages

    def request(self, url: str, form: dict) -> bytes:
        rows = "".join(
            f"<tr><td>1</td><td>町丁別世帯数・人口調表（2024年{month}月）</td><td></td>"
            f"<td><a onclick=\"window.open('/data/download/{file_id}?count=1')\">x</a></td></tr>"
            for month, file_id in self.pages[form["pagenum"] - 1]
        )
        links = "".join(f'<a data-pagenum="{n}" href="#">{n}</a>' for n in range(1, len(self.pages) + 1))
        page = f"【統計タイトル】町丁別世帯数・人口調表 検索結果:{self.count}件<table>{rows}</table>{links}"
        return page.encode()


def test_listing_reads_every_page():
    client = _Listing(2, [[(12, "12")], [(11, "11")]])
    assert tp.listing(client, *tp.TOWN_TITLE) == {AS_OF: "12", date(2024, 11, 30): "11"}


def test_listing_rejects_two_files_in_a_month():
    client = _Listing(2, [[(12, "12")], [(12, "13")]])
    with pytest.raises(ValueError, match="ファイルが複数あります"):
        tp.listing(client, *tp.TOWN_TITLE)


def test_listing_rejects_a_count_mismatch():
    client = _Listing(3, [[(12, "12")], [(11, "11")]])
    with pytest.raises(ValueError, match="件数が合いません"):
        tp.listing(client, *tp.TOWN_TITLE)


def test_select_points():
    points = [date(2007, 4, 30), date(2015, 11, 30), date(2015, 12, 31), date(2016, 1, 31), date(2016, 6, 30)]
    assert tp._select_points(points) == [date(2007, 4, 30), date(2015, 12, 31), date(2016, 6, 30)]


def test_check_license():
    body = "".join(tp.LICENSE_SENTENCES) + f'<a href="{tp.LICENSE_URL}">CC</a>'
    tp.check_license(body, "u")
    with pytest.raises(RuntimeError):
        tp.check_license(body.replace("非営利、営利問わず", "非営利に限り"), "u")
