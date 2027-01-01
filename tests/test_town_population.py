import io
import json
from datetime import date

import openpyxl
import pytest

from municipalities import catalog, town_population


@pytest.mark.parametrize(("label", "year"), [("平成元年", 1989), ("令和元年", 2019), ("令和2年", 2020)])
def test_listing_year_with_era(label, year):
    pattern = r"(?P<era>平成|令和)(?P<year>元|\d+)年(?P<month>\d+)月"
    assert town_population.reference_date(label + "10月", pattern, {}) == date(year, 10, 1)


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
    assert [row[2:6] for row in rows[1:]] == [["柿園", "", "5", "2"], ["古町", "", "3", "1"], ["浅牟田", "", "0", "0"]]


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


def rows_of(entry, data, day=date(2026, 12, 1)):
    source = catalog.Source("町丁別人口", "", "file.csv", "CSV", "", "", "CC-BY-4.0")
    return [row[2:6] for row in town_population.snapshot_rows(entry, town_population.Snapshot(day, source), data)[1:]]


def workbook(sheets):
    book = openpyxl.Workbook()
    book.remove(book.active)
    for name, rows in sheets.items():
        sheet = book.create_sheet(name)
        for row in rows:
            sheet.append(row)
    out = io.BytesIO()
    book.save(out)
    return out.getvalue()


def test_listing_pages_follow_one_pattern_for_each_step(monkeypatch):
    links = {
        "top": [("y7", "令和7年"), ("y8", "令和8年"), ("other", "お知らせ")],
        "y8": [("m10", "令和8年10月末"), ("m11", "令和8年11月末")],
        "y7": [("m12", "令和7年12月末")],
    }
    monkeypatch.setattr(town_population, "page_links", links.get)
    entry = {"page_url": "top", "annual_link": [r"^令和(?P<year>\d+)年$", r"^令和(?P<year>\d+)年(?P<month>\d+)月"]}
    assert town_population.listing_pages(entry) == ["m11", "m10"]


def test_snapshot_rows_read_a_sheet_for_each_ward_and_merge_repeated_names():
    head = [["人口"], ["町名", "", "世帯数", "総数", "男", "女"]]
    data = workbook({
        "全市": [*head, ["全市", "", 6, 12, 6, 6]],
        "北区": [*head, ["北区", "", 5, 10, 5, 5], ["", "本町", 3, 6, 3, 3], ["", " 字東", 1, 2, 1, 1], ["", "本町", 2, 4, 2, 2]],
        "南区": [*head, ["南区", "", 1, 2, 1, 1], ["", "本町", 1, 2, 1, 1]],
        "注": [["説明"]],
    })
    entry = {"lg_code": "231002", "format": "XLSX", "sheets": "全市|.*区", "header_rows": 2, "merge_names": True,
             "fields": {"area_name": [0, 2], "population": 4, "households": 3}, "population_parts": [5, 6],
             "total_row": "全市", "skip_rows": "[^区]+区(字.*)?"}
    assert rows_of(entry, data) == [["北区本町", "", "10", "5"], ["南区本町", "", "2", "1"]]


def test_snapshot_rows_read_the_newest_date_column_and_month_block():
    columns = {"lg_code": "132063", "area": "町名", "measure": "種別", "subtotals": True,
               "fields": {"area_name": "町名", "population": "計", "households": "世帯"}, "total_row": ""}
    data = ("title\nNo,町名,種別,2026/11/1,2026/12/1\n1,緑町,世帯,1,2\n1,緑町,計,3,5\n2,緑町1丁目,世帯,1,2\n2,緑町1丁目,計,3,5\n"
            "3,緑町北,世帯,1,1\n3,緑町北,計,1,1\n4,,世帯,2,3\n4,,計,4,6\n")
    assert rows_of(columns, data.encode()) == [["緑町1丁目", "", "5", "2"], ["緑町北", "", "1", "1"]]
    blocks = {"lg_code": "122203", "period_blocks": 2, "header_rows": 1, "total_row": "総数",
              "fields": {"area_name": 0, "population": 2, "households": 1}}
    data = "町名,世帯,人口,世帯,人口,世帯,人口\n総数,1,2,2,3,,\n加,1,2,2,3,,\n"
    assert rows_of(blocks, data.encode()) == [["加", "", "3", "2"]]


def test_snapshot_rows_turn_a_table_with_areas_as_columns():
    entry = {"lg_code": "122041", "transposed": 2, "body_date_pattern": r"(?P<year>\d{4})年", "month": 10, "blank_zero": True,
             "fields": {"area_name": "人口・世帯数", "population": "総数(人口)", "households": "世帯数"}, "total_row": "総数"}
    data = ("西暦,和暦,人口・世帯数,総数,1丁目/旭町,東町\n2024年,令和6年,総数(人口),9,9,-\n2024年,令和6年,世帯数,4,4,-\n"
            "2025年,令和7年,総数(人口),5,5,-\n2025年,令和7年,世帯数,2,2,-\n").encode()
    assert town_population.body_date(entry, data) == date(2025, 10, 1)
    assert rows_of(entry, data, date(2025, 10, 1)) == [["旭町1丁目", "", "5", "2"], ["東町", "", "0", "0"]]


