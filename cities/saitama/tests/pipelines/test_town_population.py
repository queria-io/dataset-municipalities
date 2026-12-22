"""さいたま市「町名別人口表（時系列結果）」「町丁字別年齢別人口」（CSV）の取得処理のテスト。"""

import json
from datetime import date

import pytest
from pipelines import town_population as tp
from pipelines.town_population import (
    AGE_GROUPS,
    WARD_CODES,
    _age_group,
    _as_of_year,
    _dataset_resources,
    _datasets,
    _number,
    _resource_download,
    _select_points,
    _town_name,
    download_town_population,
    parse_age,
    parse_series,
)

URL = "https://example.test/series.csv"
WARDS = list(WARD_CODES)

SERIES_HEADER = "区名,町名,時点,人口総数,男,女,世帯数"
AGE_HEADER = "年,区名,町（丁）字名,年齢,総数,男,女"


def series_csv(dates=("2013/1/1", "2013/2/1"), skip=(), extra=()) -> bytes:
    """10 区が各 1 つの町丁を持つ時系列の CSV。西区には丁目の町丁を足す。"""
    lines = [SERIES_HEADER]
    for as_of in dates:
        for ward in WARDS:
            if (as_of, ward) in skip:
                continue
            lines.append(f"{ward},大字飯田,{as_of},30,10,20,12")
        lines.append(f"西区,西大宮１丁目,{as_of},3,1,2,2")
    lines.extend(extra)
    return ("\ufeff" + "\n".join(lines) + "\n").encode("utf-8")


def age_lines(ward="西区", town="大字飯田", skip=()) -> list[str]:
    labels = [str(age) for age in range(100)] + ["100~", "不詳"]
    return [
        f"2026,{ward},{town},{label},1,0,1" for label in labels if label not in skip
    ]


def age_csv(extra_lines=(), skip=(), wards=WARDS) -> bytes:
    lines = [AGE_HEADER]
    for ward in wards:
        lines.extend(age_lines(ward, skip=skip))
    lines.extend(extra_lines)
    return ("\ufeff" + "\n".join(lines) + "\n").encode("utf-8")


def test_number_reads_digits_and_stops_on_anything_else():
    assert _number("1,234", "x") == 1234
    assert _number("１２", "x") == 12
    assert _number("0", "x") == 0
    for bad in ("", "-", "X", "1.5", "あ"):
        with pytest.raises(ValueError):
            _number(bad, "x")


def test_town_name_removes_spaces_and_makes_digits_half_width_but_keeps_other_spellings():
    assert _town_name("西大宮１丁目") == "西大宮1丁目"
    assert _town_name("大字 飯田\u3000") == "大字飯田"
    # 「ヶ」と「ケ」の違いは原典のまま
    assert _town_name("大字三ヶ島") == "大字三ヶ島"
    assert _town_name("大字三ケ島") == "大字三ケ島"


def test_age_group_reads_single_ages_the_open_group_and_the_unknown():
    assert _age_group("0", "x") == ("0歳", 0, 0)
    assert _age_group("99", "x") == ("99歳", 99, 99)
    assert _age_group("100~", "x") == ("100歳以上", 100, None)
    assert _age_group("100～", "x") == ("100歳以上", 100, None)
    assert _age_group("不詳", "x") == ("年齢不詳", None, None)
    for bad in ("100", "総数", "0~4", ""):
        with pytest.raises(ValueError):
            _age_group(bad, "x")


def test_select_points_keeps_the_point_nearest_to_each_january_first_and_the_latest():
    points = [date(2012, 8, 1), date(2012, 12, 1), date(2013, 1, 1), date(2013, 2, 1)]
    points += [
        date(2014, 1, 1),
        date(2014, 2, 1),
        date(2015, 3, 1),
        date(2015, 12, 1),
        date(2016, 6, 1),
    ]
    # 2012 は 2012-08-01（213 日）しか無く 183 日を超えるので無し。2013・2014 は 1 月 1 日。
    # 2015 は 2015-03-01（59 日）より 2014-12 が無いので 2015-03-01。2016 は 2015-12-01（31 日）。最新の 2016-06-01 も残す
    assert _select_points(points) == [
        date(2013, 1, 1),
        date(2014, 1, 1),
        date(2015, 3, 1),
        date(2015, 12, 1),
        date(2016, 6, 1),
    ]
    # 2013 年の 1 月 1 日から前後 31 日で同じ近さの 2012-12-01 と 2013-02-01 は、早い 2012-12-01 を選ぶ（最新の 2013-02-01 も残す）
    assert _select_points([date(2012, 12, 1), date(2013, 2, 1)]) == [
        date(2012, 12, 1),
        date(2013, 2, 1),
    ]


