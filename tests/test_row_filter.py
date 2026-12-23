from datetime import date

import pytest

from scripts import build_city


@pytest.fixture(scope="module")
def hospital():
    return next(i for i in build_city.load_items() if i["id"] == "hospital")


def test_shared_file_filters_before_assignment_and_preview(hospital, monkeypatch):
    csv = (
        "No,自治体名,施設名称,所在地\n"
        "1,売木村外,病院A,地域A\n"
        "2,売木村,病院B,地域B\n"
        "3,売木村 ,病院C,地域C\n"
    ).encode()
    monkeypatch.setattr(build_city.read, "download", lambda *args: csv)
    files = {}
    source, result = build_city.judge_item({"lg_code": "204129"}, hospital, date.today(), files)
    assert source.license == "CC-BY-2.1-JP"
    assert [row["名称"] for row in result.rows] == ["病院B"]
    assert result.rows[0]["national_key"] == "204129:hospital:id:2"
    assert files["hospital"].rows == [["No", "自治体名", "施設名称", "所在地"], ["2", "売木村", "病院B", "地域B"]]
    assert files["hospital"].data == csv


@pytest.mark.parametrize("csv", [
    "施設名称,所在地\n病院A,地域A\n",
    "自治体名,自治体名,施設名称,所在地\n売木村,別の村,病院A,地域A\n",
    "自治体名,施設名称,所在地\n別の村,病院A,地域A\n",
    "自治体名,施設名称\n売木村,病院A\n",
])
def test_shared_file_does_not_replace_a_table_if_filter_or_conversion_fails(hospital, monkeypatch, csv):
    monkeypatch.setattr(build_city.read, "download", lambda *args: csv.encode())
    with pytest.raises(ValueError):
        build_city.judge_item({"lg_code": "204129"}, hospital, date.today())