def test_snapshot_rows_name_areas_after_their_section():
    entry = {"lg_code": "052094", "header_rows": 1, "fields": {"area_name": 0, "population": 2, "households": 1},
             "sections": ["花輪", "大湯"], "name_separator": " ", "total_row": "合計"}
    data = "地区,世帯数,人口\n花輪,3,6\n上野,1,2\n花輪,2,4\n大湯,1,1\n上野,1,1\n合計,4,7\n"
    assert [row[0] for row in rows_of(entry, data.encode())] == ["花輪 上野", "花輪 花輪", "大湯 上野"]
    filled = {"lg_code": "162019", "header_rows": 1, "fields": {"area_name": [0, 1], "population": 3, "households": 2},
              "population_parts": [3], "fill_names": True, "name_separator": " ", "skip_rows": r".*計\*"}
    data = "地区,町名,世帯数,人口\n総曲輪,桜町,1,2\n,本町,1,3\n,＊総曲輪計＊,2,5\n月岡,本町,1,1\n"
    assert [row[0] for row in rows_of(filled, data.encode())] == ["総曲輪 桜町", "総曲輪 本町", "月岡 本町"]


def test_snapshot_rows_tell_repeated_names_apart_by_code_and_subtract_mixed_households():
    entry = {"lg_code": "222097", "header_rows": 1, "name_split": r"(?P<code>\d+):(?P<name>.+)", "repeats_with_code": True,
             "fields": {"area_name": 0, "population": 1, "households": [2, 3], "households_counted_twice": 4},
             "total_row": "合計", "skip_rows": "※.*"}
    data = "行政区,人口,日本人世帯,外国人世帯,混合\n1:切山,5,2,1,1\n2:切山,1,1,0,0\n3:南,1,1,0,0\n※注,,,,\n"
    entry |= {"population_parts": [1]}
    del entry["total_row"]
    assert rows_of(entry, data.encode()) == [["切山（1）", "1", "5", "2"], ["切山（2）", "2", "1", "1"], ["南", "3", "1", "1"]]


def test_snapshot_rows_skip_blank_and_repeated_rows():
    entry = {"lg_code": "122068", "header_rows": 1, "fields": {"area_name": 0, "population": 1, "households": 2},
             "total_row": "計", "blank_rows": True, "repeated_rows": True}
    data = "町名,人口,世帯\n新田,2,1\n港,,\n新田,2,1\n計,2,1\n"
    assert rows_of(entry, data.encode()) == [["新田", "", "2", "1"]]


def test_join_companion_adds_the_households_file_of_the_same_date(monkeypatch):
    entry = {"lg_code": "336220", "header_rows": 1, "date_pattern": "人口", "companion": {"date_pattern": "世帯", "keys": 1}}
    selected = snapshot(date(2026, 12, 1))
    monkeypatch.setattr(town_population, "latest", lambda *_: selected)
    monkeypatch.setattr(town_population.site, "get_bytes", lambda *_, **__: "地区,世帯\n原,1\n".encode())
    joined = town_population.join_companion(entry, selected, "地区,人口\n原,2\n".encode(), date(2026, 12, 26))
    assert joined.decode().splitlines()[1] == "原,2,1"
    with pytest.raises(ValueError, match="different areas"):
        town_population.join_companion(entry, selected, "地区,人口\n森,2\n".encode(), date(2026, 12, 26))
    monkeypatch.setattr(town_population, "latest", lambda *_: snapshot(date(2026, 11, 1)))
    with pytest.raises(ValueError, match="different dates"):
        town_population.join_companion(entry, selected, b"", date(2026, 12, 26))


def test_build_reads_a_file_that_arrives_on_a_later_try(monkeypatch):
    from scripts.build_city import load_items
    item = next(i for i in load_items() if i["id"] == "town_population")
    entry = {"lg_code": "012025", "header_rows": 1, "fields": {"area_name": 0, "population": 1, "households": 2},
             "total_row": "計"}
    replies = [b"", b"", "町名,人口,世帯\n東,2,1\n計,2,1\n".encode()]
    waits = []
    monkeypatch.setattr(town_population, "latest", lambda *_: snapshot(date(2026, 12, 1)))
    monkeypatch.setattr(town_population.site, "get_bytes", lambda *_, **__: replies.pop(0))
    monkeypatch.setattr(town_population.time, "sleep", waits.append)
    _, result = town_population.build(entry, item, date(2026, 12, 26))
    assert [(r["area_name"], r["population"]) for r in result.rows] == [("東", "2")]
    assert waits == list(town_population.RELEASE_RETRY_WAITS)