def test_parse_series_builds_one_row_per_town_and_point_in_source_order():
    by_date = parse_series(series_csv(), URL)
    assert list(by_date) == [date(2013, 1, 1), date(2013, 2, 1)]
    rows = by_date[date(2013, 1, 1)]
    assert len(rows) == 11
    assert rows[0] == {
        "year": "2013",
        "as_of_date": "2013-01-01",
        "row_order": 1,
        "city_code": "11101",
        "city_and_county": "西区",
        "row_type": "町丁",
        "street_address": "大字飯田",
        "household_total": "12",
        "population_total": "30",
        "population_male": "10",
        "population_female": "20",
        "source_url": URL,
    }
    assert [row["row_order"] for row in rows] == list(range(1, 12))
    assert rows[-1]["street_address"] == "西大宮1丁目"
    assert {row["city_code"] for row in rows} == set(WARD_CODES.values())


def test_parse_series_stops_on_a_missing_ward_a_bad_total_or_a_changed_header():
    with pytest.raises(ValueError, match="10区"):
        parse_series(series_csv(skip={("2013/2/1", "緑区")}), URL)
    with pytest.raises(ValueError, match="男と女の和"):
        parse_series(series_csv(extra=["西区,大字大久保,2013/1/1,5,1,1,3"]), URL)
    with pytest.raises(ValueError, match="2つ"):
        parse_series(series_csv(extra=["西区,大字飯田,2013/1/1,30,10,20,12"]), URL)
    with pytest.raises(ValueError, match="区として読めません"):
        parse_series(series_csv(extra=["中区,大字大久保,2013/1/1,2,1,1,1"]), URL)
    with pytest.raises(ValueError, match="列の数"):
        parse_series(series_csv(extra=["西区,大字大久保,2013/1/1,2,1,1"]), URL)
    with pytest.raises(ValueError, match="町名が空"):
        parse_series(series_csv(extra=["西区,,2013/1/1,2,1,1,1"]), URL)
    with pytest.raises(ValueError, match="数値として読めません"):
        parse_series(series_csv(extra=["西区,大字大久保,2013/1/1,X,1,1,1"]), URL)
    with pytest.raises(ValueError, match="見出し"):
        parse_series(b"\xef\xbb\xbf" + "区名,町名,時点\n".encode(), URL)


def test_parse_age_builds_the_102_rows_of_a_town_with_ranges_and_total_order():
    rows = parse_age(age_csv(), 2026, URL)
    assert len(rows) == 10 * 102
    first = rows[:102]
    assert [row["age_group"] for row in first] == AGE_GROUPS
    assert first[0] == {
        "year": "2026",
        "as_of_date": "2026-01-01",
        "row_order": 1,
        "city_code": "11101",
        "city_and_county": "西区",
        "row_type": "町丁",
        "street_address": "大字飯田",
        "age_group": "0歳",
        "age_from": "0",
        "age_to": "0",
        "population_total": "1",
        "population_male": "0",
        "population_female": "1",
        "source_url": URL,
    }
    assert (first[100]["age_group"], first[100]["age_from"], first[100]["age_to"]) == (
        "100歳以上",
        "100",
        "",
    )
    assert (first[101]["age_group"], first[101]["age_from"], first[101]["age_to"]) == (
        "年齢不詳",
        "",
        "",
    )
    assert {row["row_order"] for row in first} == {1}
    assert rows[102]["row_order"] == 2


