"""青森市の町丁別人口の取得処理のテスト。"""

from datetime import date

import pytest

from pipelines import town_population as tp

PAGE = "https://example.test/dir/1.html"


def _csv(*lines: str, encoding: str = "utf-8-sig") -> bytes:
    return "\r".join(lines).encode(encoding)


def _link(href: str, label: str) -> str:
    return f'<a class="x" href="{href}">住所別人口集計表（{label}時点） （CSV 1KB）</a>'


def test_listing():
    page = "".join(
        [
            _link("../_page_/h25-12.csv", "平成25年12月末"),
            _link("../_page_/r08-01.csv", "令和8年1月1日"),
            _link("../_page_/5dan-r08-01-jp.csv", "令和8年1月1日"),
        ]
    )
    files = tp.listing({PAGE: page})
    assert sorted(files) == [date(2013, 12, 31), date(2026, 1, 1)]
    assert tp._only_file(files, date(2026, 1, 1)) == ("https://example.test/_page_/r08-01.csv", PAGE)


@pytest.mark.parametrize(
    "links, message",
    [
        ([("a/h24-8.csv", "平成24年8月末"), ("a/h22-8.csv", "平成24年8月末")], "複数"),
        ([("a/h24-10.csv", "平成23年10月末")], "年月"),
    ],
)
def test_only_file_rejects(links, message):
    files = tp.listing({PAGE: "".join(_link(*link) for link in links)})
    with pytest.raises(ValueError, match=message):
        tp._only_file(files, next(iter(files)))


def test_check_license():
    page = (
        "<p>この <span>作品</span> は <a href=\"https://creativecommons.org/licenses/by/4.0/\">"
        "クリエイティブ・コモンズ 表示 4.0 国際 ライセンス</a>の下に提供されています。</p>"
    )
    tp.check_license(page, PAGE)
    with pytest.raises(RuntimeError, match="ライセンス"):
        tp.check_license(page.replace("/by/4.0/", "/by-nc/4.0/"), PAGE)


def test_select_points():
    points = [date(2007, 3, 31), date(2013, 12, 31), date(2014, 1, 31), date(2015, 1, 1), date(2015, 3, 1)]
    assert tp._select_points(points) == [date(2007, 3, 31), date(2013, 12, 31), date(2015, 1, 1), date(2015, 3, 1)]


def test_parse_town_old_and_new_columns():
    old = _csv("コード,住所,世帯数[世帯],男性人数[人],女性人数[人]", "101,大字八重田字矢作,1,0,1")
    assert tp.parse_town(old, "x") == [("101", "大字八重田字矢作", 1, 0, 1)]
    head = (
        "コード,住所,日本人世帯数〔世帯〕,外国人世帯数〔世帯〕,混合世帯数〔世帯〕,"
        "日本人男性人数〔人〕,日本人女性人数〔人〕,外国人男性人数〔人〕,外国人女性人数〔人〕"
    )
    new = _csv(head, '003010,浪打１丁目　,"1,002 ",3,1,"1,019",900,2,1', ",,,,,,,,", encoding="cp932")
    assert tp.parse_town(new, "x") == [("3010", "浪打1丁目", 1006, 1021, 901)]


@pytest.mark.parametrize(
    "lines, message",
    [
        (["101,甲,1,0,1", "101,乙,1,0,1"], "住所コード"),
        (["101,甲,1,0,1", "102,甲,1,0,1"], "住所"),
        (["101,甲,1,0,X"], "人数"),
    ],
)
def test_parse_town_rejects(lines, message):
    with pytest.raises(ValueError, match=message):
        tp.parse_town(_csv("コード,住所,世帯数[世帯],男性人数[人],女性人数[人]", *lines), "x")


def _age_file(*rows: tuple) -> bytes:
    head = ",".join(["住所コード", "住所", *(f"年齢範囲{a}歳～{a + 4}歳[人]" for a in range(0, 100, 5)), "年齢範囲100歳～[人]"])
    lines = [f"{code},甲,{young},{','.join(['0'] * 19)},{old},{households}" for code, young, old, households in rows]
    return _csv(head + ",世帯数[世帯]", *lines)


def test_age_rows():
    towns = [("101", "大字甲", 2, 1, 2)]
    # 同じコードの行が 2 つあるときは、世帯数と人口の CSV と合う行を使う
    ages = tp.parse_age(_age_file(("101", 2, 1, 2), ("101", 3, 1, 3)), "x")
    rows = tp.age_rows(towns, ages, date(2017, 1, 1), "u")
    assert len(rows) == 22
    assert {row["street_address"] for row in rows} == {"大字甲"}
    assert [rows[i]["population_total"] for i in (0, 1, -1)] == ["3", "2", "1"]
    assert (rows[-1]["age_group"], rows[-1]["age_from"], rows[-1]["age_to"]) == ("100歳以上", "100", "")


@pytest.mark.parametrize(
    "rows, message",
    [
        ([("101", 2, 2, 2)], "合いません"),
        ([("101", 2, 1, 3)], "合いません"),
        ([("102", 2, 1, 2)], "住所コード"),
    ],
)
def test_age_rows_rejects(rows, message):
    with pytest.raises(ValueError, match=message):
        tp.age_rows([("101", "甲", 2, 1, 2)], tp.parse_age(_age_file(*rows), "x"), date(2017, 1, 1), "u")


def test_age_rows_rejects_two_matching_rows():
    # 同じコードの 2 行の世帯数と人数の計がどちらも合い、年齢の内訳が違う
    ages = tp.parse_age(_age_file(("101", 2, 1, 2), ("101", 1, 2, 2)), "x")
    with pytest.raises(ValueError, match="合いません"):
        tp.age_rows([("101", "甲", 2, 1, 2)], ages, date(2017, 1, 1), "u")


def test_download_stops_when_latest_points_differ(tmp_path, monkeypatch):
    license_text = (
        '<a href="https://creativecommons.org/licenses/by/4.0/">'
        "この作品はクリエイティブ・コモンズ 表示 4.0 国際 ライセンスの下に提供されています。</a>"
    )

    def get(url):
        month = 11 if url in tp.TOWN_PAGES else 10
        return (license_text + _link(f"r08-{month}.csv", f"令和8年{month}月1日")).encode()

    monkeypatch.setattr(tp, "_get", get)
    with pytest.raises(RuntimeError, match="最新の時点が違います"):
        tp.download_town_population(str(tmp_path))
    assert not list(tmp_path.glob("*.ndjson"))
