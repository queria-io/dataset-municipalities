"""町名、条丁目別年齢（5歳階級）別人口（毎年10月1日現在の CSV）の取得処理のテスト。"""

from datetime import date

import pytest

from pipelines.town_population import LEVEL_CITY, LEVEL_TOWN, LEVEL_TOWN_SUB, LEVEL_WARD, WARD_CODES
from pipelines.town_population_by_age import AGE_COLUMNS, _cell, _header, _parse

URL = "https://example.test/jounen202610.csv"
AS_OF = date(2026, 10, 1)

# 2018〜2024 年の見出し（歳の付かない階級と空白の入った書き方）と、1998 年の見出し
HEADER_NEW = (
    "地域,人口,年少人口,0～ 4歳,5～ 9,10～14,生産年齢  人    口,15～19歳,20～24,25～29,30～34,35～39,40～44,45～49,"
    "50～54,55～59,60～64,老年人口,65～69歳,70～74,75～79,80～84,85～89,90～94,95～99,100歳  以上"
)
HEADER_OLD = (
    "地域,人口,年少人口,0～4歳,5～9歳,10～14歳,生産年齢人口,15～19歳,20～24歳,25～29歳,30～34歳,35～39歳,40～44歳,"
    "45～49歳,50～54歳,55～59歳,60～64歳,老年人口,65～69歳,70～74歳,75～79歳,80～84歳,85～89歳,90～94歳,95～99歳,100歳以上"
)


def _row(name: str, total: str, others: str) -> str:
    """年少人口・生産年齢人口・老年人口を含む 24 列の行。others に 5 歳階級 21 列を渡す。"""
    ages = others.split(",")
    assert len(ages) == 21
    return ",".join([name, total, "0", *ages[:3], "0", *ages[3:13], "0", *ages[13:]])


def _csv(header: str, town_rows: dict[str, list[str]]) -> str:
    lines = [header, _row("全市", "20", ",".join(["1"] * 21))]
    for ward in WARD_CODES:
        lines.append(_row(ward, "2", ",".join(["1"] * 21)))
        lines.extend(town_rows.get(ward, [_row("あ町1丁目", "2", ",".join(["1"] * 21))]))
    return "\n".join(lines) + "\n"


def test_header_is_normalized_across_variants():
    assert [_header(c) for c in ("0～ 4歳", "5～ 9", "95〜99", "100歳  以上", "生産年齢  人    口")] == [
        "0~4歳",
        "5~9歳",
        "95~99歳",
        "100歳以上",
        "生産年齢人口",
    ]


def test_cell_distinguishes_zero_from_suppressed():
    assert _cell("-") == "0" and _cell("－") == "0"
    assert _cell("x") == ""
    assert _cell("1,953,121") == "1953121"
    assert _cell("1958774 ") == "1958774"
    with pytest.raises(ValueError):
        _cell("あ")


@pytest.mark.parametrize("header", [HEADER_NEW, HEADER_OLD, HEADER_NEW.replace("～", "〜")])
def test_parse_gets_the_same_keys_from_every_header_variant(header):
    text = _csv(header, {"北区": [_row("あ町1丁目", "6", ",".join(["1", "-", "2", "3"] + ["0"] * 17))]})
    records = _parse(text, AS_OF, URL)
    assert len(records) == 1 + 10 * 2
    assert records[0]["area_level"] == str(LEVEL_CITY) and records[0]["city_code"] == "01100"
    assert set(records[0]) >= set(AGE_COLUMNS) | {"population_total", "source_url"}
    assert "年少人口" not in records[0] and "age_15_64" not in records[0]


def test_parse_assigns_wards_by_position_and_converts_cells():
    suppressed = _row("北区小町", "6", ",".join(["x"] * 21))
    dashes = _row("北区大町2丁目", "3", ",".join(["-"] * 20 + ["3"]))
    records = _parse(_csv(HEADER_NEW, {"北区": [suppressed, dashes]}), AS_OF, URL)
    by_name = {r["street_address"]: r for r in records}

    assert by_name["北区小町"]["city_code"] == "01102" and by_name["北区小町"]["city_and_county"] == "北区"
    assert by_name["北区小町"]["area_level"] == str(LEVEL_TOWN)
    assert by_name["北区小町"]["population_total"] == "6"
    assert all(by_name["北区小町"][key] == "" for key in AGE_COLUMNS)  # 秘匿は空欄（dbt 側で NULL）
    assert by_name["北区大町2丁目"]["age_0_4"] == "0" and by_name["北区大町2丁目"]["age_100_plus"] == "3"
    assert by_name["北区大町2丁目"]["street_address"] == "北区大町2丁目"
    ward = next(r for r in records if r["city_and_county"] == "北区" and r["area_level"] == str(LEVEL_WARD))
    assert ward["street_address"] == "" and ward["row_order"] == 4  # 全市、中央区、中央区の町丁目の次
    assert [r["row_order"] for r in records] == list(range(1, len(records) + 1))


def test_parse_marks_a_town_subtotal_by_name():
    records = _parse(
        _csv(HEADER_OLD, {"中央区": [_row("大通東2丁目", "2", ",".join(["1"] * 21)), _row("大通東", "2", ",".join(["1"] * 21))]}),
        AS_OF,
        URL,
    )
    levels = {r["street_address"]: r["area_level"] for r in records if r["city_and_county"] == "中央区"}
    assert levels == {"": str(LEVEL_WARD), "大通東2丁目": str(LEVEL_TOWN), "大通東": str(LEVEL_TOWN_SUB)}


@pytest.mark.parametrize(
    "mutate, message",
    [
        (lambda t: t.replace("全市,", "札幌,", 1), "区の行より前|そろいません"),
        (lambda t: t.replace("清田区,", "", 1), "そろいません"),
        (lambda t: t.replace("65～69歳", "65～70歳"), "65~69歳"),
        (lambda t: t.replace("地域,人口", "地区,人口"), "見出し"),
    ],
)
def test_parse_rejects_unexpected_files(mutate, message):
    with pytest.raises(ValueError, match=message):
        _parse(mutate(_csv(HEADER_OLD, {})), AS_OF, URL)
