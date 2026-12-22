"""町名・条丁目別の世帯数と人口（毎年1・4・7・10月1日現在の CSV）の取得処理のテスト。"""

from datetime import date

import pytest

from pipelines.town_population import (
    LEVEL_CITY,
    LEVEL_TOWN,
    LEVEL_TOWN_SUB,
    LEVEL_WARD,
    LEVEL_WARD_SUB,
    WARD_CODES,
    _decode,
    _number,
    _parse,
    _resource_date,
    _resources_by_date,
    _town_levels,
)

URL = "https://example.test/jou202610.csv"
AS_OF = date(2026, 10, 1)


def _csv(header: str, ward_rows: dict[str, list[str]], sep: str = ",") -> str:
    """10区そろった CSV。区ごとに行の文字列（「名前,世帯数,総数,男,女」）のリストを渡す。渡さない区は町丁目1行だけにする。"""
    lines = [header]
    for ward in WARD_CODES:
        body = ward_rows.get(ward, ["あ町1丁目,1,2,1,1", "あ町,1,2,1,1"])
        for row in body:
            lines.append(f"{ward},{row}")
        lines.append(f"{ward},合計,1,2,1,1")
    lines.append("全区,全市ＴＯＴＡＬ,10,20,10,10")
    return "\n".join(line.replace(",", sep) for line in lines) + "\n"


def test_town_levels_use_the_names_not_the_order():
    # 条丁目の行の和が小計「大通東」「南東」。小計の行が条丁目の行の途中にあっても名前で決まる
    names = ["大通東2丁目", "大通東", "大通東3丁目", "南1条東2丁目", "南東", "新川(条丁目)", "新川1条1丁目", "新川(番地)", "東米里"]
    assert _town_levels(names) == [
        LEVEL_TOWN,
        LEVEL_TOWN_SUB,
        LEVEL_TOWN,
        LEVEL_TOWN,
        LEVEL_TOWN_SUB,
        LEVEL_TOWN_SUB,
        LEVEL_TOWN,
        LEVEL_TOWN,  # 番地だけの行は町丁目
        LEVEL_TOWN,  # 条丁目の行がない名前は町丁目
    ]


def test_number_accepts_spaces_commas_and_blank():
    assert _number("1958774 ") == "1958774"
    assert _number("１，２３４") == "1234"
    assert _number("") == ""
    with pytest.raises(ValueError):
        _number("x")


def test_parse_maps_columns_by_header_with_a_title_row_and_converts_levels():
    text = "令和8年10月1日現在,条丁目、世帯数及び男女別人口,,,,\n" + _csv(
        "区別,町条丁目,世帯数,総数,男,女",
        {
            "中央区": ["大通東２丁目,152,277,128,149", "大通東,152,277,128,149"],
            "北区": ["あ町,3,4,2,2", "小計,3,4,2,2", "（篠路出張所を除く北区計）,,,,", "篠路町,0,0,0,0", "小計,0,0,0,0", "（篠路出張所）,,,,"],
        },
    )
    records = _parse(text, AS_OF, URL)

    first = records[0]
    assert first == {
        "as_of_date": "2026-10-01",
        "row_order": 1,
        "city_code": "01101",
        "city_and_county": "中央区",
        "area_level": str(LEVEL_TOWN),
        "street_address": "大通東2丁目",  # 全角数字は半角に
        "household_total": "152",
        "population_total": "277",
        "population_male": "128",
        "population_female": "149",
        "source_url": URL,
    }
    assert records[1]["area_level"] == str(LEVEL_TOWN_SUB) and records[1]["street_address"] == "大通東"
    assert records[2]["area_level"] == str(LEVEL_WARD) and records[2]["street_address"] == ""

    # 小計の行は、次の注記の行から範囲の名前を付け、注記の行は行にしない
    subs = [r for r in records if r["area_level"] == str(LEVEL_WARD_SUB)]
    assert [r["street_address"] for r in subs] == ["篠路出張所を除く北区計", "篠路出張所"]
    # 市の合計は最後の行で、札幌市の 01100
    assert records[-1]["area_level"] == str(LEVEL_CITY)
    assert (records[-1]["city_code"], records[-1]["city_and_county"]) == ("01100", "札幌市")
    assert [r["row_order"] for r in records] == list(range(1, len(records) + 1))