def test_parse_age_stops_when_a_town_loses_an_age_row_or_the_year_or_ward_is_wrong():
    # 町丁の先頭（0歳）の行を読み落としたまま次の町丁に進むと、その町丁の行がそろわない
    with pytest.raises(ValueError, match="年齢の行がそろいません"):
        parse_age(age_csv(skip={"0"}), 2026, URL)
    with pytest.raises(ValueError, match="年齢の行がそろいません"):
        parse_age(age_csv(skip={"不詳"}), 2026, URL)
    with pytest.raises(ValueError, match="2つ"):
        parse_age(age_csv(extra_lines=["2026,西区,大字飯田,5,1,0,1"]), 2026, URL)
    with pytest.raises(ValueError, match="年が 2025"):
        parse_age(age_csv(), 2025, URL)
    with pytest.raises(ValueError, match="10区"):
        parse_age(age_csv(wards=WARDS[:9]), 2026, URL)
    with pytest.raises(ValueError, match="男と女の和"):
        parse_age(age_csv(extra_lines=["2026,西区,大字大久保,0,2,0,1"]), 2026, URL)
    with pytest.raises(ValueError, match="年齢として読めません"):
        parse_age(age_csv(extra_lines=["2026,西区,大字大久保,総数,2,1,1"]), 2026, URL)


DATASETS_HTML = """
<a href="https://opendata.pref.saitama.lg.jp/datasets/978" class="is-dataset">
  <h3>【さいたま市】町名別人口表（時系列結果）</h3><p>住民基本台帳による…</p>
</a>
<a href="https://opendata.pref.saitama.lg.jp/datasets/3314">
  <h3>【さいたま市】町丁字別年齢別人口・世帯数</h3>
</a>
"""

DATASET_HTML = """
<p>住民基本台帳による令和8年1月1日時点の町丁字別年齢別人口・世帯数をまとめたものです。</p>
<a href="https://opendata.pref.saitama.lg.jp/resources/8695" class="is-resource">
  <dl class="p-dataset-item"><dt>【さいたま市】町丁字別・年齢別人口</dt><dd></dd></dl>
</a>
<a href="https://opendata.pref.saitama.lg.jp/resources/8694" class="is-resource">
  <dl class="p-dataset-item"><dt>【さいたま市】町丁字別・年齢別世帯数</dt><dd></dd></dl>
</a>
"""


def resource_html(license_label: str) -> str:
    return f"""
    <dl><dt>リソース名</dt><dd>町名別時系列人口表</dd></dl>
    <table><tr><th>フィールド</th><th>値</th></tr>
    <tr><th>公開日</th><td>2026年12月13日</td></tr>
    <tr><th>ライセンス</th><td>{license_label}</td></tr></table>
    """


def test_datasets_and_resources_are_read_from_the_portal_pages():
    assert _datasets(DATASETS_HTML) == [
        (
            "https://opendata.pref.saitama.lg.jp/datasets/978",
            "【さいたま市】町名別人口表（時系列結果）",
        ),
        (
            "https://opendata.pref.saitama.lg.jp/datasets/3314",
            "【さいたま市】町丁字別年齢別人口・世帯数",
        ),
    ]
    assert _dataset_resources(DATASET_HTML) == [
        (
            "https://opendata.pref.saitama.lg.jp/resources/8695",
            "【さいたま市】町丁字別・年齢別人口",
        ),
        (
            "https://opendata.pref.saitama.lg.jp/resources/8694",
            "【さいたま市】町丁字別・年齢別世帯数",
        ),
    ]


def test_as_of_year_reads_the_year_of_the_description():
    assert _as_of_year("住民基本台帳による令和8年1月1日時点の町丁字別…") == 2026
    assert _as_of_year("平成31年1月1日時点") == 2019
    assert _as_of_year("令和元年1月1日時点") == 2019
    with pytest.raises(RuntimeError):
        _as_of_year("住民基本台帳による町丁字別年齢別人口")


def test_resource_download_needs_the_public_data_license_mark():
    url = "https://opendata.pref.saitama.lg.jp/resources/4463"
    assert (
        _resource_download(url, resource_html("PDL1.0（公共データ利用規約第1.0版）"))
        == "https://opendata.pref.saitama.lg.jp/resource_download/4463"
    )
    with pytest.raises(RuntimeError, match="公共データ利用規約"):
        _resource_download(url, resource_html("CC BY 4.0"))
    with pytest.raises(RuntimeError, match="公共データ利用規約"):
        _resource_download(url, "<p>ライセンスの表示なし</p>")


