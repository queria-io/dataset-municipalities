from datetime import date

import pytest

from municipalities import catalog, town_population


def test_latest_uses_reference_date_and_excludes_future_files(monkeypatch):
    entry = {"lg_code": "012025", "reiwa": True, "month_end": True}
    def snapshot(name, posted):
        reference = town_population.reference_date(
            name, r"R(?P<year>\d{2})(?P<month>\d{2})", entry
        )
        return town_population.Snapshot(
            reference, catalog.Source("towns", name, name, "CSV", posted, "", "CC-BY-4.0")
        )

    previous = snapshot("R0712.csv", "2026-03-10")
    latest = snapshot("R0802.csv", "2026-03-01")
    future = snapshot("R0803.csv", "2026-02-01")
    monkeypatch.setattr(town_population, "website_snapshots", lambda _: [previous, future, latest])
    assert town_population.latest(entry, date(2026, 3, 2)) == latest
    assert latest.reference_date == date(2026, 2, 28)


def test_snapshot_rows_validate_total_and_keep_source_area_code():
    entry = {
        "lg_code": "362034",
        "fields": {"area_name": "区名", "source_area_code": "地区", "population": "人口", "households": "世帯"},
        "area_names": {"18": "櫛渕町"},
        "total_row": "合計",
        "body_date_pattern": r"R(?P<year>\d+)\.(?P<month>\d+)\.(?P<day>\d+)",
        "body_reiwa": True,
    }
    snapshot = town_population.Snapshot(
        date(2026, 11, 30), catalog.Source("町別人口", "", "file.csv", "CSV", "", "", "CC BY")
    )
    data = "R08.11.30現在\n地区,区名,人口,世帯\n01,小松島町,11,6\n18,\ue000町,2,1\n,合計,13,7\n"
    rows = town_population.snapshot_rows(entry, snapshot, data.encode())
    assert rows[1:] == [
        ["362034", "2026-11-30", "小松島町", "01", "11", "6", "CC BY"],
        ["362034", "2026-11-30", "櫛渕町", "18", "2", "1", "CC BY"],
    ]
    changed = town_population.snapshot_rows(entry, snapshot, data.replace("\ue000町", "改名町").encode())
    assert changed[2][2] == "改名町"
    with pytest.raises(ValueError, match="published total"):
        town_population.snapshot_rows(entry, snapshot, data.replace("13,7", "14,7").encode())
    with pytest.raises(ValueError, match="date differs"):
        town_population.snapshot_rows(entry, snapshot, data.replace("08.11.30", "08.10.31").encode())


def test_snapshot_rows_read_unnamed_total_and_skip_repeated_header():
    entry = {
        "lg_code": "292095",
        "fields": {"area_name": "町名", "population": "合計", "households": "世帯数"},
        "total_row": "",
        "skip_rows": "住民基本台帳人口",
    }
    snapshot = town_population.Snapshot(
        date(2026, 12, 1), catalog.Source("町別人口", "", "file.csv", "CSV", "", "", "CC-BY-4.0")
    )
    data = "町名,世帯数,合計\n高山町,3 ,5 \n鹿畑町,2 ,4 \n住民基本台帳人口,世帯数,合計\n,,\n,5 ,9 \n"
    rows = town_population.snapshot_rows(entry, snapshot, data.encode())
    assert [row[2:6] for row in rows[1:]] == [["高山町", "", "5", "3"], ["鹿畑町", "", "4", "2"]]
    with pytest.raises(ValueError, match="published total"):
        town_population.snapshot_rows(entry, snapshot, data.replace(",5 ,9 ", ",5 ,8 ").encode())


def test_snapshot_rows_without_total_check_parts_and_row_dates():
    entry = {
        "lg_code": "462152",
        "fields": {"area_name": "地域名", "population": "総人口", "households": "世帯数"},
        "population_parts": ["男性", "女性"],
        "row_date": "調査年月日",
    }
    snapshot = town_population.Snapshot(
        date(2026, 11, 1), catalog.Source("町別人口・世帯数", "", "file.csv", "CSV", "", "", "CC-BY-4.0")
    )
    data = "調査年月日,地域名,総人口,男性,女性,世帯数\n2026/11/1,向田町,305,150,155,170\n2026/11/1,港町,\"1,200\",600,600,500\n"
    rows = town_population.snapshot_rows(entry, snapshot, data.encode())
    assert [row[2:6] for row in rows[1:]] == [["向田町", "", "305", "170"], ["港町", "", "1200", "500"]]
    with pytest.raises(ValueError, match="sum of its parts"):
        town_population.snapshot_rows(entry, snapshot, data.replace("305,150", "306,150").encode())
    with pytest.raises(ValueError, match="row date differs"):
        town_population.snapshot_rows(entry, snapshot, data.replace("2026/11/1,港町", "2026/10/1,港町").encode())
    with pytest.raises(ValueError, match="neither a total row"):
        unchecked = {key: value for key, value in entry.items() if key != "population_parts"}
        town_population.snapshot_rows(unchecked, snapshot, data.encode())
