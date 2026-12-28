from datetime import date

import pytest

from municipalities import tokunoshima_polling
from scripts import build_city


ROWS = [
    ["全国地方公共団体コード", "名称", "所在地_連結表記", "緯度", "経度"],
    ["011002", "公共施設A", "徳之島町○○", "43.2", "141.3"],
    ["465305", "公共施設B", "徳之島町△△", "", ""],
    [],
    ["第１投票区"],
    ["公共施設A"],
    ["7:00"],
    ["第２投票区"],
    ["公共施設B"],
    ["7:00"],
]


def test_uses_venues_and_districts_without_sample_location_data(monkeypatch):
    raw = "\n".join(",".join(row) for row in ROWS).encode()
    monkeypatch.setattr(build_city.read, "download", lambda *args: raw)
    monkeypatch.setattr(build_city.file_dates, "enrich", lambda code, source: source)
    item = next(item for item in build_city.load_items() if item["id"] == "polling_place")

    _, result = build_city.judge_item({"lg_code": "465305"}, item, date(2026, 12, 29))

    assert [(row["投票区名"], row["名称"]) for row in result.rows] == [
        ("第1投票区", "公共施設A"),
        ("第2投票区", "公共施設B"),
    ]
    assert all(row["全国地方公共団体コード"] == "465305" for row in result.rows)
    assert all(not row["緯度"] and not row["経度"] for row in result.rows)
    assert len({row["national_key"] for row in result.rows}) == 2


def test_rejects_an_unmatched_district_instead_of_losing_a_venue():
    with pytest.raises(ValueError, match="unique venue"):
        tokunoshima_polling.records(ROWS[:8] + [["公共施設A"]] + ROWS[9:])
