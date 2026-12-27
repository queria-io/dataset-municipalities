"""東京都の工事情報の CSV を読む処理のテスト。"""

import pytest

from pipelines.construction import COLUMNS, addresses_of, latest_per_period, parse, period_of

_ROAD = """道路名,事業者名,方向,起点住所,終点住所,車線制限の状況（制限車線数／現車線数）,工事内容,工事目的,工事開始期間（年）,工事開始期間（月）,工事終了期間（年）,工事終了期間（月）,工事開始予定時間1,工事終了予定時間1,工事開始予定時間2,工事終了予定時間2
外堀通り,八重洲地下街,外,中央区八重洲２丁目,,２車線／８車線,地下道工事,接続工事,２０２４,２,２０２９,５,22:00,6:00,,
,,,,,,,,,,,,,,,
"""


def test_period_of():
    assert period_of("路上工事情報（区部2026年12月～2027年1月）", "x.csv") == "2026-12"
    assert period_of("データ (２０２６年１月）", "x.csv") == "2026-01"
    assert period_of("路上工事情報", "https://e/kensetsu/202612_todo.csv") == "2026-12"
    with pytest.raises(ValueError):
        period_of("路上工事情報", "https://e/todo.csv")


def test_parse_keeps_values_and_drops_empty_rows():
    rows = parse(_ROAD, COLUMNS["road_works"])
    assert len(rows) == 1
    assert rows[0]["line_number"] == "2"
    assert rows[0]["lane_restriction"] == "２車線／８車線"
    assert rows[0]["end_address"] == ""


def test_parse_rejects_missing_column():
    with pytest.raises(ValueError):
        parse("道路名\n外堀通り\n", COLUMNS["road_works"])


def test_latest_per_period():
    sources = [
        {"table_name": "t", "period": "2026-12", "first_seen_at": "2026-12-01", "sha256": "a"},
        {"table_name": "t", "period": "2026-12", "first_seen_at": "2026-12-15", "sha256": "b"},
        {"table_name": "t", "period": "2027-02", "first_seen_at": "2027-02-01", "sha256": "c"},
    ]
    assert sorted(s["sha256"] for s in latest_per_period(sources)) == ["b", "c"]


def test_addresses_of():
    rows = [{"start_address": "中央区八重洲１丁目", "end_address": ""}]
    assert addresses_of(rows) == [
        {"_org_code": "t000014", "_org_title": "東京都建設局", "address": "中央区八重洲１丁目"}
    ]


@pytest.mark.parametrize("separator", ["\n", "\r\n", "\r", "\u2028", "\x1c", "\x85"])
def test_parse_preserves_quoted_line_breaks(separator):
    text = f'道路名,方向\r\n"道路{separator}本線",外\r\n支線,内\r\n'
    assert parse(text, {"道路名": "road_name", "方向": "direction"}) == [
        {"line_number": "2", "road_name": f"道路{separator}本線", "direction": "外"},
        {"line_number": "3", "road_name": "支線", "direction": "内"},
    ]


def test_parse_keeps_unicode_separators_in_unquoted_fields():
    text = "道路名,方向\r\n道路\u2028本線\x1c区間\x85南,外\r\n"
    assert parse(text, {"道路名": "road_name", "方向": "direction"}) == [
        {"line_number": "2", "road_name": "道路\u2028本線\x1c区間\x85南", "direction": "外"}
    ]
