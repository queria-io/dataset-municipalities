from pathlib import Path

from municipalities import tky2jgd

PARAMETERS = (Path(__file__).parent.parent / "items/kosai-tky2jgd.par").read_bytes()


def _row(latitude, longitude):
    return {"緯度": latitude, "経度": longitude, "_fixes": ["missing_code"]}


def test_points_on_the_old_datum_move_to_the_world_geodetic_system():
    rows, issues = tky2jgd.convert_rows([_row("34.70944337", "137.5447723"), _row("", "")], PARAMETERS)
    assert (rows[0]["緯度"], rows[0]["経度"]) == ("34.71274541", "137.54177224")
    assert rows[0]["_fixes"] == ["missing_code", "tokyo_datum"]
    assert rows[1] == _row("", "")
    assert [(i.label, i.count) for i in issues] == [("tokyo_datum", 1)]


def test_a_point_outside_the_municipality_is_blanked():
    rows, issues = tky2jgd.convert_rows([_row("34.43252153", "137.2909733")], PARAMETERS)
    assert rows == [{"緯度": "", "経度": "", "_fixes": ["missing_code", "coordinate_outside_area"]}]
    assert [(i.label, i.count) for i in issues] == [("coordinate_outside_area", 1)]