def test_build_names_the_file_that_never_arrives(monkeypatch):
    entry = {"lg_code": "012025", "format": "XLS"}
    selected = snapshot(date(2026, 12, 1))
    monkeypatch.setattr(town_population, "latest", lambda *_: selected)
    monkeypatch.setattr(town_population.site, "get_bytes", lambda *_, **__: b"")
    monkeypatch.setattr(town_population.time, "sleep", lambda _: None)
    with pytest.raises(ValueError, match="Missing population release"):
        town_population.build(entry, {}, date(2026, 12, 26))


def test_companion_file_is_read_on_a_later_try(monkeypatch):
    entry = {"lg_code": "336220", "header_rows": 1, "companion": {"date_pattern": "世帯", "keys": 1}}
    selected = snapshot(date(2026, 12, 1))
    replies = [b"", "地区,世帯\n原,1\n".encode()]
    monkeypatch.setattr(town_population, "latest", lambda *_: selected)
    monkeypatch.setattr(town_population.site, "get_bytes", lambda *_, **__: replies.pop(0))
    monkeypatch.setattr(town_population.time, "sleep", lambda _: None)
    joined = town_population.join_companion(entry, selected, "地区,人口\n原,2\n".encode(), date(2026, 12, 26))
    assert joined.decode().splitlines()[1] == "原,2,1"


def test_annual_district_file_that_never_arrives_is_named(monkeypatch):
    entry = {"lg_code": "012025", "annual_district_files": ["支所"]}
    monkeypatch.setattr(town_population, "latest", lambda *_: snapshot(date(2026, 12, 1)))
    monkeypatch.setattr(town_population.site, "get_bytes", lambda *_, **__: b"")
    monkeypatch.setattr(town_population.time, "sleep", lambda _: None)
    with pytest.raises(ValueError, match="Missing population release"):
        town_population.all_periods(entry, {}, snapshot(date(2026, 12, 1)), "町名,人口\n東,2\n".encode(), date(2026, 12, 26))


def test_kakogawa_register_is_read_on_a_later_try(monkeypatch):
    from municipalities.kakogawa_population import releases
    portal = "https://example.jp"
    package = {"name": "jinkoutokei_1", "organization": {"name": "kakogawashi"}, "license_id": "cc-by",
               "resources": [{"name": "町丁別住民基本台帳人口", "url": f"{portal}/a.csv", "format": "CSV"}]}
    header = "団体名,基準日,住所コード,町名,大字名,人口総数（人）,人口男（人）,人口女（人）,世帯数（世帯）"
    files = [b"", f"{header}\n兵庫県加古川市,令和8年4月1日,1,東,,3,1,2,1\n".encode()]

    def get_bytes(url, **_):
        if url.endswith(".csv"):
            return files.pop(0)
        return json.dumps({"result": {"results": [package]}}).encode()

    monkeypatch.setattr(town_population.site, "get_bytes", get_bytes)
    monkeypatch.setattr(town_population.time, "sleep", lambda _: None)
    assert list(releases(portal)) == [(date(2026, 4, 1), [(f"{portal}/a.csv", ["東", "1", "3", "1", "2"])])]


def test_latest_uses_the_date_registered_for_a_file_without_one():
    entry = {"title": "町名別人口", "page_url": "", "license": "", "file_url": "file.csv", "file_date": date(2026, 4, 1)}
    assert town_population.latest(entry, date(2026, 12, 26)).reference_date == date(2026, 4, 1)


def test_catalog_snapshots_read_the_date_from_the_file_name(monkeypatch):
    entry = {"lg_code": "262099", "portal": "https://data.bodik.jp", "organization": "262099", "keyword": "人口と世帯数",
             "date_from_url": True, "reiwa": True, "date_pattern": r"/r0?(?P<year>1\d|\d)\.?(?P<month>\d{2})[^/]*$"}
    files = ["r070401_1.csv", "r8.10.1-_2.csv", "r5.04.csv"]
    package = catalog.Package("1", "【長岡京市】人口と世帯数", "", "https://data.bodik.jp/dataset/1", "CC BY 4.0",
                              [catalog.Resource("行政区別人口及び世帯数", f"https://data.bodik.jp/download/{f}", "CSV", "")
                               for f in files])
    monkeypatch.setattr(town_population.catalog, "packages", lambda *_: [package])
    monkeypatch.setattr(town_population.catalog, "owned_by", lambda _, packages: packages)
    snapshots = town_population.catalog_snapshots(entry)
    assert [s.reference_date for s in snapshots] == [date(2025, 4, 1), date(2026, 10, 1), date(2023, 4, 1)]