def test_sources_are_found_by_the_dataset_titles_and_the_license_is_checked(
    monkeypatch,
):
    pages = {
        tp.LIST_URL + "&page=1": DATASETS_HTML,
        tp.LIST_URL + "&page=2": DATASETS_HTML,
        "https://opendata.pref.saitama.lg.jp/datasets/978": DATASET_HTML.replace(
            "8695", "4463"
        ).replace("8694", "4464"),
        "https://opendata.pref.saitama.lg.jp/datasets/3314": DATASET_HTML,
        "https://opendata.pref.saitama.lg.jp/resources/4463": resource_html(
            "PDL1.0（公共データ利用規約第1.0版）"
        ),
        "https://opendata.pref.saitama.lg.jp/resources/4464": resource_html(
            "PDL1.0（公共データ利用規約第1.0版）"
        ),
        "https://opendata.pref.saitama.lg.jp/resources/8695": resource_html(
            "PDL1.0（公共データ利用規約第1.0版）"
        ),
    }
    monkeypatch.setattr(tp, "_text", lambda url: pages[url])
    # 一覧は同じページが続いたら終わる。時系列のデータセットのリソースが 2 つあると止まる
    with pytest.raises(RuntimeError, match="リソースが 2 件"):
        tp.series_source()
    pages["https://opendata.pref.saitama.lg.jp/datasets/978"] = (
        '<a href="https://opendata.pref.saitama.lg.jp/resources/4463" class="is-resource">'
        "<dl><dt>町名別時系列人口表</dt></dl></a>"
    )
    assert tp.series_source() == (
        "https://opendata.pref.saitama.lg.jp/resources/4463",
        "https://opendata.pref.saitama.lg.jp/resource_download/4463",
    )
    assert tp.age_sources() == {
        2026: (
            "https://opendata.pref.saitama.lg.jp/resources/8695",
            "https://opendata.pref.saitama.lg.jp/resource_download/8695",
        )
    }
    pages["https://opendata.pref.saitama.lg.jp/resources/8695"] = resource_html(
        "CC BY 4.0"
    )
    with pytest.raises(RuntimeError, match="公共データ利用規約"):
        tp.age_sources()


def test_download_writes_the_selected_points_the_ages_and_the_sources(
    tmp_path, monkeypatch
):
    series = series_csv(dates=("2013/1/1", "2013/2/1", "2026/1/1", "2026/2/1"))
    monkeypatch.setattr(
        tp,
        "series_source",
        lambda: (
            "https://opendata.pref.saitama.lg.jp/resources/4463",
            "https://opendata.pref.saitama.lg.jp/resource_download/4463",
        ),
    )
    monkeypatch.setattr(
        tp,
        "age_sources",
        lambda: {
            2026: (
                "https://opendata.pref.saitama.lg.jp/resources/8695",
                "https://opendata.pref.saitama.lg.jp/resource_download/8695",
            )
        },
    )
    files = {
        "https://opendata.pref.saitama.lg.jp/resource_download/4463": series,
        "https://opendata.pref.saitama.lg.jp/resource_download/8695": age_csv(),
    }
    monkeypatch.setattr(tp, "_get", lambda url: files[url])

    download_town_population(str(tmp_path))

    def read(name):
        return [
            json.loads(line)
            for line in (tmp_path / name).read_text(encoding="utf-8").splitlines()
        ]

    population = read("town_population.ndjson")
    # 各年の 1 月 1 日（2013 と 2026）と、最新の 2026-02-01
    assert sorted({row["as_of_date"] for row in population}) == [
        "2013-01-01",
        "2026-01-01",
        "2026-02-01",
    ]
    assert len(population) == 3 * 11
    assert read("town_population_by_age.ndjson")[0]["as_of_date"] == "2026-01-01"
    assert len(read("town_population_by_age.ndjson")) == 10 * 102
    sources = read("source.ndjson")
    assert [(s["kind"], s["as_of_date"], s["row_count"]) for s in sources] == [
        ("population", "2013-01-01", 11),
        ("population", "2026-01-01", 11),
        ("population", "2026-02-01", 11),
        ("age", "2026-01-01", 1020),
    ]
    assert (
        sources[0]["url"]
        == "https://opendata.pref.saitama.lg.jp/resource_download/4463"
    )
