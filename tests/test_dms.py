from pathlib import Path

import pytest

from municipalities import dms, tky2jgd

PARAMETERS = (Path(__file__).parent.parent / "items/nishiizu-ods-tky2jgd.par").read_bytes()

NAKATSUGAWA = "212067"


def _row(latitude, longitude, **values):
    return {"緯度": latitude, "経度": longitude, "_fixes": [], **values}


def test_degrees_minutes_and_seconds_in_one_number_become_degrees():
    rows, issues = dms.convert_rows([_row("35.291616", "137.300234")], NAKATSUGAWA)
    assert (rows[0]["緯度"], rows[0]["経度"]) == ("35.48782222", "137.50065000")
    assert rows[0]["_fixes"] == ["coordinate_dms"]
    assert [(i.label, i.count, i.fixed) for i in issues] == [("coordinate_dms", 1, True)]


def test_a_point_inside_the_municipality_keeps_the_published_coordinates():
    rows = [_row("35.4878", "137.5006"), _row("", ""), {"名称": "座標のない項目", "_fixes": []}]
    assert dms.convert_rows(rows, NAKATSUGAWA) == (rows, [])


def test_a_point_inside_in_both_readings_follows_the_rest_of_the_file():
    # Hida: 36.192771, 137.182846 is in the city as degrees and as degrees, minutes and seconds
    either, dms_only, degrees_only = (_row("36.192771", "137.182846"), _row("36.171234", "137.150102"),
                                      _row("36.2381", "137.1862"))

    def fixes(rows):
        return [row["_fixes"] for row in dms.convert_rows(rows, "212172")[0]]

    assert fixes([either, dms_only]) == [["coordinate_dms"], ["coordinate_dms"]]
    assert fixes([either, dms_only, degrees_only]) == [[], ["coordinate_dms"], []]
    assert fixes([either]) == [[]]


def test_a_point_outside_the_municipality_in_both_readings_is_kept():
    rows = [_row("36.291616", "137.300234"), _row("35.791616", "137.300234")]
    assert dms.convert_rows(rows, NAKATSUGAWA) == (rows, [])


def test_a_prefecture_list_uses_the_municipality_of_each_row():
    rows = [_row("35.291616", "137.300234", 全国地方公共団体コード=code) for code in (NAKATSUGAWA, "210005", "")]
    converted, issues = dms.convert_rows(rows, "210005")
    assert [row["_fixes"] for row in converted] == [["coordinate_dms"], [], []]
    assert issues[0].count == 1


def test_short_values_are_filled_with_zeros():
    assert dms.degrees("35.3") == 35.5
    assert dms.degrees("35.6") is None
    assert dms.degrees("北緯35.3") is None


def test_a_point_just_across_the_border_is_converted():
    # 35.3944 is south of the Atsugi border by less than the shift of the old Japanese datum
    rows, _ = dms.convert_rows([_row("35.233991", "139.222575")], "142123")
    assert rows[0]["_fixes"] == ["coordinate_dms"]


def test_the_datum_can_be_limited_to_rows_written_in_degrees_minutes_and_seconds():
    rows, _ = dms.convert_rows([_row("34.464573", "138.460917"), _row("34.7827", "138.7660")], "223069")
    converted, issues = tky2jgd.convert_rows(rows, PARAMETERS, dms_only=True)
    assert [row["_fixes"] for row in converted] == [["coordinate_dms", "tokyo_datum"], []]
    # The sea cave of Dogashima is at 34.7827, 138.7660
    assert float(converted[0]["緯度"]) == pytest.approx(34.7827, abs=0.0002)
    assert float(converted[0]["経度"]) == pytest.approx(138.7660, abs=0.0002)
    assert issues[0].count == 1
    with pytest.raises(ValueError, match="degrees, minutes and seconds"):
        tky2jgd.convert_rows(rows[1:], PARAMETERS, dms_only=True)