def test_history_preserves_each_date_and_source(monkeypatch):
    from scripts.build_city import load_items
    item = next(i for i in load_items() if i["id"] == "town_population")
    entry = dict(lg_code="012025", history=True, latest_period=True, row_date="時点",
                 fields=dict(area_name="町名", population=["男", "女"], households="世帯"))
    def release(year, url, modified=""):
        return town_population.Snapshot(date(year, 1, 1), catalog.Source(
            "町別人口", "", url, "CSV", modified, "", "CC-BY-4.0"))
    files = {"a": "2024/1/1,東,1,2,1\n2024/2/1,東,2,2,2\n",
             "b": "2025/1/1,東,3,2,2\n2025/3/1,東,9,9,9\n"}
    monkeypatch.setattr(town_population, "website_snapshots", lambda _: [
        release(2024, "old"), release(2024, "a", "2024-03-01"), release(2025, "b"), release(2026, "future")])
    misses = [b""]
    monkeypatch.setattr(town_population.time, "sleep", lambda _: None)
    monkeypatch.setattr(town_population.site, "get_bytes", lambda url, **kw: misses.pop() if misses else (
        "時点,町名,男,女,世帯\n" + files[url]).encode())
    latest, result = town_population.build(entry, item, date(2025, 2, 1))
    assert latest.url == "b"
    assert [(r["reference_date"], r["_source_url"]) for r in result.rows] == [
        ("2024-01-01", "a"), ("2024-02-01", "a"), ("2025-01-01", "b")]
    files["b"] = files["a"]
    with pytest.raises(ValueError, match="Overlapping"):
        town_population.build(entry, item, date(2025, 2, 1))


    entry["all_release_files"] = True
    files["old"] = files["a"]
    files["b"] = "2024/3/1,東,4,2,2\n"
    monkeypatch.setattr(town_population, "website_snapshots", lambda _: [
        release(2024, "a"), release(2024, "old"), release(2024, "b")])
    latest, result = town_population.build(entry, item, date(2025, 2, 1))
    assert latest.url == "b"
    assert [r["reference_date"] for r in result.rows] == ["2024-01-01", "2024-02-01", "2024-03-01"]
    files["b"] = "2024/1/1,東,4,2,2\n"
    with pytest.raises(ValueError, match="Overlapping"):
        town_population.build(entry, item, date(2025, 2, 1))


def test_history_checks_package_owner_and_terms(monkeypatch):
    import json
    entry = dict(lg_code="012025", history=True, only_package=True, keyword="人口", organization="012025",
                 portal="https://example.jp", page_url="https://example.jp/dataset/012025_pop",
                 date_pattern=r"(?P<era>平成|令和)(?P<year>\d+)年", catalog_licenses=["cc-by"])
    package = dict(id="abc", name="012025_pop", title="人口", metadata_modified="2025-02-01",
                   license_id="cc-by", organization=dict(name="012025", title="函館市"),
                   resources=[dict(name="令和7年", format="CSV", url="https://example.jp/data.csv")])
    monkeypatch.setattr(town_population.site, "get_bytes", lambda url, **kw: json.dumps({"result": package}).encode())
    assert town_population.latest(entry, date(2025, 3, 1)).reference_date == date(2025, 1, 1)
    package["license_id"] = ""
    with pytest.raises(ValueError, match="license"):
        town_population.latest(entry, date(2025, 3, 1))
    package["organization"]["name"] = "012033"
    with pytest.raises(ValueError, match="publisher"):
        town_population.latest(entry, date(2025, 3, 1))


def test_town_blocks_reset_town_between_blocks():
    book = openpyxl.Workbook()
    sheet = book.active
    sheet.append(["令和4年12月31日現在", "町丁・字名"])
    sheet.append([])
    for _ in range(4):
        sheet.append([])
    sheet.append(["東１丁目", "", 3, 5, 2, 3, "西", "1丁目", 2, 4, 2, 2])
    sheet.append(["", "２丁目", 1, 2, 1, 1, "", "2丁目", 4, 7, 2, 5])
    def parse():
        buf = io.BytesIO()
        book.save(buf)
        return town_population.town_blocks({"town_blocks": {"Sheet": [0, 6]}, "block_date": "令和4年12月31日"}, buf.getvalue())
    assert [r[0] for r in parse()[1:]] == ["東１丁目", "東２丁目", "西1丁目", "西2丁目"]
    sheet["G7"] = ""
    with pytest.raises(ValueError, match="chome"):
        parse()


def test_suppression_is_null_and_unexpected_tokens_fail(monkeypatch):
    from scripts.build_city import load_items
    item = next(i for i in load_items() if i["id"] == "town_population")
    entry = dict(lg_code="012025", file_url="a", title="地区", page_url="p", license="CC BY",
                 fields=dict(area_name="町", population="人数", households="世帯"),
                 masked_counts=["x"], masked_household_limit=2, total_row="合計")
    data = "町,人数,世帯\n東,10,5\n西,x,x\n合計,13,7\n"
    def parse(text):
        monkeypatch.setattr(town_population.site, "get_bytes", lambda *args, **kw: text.encode())
        return town_population.build(entry, item, date(2026, 1, 1))[1].rows
    assert parse(data)[1]["population"] is None
    assert parse(data)[1]["households"] is None
    with pytest.raises(ValueError, match="published total"):
        parse(data.replace("13,7", "14,8"))
    with pytest.raises(ValueError, match="Unexpected missing"):
        parse(data.replace("x,x", "x,?"))


