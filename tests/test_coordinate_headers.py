from datetime import date

from municipalities import judge


def test_confirmed_coordinate_aliases_only_apply_to_the_configured_pair():
    names = ["名称", "緯度", "経度"]
    cols = [{"name": n, "format": "文字列", "requirement": "必須" if n == "名称" else "任意"} for n in names]
    aliases = {"y10": "緯度", "x10": "経度", "other": "経度"}
    item = {"row_name": "名称", "identifiers": []}

    def coordinates(settings, header):
        rows = [header, ["会館", "35.5", "139.4"]]
        row = judge.judge(settings, cols, aliases, rows, "132098", "", date(2026, 1, 1)).rows[0]
        return row["緯度"], row["経度"]

    configured = item | {"coordinate_headers": ["y10", "x10"]}
    header = ["名称", "y10", "x10"]
    assert coordinates(item, header) == ("", "")
    assert coordinates(configured, header) == ("35.5", "139.4")
    assert coordinates(configured, ["名称", "y10", "other"]) == ("", "")
    assert coordinates(configured, header + ["x10"]) == ("", "")
