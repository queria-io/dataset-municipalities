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


def snapshot(day: date, fmt: str = "CSV") -> town_population.Snapshot:
    return town_population.Snapshot(day, catalog.Source("人口", "", "file", fmt, "", "", "CC-BY-4.0"))


def test_snapshot_rows_keep_latest_month_and_sum_columns():
    entry = {
        "lg_code": "252034",
        "fields": {"area_name": "町名", "population": ["男", "女"], "households": "世帯数"},
        "latest_period": True,
        "row_date": ["西暦", "月"],
    }
    data = "西暦,月,町名,男,女,世帯数\n2026,9,宮前町,1,2,1\n2026,10,宮前町,3,4,2\n2026,10,神前町,\"1,000\",5,3\n".encode()
    assert town_population.file_period(entry, data) == date(2026, 10, 1)
    rows = town_population.snapshot_rows(entry, snapshot(date(2026, 10, 1)), data)
    assert [row[2:6] for row in rows[1:]] == [["宮前町", "", "7", "2"], ["神前町", "", "1005", "3"]]


def test_snapshot_rows_read_tables_side_by_side_and_dash_as_zero():
    entry = {
        "lg_code": "402028",
        "header_rows": 1,
        "groups": [[0, 1, 2, 3, 4], [5, 6, 7, 8, 9]],
        "fields": {"area_name": 0, "population": 2, "households": 1},
        "population_parts": [3, 4],
        "blank_zero": True,
        "total_row": "合計",
    }
    data = "町丁名,世帯数,総数,男,女,町丁名,世帯数,総数,男,女\n柿園,2,5,2,3,浅牟田,-,-,-,-\n古町,1,3,1,2,合計,3,8,3,5\n"
    rows = town_population.snapshot_rows(entry, snapshot(date(2026, 10, 1)), data.encode())
    assert [row[2:6] for row in rows[1:]] == [["柿園", "", "5", "2"], ["浅牟田", "", "0", "0"], ["古町", "", "3", "1"]]


def test_website_snapshots_read_the_date_from_the_link_text(monkeypatch):
    entry = {"title": "地区別人口", "page_url": "https://example.jp/", "license": "CC-BY-4.0", "date_from_title": True,
             "date_pattern": r"^令和(?P<year>\d+)年度", "year_offset": 2019}
    links = [("https://example.jp/2.csv", "令和7年度 [27KB]"), ("https://example.jp/1.csv", "令和6年度 [27KB]"),
             ("https://example.jp/0.csv", "平成30年度 [27KB]")]
    monkeypatch.setattr(town_population, "page_links", lambda _: links)
    assert len(town_population.website_snapshots(entry)) == 2
    assert town_population.latest(entry, date(2026, 12, 25)).source.url == "https://example.jp/2.csv"


def test_snapshot_rows_accept_the_same_total_on_every_page():
    entry = {"lg_code": "122254", "header_rows": 1, "fields": {"area_name": 0, "population": 1, "households": 2},
             "total_row": "全地区合計", "skip_rows": ".*地区計"}
    snapshot = town_population.Snapshot(
        date(2026, 3, 31), catalog.Source("地区別人口", "", "file.csv", "CSV", "", "", "CC-BY-4.0")
    )
    data = "大字名,人口,世帯\n三直,5,3\n君津地区計,5,3\n全地区合計,9,5\n豊英,4,2\n全地区合計,9,5\n"
    rows = town_population.snapshot_rows(entry, snapshot, data.encode())
    assert [row[2] for row in rows[1:]] == ["三直", "豊英"]
    with pytest.raises(ValueError, match="published total"):
        town_population.snapshot_rows(entry, snapshot, (data + "全地区合計,8,5\n").encode())
    with pytest.raises(ValueError, match="published total"):
        town_population.snapshot_rows(entry, snapshot, data.replace("全地区合計", "小糸地区計").encode())