def test_pivot_keeps_dates_apart_and_rejects_duplicate_measures():
    header = ["年次", "地区", "種別", "値"]
    rows = [header, ["2024", "東", "人口", "3"], ["2025", "東", "世帯", "1"]]
    assert town_population.pivot_counts(rows, header)[1:] == [["2024", "東", "3", ""], ["2025", "東", "", "1"]]
    with pytest.raises(ValueError, match="repeated"):
        town_population.pivot_counts(rows + rows[1:], header)


def test_resource_title_matches_by_id(monkeypatch):
    root = "https://example.jp/dataset/a/resource/"
    monkeypatch.setattr(town_population, "page_links", lambda _: [
        (root + "a", "2024年"), (root + "b", "2025年"), (root + "b/download/old.csv", "CSV")])
    e = dict(page_url=root, resource_titles=True, title="人口", date_from_title=True,
             date_pattern=r"(?P<year>\d+)年", license="CC BY")
    assert town_population.website_snapshots(e)[0].reference_date == date(2025, 1, 1)


def test_tab_separated_release_preserves_quoted_header():
    raw = '町名\t"総数\n人"\n東\t1\n'.encode()
    assert town_population.read_rows({"allow_tsv": True}, raw) == [["町名", "総数\n人"], ["東", "1"]]


def test_annual_counts_preserve_year_and_omit_section_totals():
    rows = [["住基"], ["", "", "令和6年"], ["", "", "人口", "", "", "世帯数"],
            ["", "", "", "男", "女", ""], ["総数", "", "5", "3", "2", "4"],
            ["北町", "", "5", "3", "2", "4"], ["", "新田", "5", "3", "2", "4"],
            ["注：各年1月1日現在"]]
    assert town_population.annual_counts(rows, ["北町"])[1:] == [
        ["2024-01-01", "総数", "5", "3", "2", "4"],
        ["2024-01-01", "北町新田", "5", "3", "2", "4"],
    ]
    with pytest.raises(ValueError, match="reference date"):
        town_population.annual_counts(rows[:-1], [])


def test_horizontal_area_columns_keep_date_and_check_labels():
    rows = [["令和7年4月1日"], ["町", "東", "西"], ["人口", "5", "X"], ["世帯", "3", "X"]]
    assert town_population.horizontal_areas(rows, ["町", "人口", "世帯"]) == [
        rows[0], ["町", "人口", "世帯"], ["東", "5", "3"], ["西", "X", "X"]]
    with pytest.raises(ValueError, match="Unexpected"):
        town_population.horizontal_areas(rows, ["町", "世帯", "人口"])


def test_zero_population_can_have_unknown_households():
    e = dict(lg_code="282197", fields=dict(area_name="町", population="人口", households="世帯"),
             total_row="合計", population_parts=["男", "女"], empty_households_at_zero=True)
    snap = town_population.Snapshot(date(2022, 7, 31), catalog.Source("a", "", "a", "CSV", "", "", "CC BY"))
    data = "町,人口,世帯,男,女\n東,0,,,\n合計,0,0,0,0\n"
    assert town_population.snapshot_rows(e, snap, data.encode())[1][4:6] == ["0", ""]
    with pytest.raises(ValueError, match="missing or invalid"):
        town_population.snapshot_rows(e, snap, data.replace("東,0", "東,1").encode())


def test_month_prefix_checks_publisher_and_needs_date_in_table():
    e = dict(lg_code="282197", date_from_url=True, only_package=True, body_date_pattern="date",
             date_pattern=r"/(?P<year>20\d\d)(?P<month>\d\d)gyouseichou.xls$")
    r = catalog.Resource("行政町", "https://example.org/202207gyouseichou.xls", "XLS", "")
    p = catalog.Package("a", "人口", "", "a", "", [r], organization="282197")
    assert town_population.dated_resources(e, p).resources == [r]
    with pytest.raises(ValueError, match="publisher"):
        town_population.dated_resources(e | {"lg_code": "202207"}, p)
    with pytest.raises(ValueError, match="in-file date"):
        town_population.dated_resources(e | {"body_date_pattern": ""}, p)


def test_ward_archive_checks_summary_and_discards_totals():
    import zipfile

    def archive(population="12"):
        data = io.BytesIO()
        with zipfile.ZipFile(data, "w") as z:
            prefix = "年月日,全国地方公共団体コード,市区名,"
            counts = "世帯数［世帯］,人口総数［人］,男［人］,女［人］"
            z.writestr("summary.csv", (prefix + counts + "\n2026/2/28,141003,横浜市,5,12,5,7\n"
                                     "2026/2/28,141011,鶴見区,5,12,5,7\n").encode())
            z.writestr("ward.csv", (prefix + "町名," + counts + ",\n"
                                   f"2026/2/28,141011,鶴見区,－,5,{population},5,7,\n"
                                   "2026/2/28,141011,鶴見区,東,X,X,X,X,\n\x1a,,,,,,,,\n").encode())
        return data.getvalue()

    assert town_population.ward_archive(archive(), "141003", 1)[1:] == [
        ["2026/2/28", "鶴見区", "東", "X", "X", "X", "X"]]
    with pytest.raises(ValueError, match="totals differ"):
        town_population.ward_archive(archive("13"), "141003", 1)
    with pytest.raises(ValueError, match="archive size"):
        town_population.ward_archive(archive(), "141003", 2)


