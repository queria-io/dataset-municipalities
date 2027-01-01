"""地域危険度の CSV と SHP の読み取りのテスト。"""

import struct

import pytest

from pipelines.seismic_risk import _dbf_names, _latest_resources, _parse_csv

_HEADER = (
    "区市町名,町丁目名,地盤分類,建物倒壊危険度危険量（棟/ha）,建物倒壊危険度順位,建物倒壊危険度ランク,"
    "火災危険度危険量（棟/ha）,火災危険度順位,火災危険度ランク,災害時活動困難度困難係数,"
    "総合危険度危険量（棟/ha）,総合危険度順位,総合危険度ランク\n"
)


def test_parse_csv_renames_and_numbers_rows():
    raw = (_HEADER + "千代田区,飯田橋１丁目,谷底低地3,2.01,1773,2,0.01,4067,1,0.11,0.22,2977,1\n").encode("cp932")
    rows = _parse_csv(raw)
    assert rows == [
        {
            "city_name": "千代田区",
            "town_name": "飯田橋１丁目",
            "ground_class": "谷底低地3",
            "building_collapse_risk": "2.01",
            "building_collapse_rank_order": "1773",
            "building_collapse_rank": "2",
            "fire_risk": "0.01",
            "fire_rank_order": "4067",
            "fire_rank": "1",
            "difficulty_coefficient": "0.11",
            "total_risk": "0.22",
            "total_rank_order": "2977",
            "total_rank": "1",
            "shape_id": "1",
        }
    ]


def test_parse_csv_rejects_missing_column():
    with pytest.raises(RuntimeError):
        _parse_csv("区市町名,町丁目名\n千代田区,一番町\n".encode("cp932"))


def test_latest_resources_picks_highest_round_with_both_formats():
    package = {
        "result": {
            "resources": [
                {"name": "地震に関する地域危険度測定調査（第8回）地域危険度一覧", "format": "CSV", "url": "u8c"},
                {"name": "地震に関する地域危険度測定調査（第8回）地域危険度一覧", "format": "SHP", "url": "u8s"},
                {"name": "地震に関する地域危険度測定調査（第9回）地域危険度一覧", "format": "XLS", "url": "u9x"},
                {"name": "地震に関する地域危険度測定調査（第9回）地域危険度一覧", "format": "CSV", "url": "u9c"},
                {"name": "地震に関する地域危険度測定調査（第9回）地域危険度一覧", "format": "SHP", "url": "u9s"},
            ]
        }
    }
    assert _latest_resources(package) == (9, "u9c", "u9s")


def _dbf(rows):
    """ID（数値）、区市町名、町丁目名の列を持つ最小の DBF。"""
    fields = [(b"ID", b"N", 4), (b"CITY", b"C", 12), (b"TOWN", b"C", 20)]
    record_len = 1 + sum(length for _, _, length in fields)
    header_len = 32 + 32 * len(fields) + 1
    head = struct.pack("<BBBBIHH20x", 3, 0, 0, 0, len(rows), header_len, record_len)
    descs = b"".join(
        name.ljust(11, b"\0") + kind + b"\0\0\0\0" + bytes([length]) + b"\0" * 15
        for name, kind, length in fields
    )
    body = b"".join(
        b" " + str(i).rjust(4).encode() + city.encode("cp932").ljust(12) + town.encode("cp932").ljust(20)
        for i, (city, town) in enumerate(rows, start=1)
    )
    return head + descs + b"\r" + body


def test_dbf_names_reads_first_two_text_columns():
    rows = [("千代田区", "飯田橋１丁目"), ("港区", "芝公園")]
    assert _dbf_names(_dbf(rows)) == rows