def test_parse_reads_old_headers_tab_separation_and_spaced_names():
    # 1998 年の人口の見出し、タブ区切り、「北　区」「全 市 Ｔ Ｏ Ｔ Ａ Ｌ」の揺れ
    text = _csv("区名,町条丁目,世帯数,人口,男,女", {}, sep="\t")
    text = text.replace("北区", "北\u3000区").replace("全区\t全市ＴＯＴＡＬ", "全\u3000区\t全 市 Ｔ Ｏ Ｔ Ａ Ｌ")
    text = text.replace("合計", "\u3000\u3000\u3000合\u3000\u3000\u3000\u3000計")
    records = _parse(text, date(1998, 10, 1), URL)
    assert len(records) == 10 * 3 + 1
    assert {r["city_and_county"] for r in records} == set(WARD_CODES) | {"札幌市"}
    assert sum(r["area_level"] == str(LEVEL_WARD) for r in records) == 10


def test_decode_falls_back_to_cp932():
    text = "区別,町条丁目\n中央区,大通東２丁目\n"
    assert _decode(("\ufeff" + text).encode("utf-8")) == text
    assert _decode(text.encode("cp932")) == text


@pytest.mark.parametrize(
    "mutate, message",
    [
        (lambda t: t.replace("南区,", "北海区,", 1), "区として読めません"),
        (lambda t: t.replace("全区,全市ＴＯＴＡＬ,10,20,10,10\n", ""), "そろいません"),
        (lambda t: t.replace("中央区,合計,1,2,1,1\n", ""), "合計"),
        (lambda t: t.replace("中央区,あ町,1,2,1,1", "中央区,あ町,1,x,1,1"), "数値"),
        (lambda t: t.replace("世帯数", "世帯"), "見出し"),
    ],
)
def test_parse_rejects_unexpected_files(mutate, message):
    text = mutate(_csv("区別,町条丁目,世帯数,総数,男,女", {}))
    with pytest.raises(ValueError, match=message):
        _parse(text, AS_OF, URL)


def test_parse_rejects_a_ward_whose_rows_are_split():
    text = _csv("区別,町条丁目,世帯数,総数,男,女", {})
    lines = text.splitlines()
    lines.insert(1, "北区,あ町,1,2,1,1")
    with pytest.raises(ValueError, match="連続していません"):
        _parse("\n".join(lines) + "\n", AS_OF, URL)


def test_resource_date_comes_from_the_name_and_is_checked_against_the_file_name():
    resource = {
        "name": "町名・条丁目別世帯数及び男女別人口 令和8年（2026年）10月1日現在",
        "url": "https://ckan.pf-sapporo.jp/dataset/x/resource/y/download/jou202610.csv",
    }
    assert _resource_date(resource) == date(2026, 10, 1)
    with pytest.raises(ValueError):
        _resource_date(resource | {"url": resource["url"].replace("202610", "202607")})


def test_resources_with_the_same_date_are_grouped():
    base = "https://ckan.pf-sapporo.jp/dataset/x/resource/{}/download/jou200307.csv"
    name = "町名・条丁目別世帯数及び男女別人口 平成15年（2003年）7月1日現在"
    other = {"name": "町名・条丁目別世帯数及び男女別人口 平成15年（2003年）10月1日現在", "url": base.format("c").replace("200307", "200310")}
    grouped = _resources_by_date(
        [other, {"name": name, "url": base.format("a")}, {"name": name, "url": base.format("b")}]
    )
    assert list(grouped) == [date(2003, 7, 1), date(2003, 10, 1)]
    assert len(grouped[date(2003, 7, 1)]) == 2