def test_register_dates_cross_eras_and_are_not_inferred_from_the_filename():
    from municipalities.kakogawa_population import periods
    header = ["団体名", "基準日", "住所コード", "町名", "大字名", "人口総数（人）", "人口男（人）",
              "人口女（人）", "世帯数（世帯）"]
    rows = [["兵庫県加古川市", day, "1", "平荘町", "中山", "5", "x", "x", "x"]
            for day in ("平成31年4月1日", "令和元年5月1日")]
    assert list(periods([header, *rows])) == [date(2019, 4, 1), date(2019, 5, 1)]
    with pytest.raises(ValueError):
        periods([header, ["別の市", *rows[0][1:]]])


def test_district_totals_and_repeated_town_names():
    from municipalities.kakogawa_population import district
    rows = [[""] * 9 for _ in range(11)]
    rows[2][1], rows[3][5] = "神野町", "令和７年"
    rows[5][6:] = ["総数", "男", "女"]
    rows[7][1], rows[7][5:] = "総数", ["3", "6", "4", "2"]
    for i, name in enumerate(["石守", "〃"], 8):
        rows[i][1:3] = [name, str(i-7)]
        rows[i][5:] = [str(i-7), "3", "2", "1"]
    rows[10][1] = "各年10月１日現在"
    assert district(rows, 2025)[0][1][0] == "神野町石守2丁目"
    rows[7][5] = "4"
    with pytest.raises(ValueError, match="totals differ"):
        district(rows, 2025)


@pytest.mark.parametrize("wards", [False, True])
def test_local_register(tmp_path, monkeypatch, wards):
    import json
    from scripts.build_city import load_items
    item = next(i for i in load_items() if i["id"] == "town_population")
    monkeypatch.chdir(tmp_path)
    path = tmp_path / "data/town_population/town_population.ndjson"
    path.parent.mkdir(parents=True)
    entry = dict(lg_code="011002", title="町別", page_url="https://example.org/",
                 license="CC-BY-4.0", register_project=tmp_path.name, register_type="町丁")
    if wards:
        entry.update(register_wards=["01101"], register_level="area_level", register_type="4")
    town = dict(city_code="01101" if wards else "01100", city_and_county="中央区",
                street_address="東町", area_level=4, row_type="町丁", row_order=1,
                as_of_date="2025-01-01", population_total="23", household_total="",
                source_url="https://example.org/a")
    records = [dict(town, row_type="市", area_level=0), town,
               dict(town, row_order=2, population_total="X", source_url="https://example.org/b"),
               dict(town, as_of_date="2027-01-01")]
    path.write_text("".join(json.dumps(r) + "\n" for r in records))
    _, result = town_population.build(entry, item, date(2026, 1, 1))
    first, second = result.rows
    assert first["area_name"] == ("中央区" if wards else "") + "東町〔行順1〕"
    assert first["households"] is None and second["population"] is None
    assert second["_source_url"] == "https://example.org/b"
    path.write_text(json.dumps(dict(town, city_code="99999")))
    with pytest.raises(ValueError, match="municipality"):
        town_population.build(entry, item, date(2026, 1, 1))


def test_fiscal_counts():
    rows = [[], [], [], ["地区名　年度", "令 和 ７ 年 度", "", "", "", ""],
            ["", "世帯数", "合 計", "", "", "一世帯当たりの人員"], ["", "", "", "男", "女", ""],
            ["東 町", "3", "7", "4", "3", "2.33"], ["合計", "3", "7", "4", "3", "2.33"],
            ["各年４月１日現在"], ["住民基本台帳人口"]]
    assert town_population.fiscal_counts(rows)[1] == ["2025-04-01", "東町", "3", "7", "4", "3"]
    rows[8] = ["各年１月１日現在"]
    with pytest.raises(ValueError, match="reference date"):
        town_population.fiscal_counts(rows)


def test_cumulative_dates_and_known_conflicts(monkeypatch):
    from scripts.build_city import load_items
    item = next(i for i in load_items() if i["id"] == "town_population")
    entry = dict(lg_code="012025", title="人口", file_url="https://example.org/towns.csv",
                 page_url="https://example.org/", license="CC-BY-4.0",
                 latest_period=True, all_periods=True, row_date="時点",
                 fields=dict(area_name="町名", population="計", households="世帯"),
                 population_parts=["男", "女"], total_row="総数",
                 conflicting_dates=[date(2024, 1, 1)],
                 part_differences={date(2024, 2, 1): {"東": 1}})
    rows = ("時点,町名,男,女,計,世帯\n2024/1/1,総数,1,1,2,1\n2024/1/1,総数,2,1,3,1\n"
            "2024/2/1,東,1,1,3,1\n2024/3/1,東,2,2,4,2\n2024/2/1,総数,2,1,3,1\n"
            "2024/3/1,総数,2,2,4,2\n2025/1/1,東,0,0,0,0\n")
    monkeypatch.setattr(town_population.site, "get_bytes", lambda *a, **kw: rows.encode())
    _, result = town_population.build(entry, item, date(2024, 4, 1))
    assert [(r["reference_date"], int(r["population"])) for r in result.rows] == [
        ("2024-02-01", 3), ("2024-03-01", 4)]
    with pytest.raises(ValueError, match="differs from the sum"):
        town_population.build(entry | {"part_differences": {}}, item, date(2024, 4, 1))
    with pytest.raises(ValueError, match="Missing reference date"):
        rows += ",東,0,0,0,0\n"
        town_population.build(entry, item, date(2024, 4, 1))


def test_office_register_monthly_totals():
    book = openpyxl.Workbook()
    for title, total in [("R８.1.1 ", 3), ("H19.3.1", 4)]:
        sheet = book.create_sheet(title)
        sheet.append(["支所・町別人口・世帯集計表"])
        sheet.append(["資料：住民基本台帳" + ("及び外国人登録" if title.startswith("H") else "")])
        sheet.append(["注"])
        sheet.append(["支所名", "行政町名", "人口総数", "人口男性", "人口女性", "世帯数"])
        sheet.append(["本庁", "東町　", 3, 1, 2, 2])
        sheet.append(["本庁", "支所合計", 3, 1, 2, 2])
        sheet.append(["本庁", None, 3, 1, 2, 2])
        sheet.append(["合計", None, total, 1, 2, 2])
    book.remove(book.worksheets[0])
    data = io.BytesIO()
    book.save(data)
    with pytest.raises(ValueError, match="Unbalanced"):
        town_population.office_register(data.getvalue(), {})
    entry = {"unbalanced_months": [date(2007, 3, 1)]}
    rows = town_population.office_register(data.getvalue(), entry)
    assert rows[1:] == [["2026-01-01", "東町", "3", "2"], ["2026-01-01", "合計", "3", "2"]]


def test_district_blocks_separates_subtotals_and_checks_layout():
    rows = [
        [], [], ["基準日"],
        ["地区", "", "世帯数", "人口", "", "", "", "世帯数", "人口", "", ""],
        ["", "", "", "総数", "男", "女", "", "", "総数", "男", "女"],
        ["全市", "", "3", "5", "2", "3", "乙町", "2", "3", "1", "2"],
        ["地区計", "", "3", "5", "2", "3", "甲町", "1", "2", "1", "1"],
    ]
    result = town_population.district_blocks(rows, [2, 7], "基準日")
    assert result[1:] == [["全市", "3", "5", "2", "3"],
                          ["乙町", "2", "3", "1", "2"], ["甲町", "1", "2", "1", "1"]]
    with pytest.raises(ValueError):
        town_population.district_blocks(rows, [2], "基準日")
    with pytest.raises(ValueError):
        town_population.district_blocks(rows, [2, 7], "別の日")


def test_japanese_month_in_district_rows():
    assert town_population.row_date("平成31年4月", True) == date(2019, 4, 30)
    assert town_population.row_date("令和元年5月", True) == date(2019, 5, 31)
    assert town_population.row_date("令和２年２月", True) == date(2020, 2, 29)
    pattern = r"(?P<era>H|R)(?P<year>\d+)\.(?P<month>\d+)"
    assert town_population.reference_date("R8.12", pattern, {}) == date(2026, 12, 1)
    assert town_population.reference_date("H30.1", pattern, {}) == date(2018, 1, 1)


def test_single_visible_part_requires_explicit_setting_and_exact_total():
    entry = {"lg_code": "162043", "population_parts": ["男", "女"],
             "fields": {"area_name": "区", "population": "計", "households": "世帯"}}
    snapshot = town_population.Snapshot(
        date(2026, 12, 1), catalog.Source("人口", "", "file.csv", "CSV", "", "", "CC BY")
    )
    data = "区,計,世帯,男,女\n東,3,2,,3\n"
    with pytest.raises(ValueError, match="sum of its parts"):
        town_population.snapshot_rows(entry, snapshot, data.encode())
    entry["allow_partial_parts"] = True
    assert town_population.snapshot_rows(entry, snapshot, data.encode())[1][4:6] == ["3", "2"]
    for parts in ("3,", ",2", ",", "X,3"):
        row = f"区,計,世帯,男,女\n東,3,2,{parts}\n".encode()
        if parts == "3,":
            assert town_population.snapshot_rows(entry, snapshot, row)[1][4] == "3"
        else:
            with pytest.raises(ValueError, match="sum of its parts"):
                town_population.snapshot_rows(entry, snapshot, row)


def test_monthly_districts_validate_year_and_split_districts():
    areas = ["北地区", "南地区"]
    header = ["年/月", "年", *[a + m for a in areas for m in ("世帯数", "人口総数", "男性人口", "女性人口")]]
    values = ["1", "3", "1", "2", "4", "9", "5", "4"]
    rows = [header, ["Apr-19", "H31", *values], ["May-19", "R1", *values], ["Feb-24", "R6", *values]]
    result = town_population.monthly_districts(rows, areas)
    assert len(result) == 7
    assert result[1] == ["2019-04-30", "北地区", "1", "3", "1", "2"]
    assert result[4] == ["2019-05-31", "南地区", "4", "9", "5", "4"]
    assert result[-1][0] == "2024-02-29"
    with pytest.raises(ValueError, match="years disagree"):
        town_population.monthly_districts([header, ["Feb-24", "R5", *values]], areas)
    with pytest.raises(ValueError, match="header"):
        town_population.monthly_districts(rows, areas[::-1])
    with pytest.raises(ValueError, match="monthly district row"):
        town_population.monthly_districts([header, ["Feb-24", "R6", *values[:-1]]], areas)


def test_listing_month_allows_verified_day_only_in_same_month(monkeypatch):
    monkeypatch.setattr(town_population, "page_links", lambda _: [("a.csv", "2014年8月")])
    entry = dict(page_url="index", title="地区別人口", license="CC BY", date_from_title=True,
                 date_pattern=r"(?P<year>\d+)年(?P<month>\d+)月", month_end=True,
                 reference_dates={date(2014, 8, 31): date(2014, 8, 29)})
    assert town_population.website_snapshots(entry)[0].reference_date == date(2014, 8, 29)
    entry["reference_dates"][date(2014, 8, 31)] = date(2014, 9, 1)
    with pytest.raises(ValueError, match="outside the listed month"):
        town_population.website_snapshots(entry)
    entry["file_link"] = "2014年"
    assert town_population.website_snapshots(entry)[0].source.url == "a.csv"


def test_district_archive_checks_dates_scope_and_excludes_subtotals():
    import zipfile

    def archive(note="（日本人のみ）", name="R0202.xlsx"):
        book = openpyxl.Workbook()
        sheet = book.active
        sheet.append(["行政区別人口統計表"])
        sheet.append(["R2.2.29 現在"])
        sheet.append(["自治区等の名称", "", "世帯数(世帯)", "人口(人)", "", "", "備考"])
        sheet.append(["", "", "", "男", "女", "計", ""])
        sheet.append(["北", "東", 3, 2, 4, 6, ""])
        sheet.append(["", "西", 4, 3, 5, 8, ""])
        sheet.append(["北地区計", "", 7, 5, 9, 14, ""])
        sheet.append(["市計", "", 7, 5, 9, 14, note])
        sheet.append(["外国人", "", 1, 1, 1, 2, ""])
        sheet.append(["総人口", "", 8, 6, 10, 16, ""])
        content = io.BytesIO()
        book.save(content)
        output = io.BytesIO()
        with zipfile.ZipFile(output, "w") as z:
            z.writestr("年度/" + name, content.getvalue())
        return output.getvalue()

    entry = {"district_archive": True, "total_row": "市計"}
    assert town_population.read_rows(entry, archive(), "ZIP")[1:] == [
        ["2020-02-29", "北東", "3", "2", "4", "6"],
        ["2020-02-29", "北西", "4", "3", "5", "8"],
        ["2020-02-29", "市計", "7", "5", "9", "14"],
    ]
    with pytest.raises(ValueError, match="scope changed"):
        town_population.read_rows(entry, archive("外国人含む"), "ZIP")
    with pytest.raises(ValueError, match="differs from file"):
        town_population.read_rows(entry, archive(name="R0203.xlsx"), "ZIP")


def test_annual_district_tables_must_agree():
    entry = {"lg_code": "202070", "month": 4}

    def table(value, name="東"):
        return [["#property", "", "", "", "", "2020"], [], [], ["a", "202070", name, "", "", value]]

    def read(average, name="東"):
        return town_population.annual_district_rows(entry, [table("10"), table("3", name), table(average)])

    assert read("3.33")[1] == ["2020-04-01", "東", "10", "3"]
    with pytest.raises(ValueError, match="mismatched"):
        read("3.33", "西")
    with pytest.raises(ValueError, match="average differs"):
        read("3.32")
    entry["average_exceptions"] = {date(2020, 4, 1): {"東": [10, 3, "3.32"]}}
    assert read("3.32")[1][-2:] == ["10", "3"]
    with pytest.raises(ValueError, match="average differs"):
        read("3.31")
