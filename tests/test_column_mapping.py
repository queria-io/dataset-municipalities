from datetime import date

import pytest

from municipalities import judge
from scripts import build_city


@pytest.fixture(scope="module")
def definitions():
    return {item["id"]: item for item in build_city.load_items()}


def read_rows(definitions, name, *rows):
    item = definitions[name]
    aliases = build_city.load_aliases() | item.get("aliases", {})
    return judge.judge(item, item["columns"], aliases, rows, "014346", "", date(2026, 12, 28)).rows


def test_header_variants_are_unambiguous(definitions):
    for item in definitions.values():
        names = [judge.header_key(c["name"]) for c in item["columns"]]
        assert len(names) == len(set(names)), item["id"]


def test_fill_only_empty_cells_before_deduplication(definitions):
    rows = read_rows(definitions, "aed",
                     ["名称", "住所", "名称カナ", "ID", "識別情報", "設置場所_緯度", "緯度", "設置位置"],
                     ["会館", "○○市", "カイカン", "", "A", "35", "36"],
                     ["会館", "○○市", "カイカン", "", "B", "35", "36"],
                     ["会館", "○○市", "カイカン", "C", "D", "35", ""])
    assert [(r["ID"], r["名称_カナ"], r["緯度"]) for r in rows] == [
        ("A", "カイカン", "36"), ("B", "カイカン", "36"), ("C", "カイカン", "")]


def test_fire_hydrant_numbers_and_unconfirmed_coordinates(definitions):
    rows = read_rows(definitions, "fire_hydrant",
                     ["種別", "名称", "X座標", "Y座標", "_id", "口径/容量"],
                     ["消火栓", "A-1", "-123", "456", "1", "100"],
                     ["消火栓", "A-2", "-123", "456", "2", "100"])
    assert [r["ID"] for r in rows] == ["A-1", "A-2"]
    assert all(not r["緯度"] and not r["経度"] and not r["口径"] for r in rows)
    assert read_rows(definitions, "fire_hydrant", ["種別", "名称"], ["消火栓", "公園"])[0]["ID"] == ""


def test_duplicate_header_and_separate_meanings(definitions):
    rows = read_rows(definitions, "cultural_property", ["名称", "文化財分類", "URL", "URL", "員数"],
                     ["絵", "美術", "", "https://example.org", "2枚"])
    assert rows[0]["URL"] == "https://example.org"
    assert not rows[0]["員数（数）"] and not rows[0]["員数（単位）"]


def test_header_punctuation_and_instructions(definitions):
    row = read_rows(definitions, "tourism",
                    ["名称", "住所", "料金_詳細", "盲導犬・介助犬_聴導犬同伴", "字幕\n（プルダウンから選択）"],
                    ["公園", "○○市", "無料", "可", "有"])[0]
    assert (row["料金(詳細)"], row["盲導犬・介助犬、聴導犬同伴"], row["字幕"]) == ("無料", "可", "有")


def test_building_numbers_do_not_split_facilities(definitions):
    rows = read_rows(definitions, "public_facility",
                     ["施設名", "所在地", "棟名称", "施設番号"],
                     ["会館", "○○市", "東", "1"], ["会館", "○○市", "西", "2"],
                     ["図書館", "○○市", "別館", "3"], ["図書館", "○○市", "本館", "3"])
    assert [(r["名称"], r["ID"]) for r in rows] == [("会館", ""), ("図書館", "3")]


def test_departments_are_kept_together(definitions):
    rows = read_rows(definitions, "hospital",
                     ["名称", "住所", "医療機関の種類", "診療科目", "診療科目1", "診療科目2"],
                     ["診療所", "○○市", "診療所", "", "内科", "小児科"],
                     ["病院", "○○市", "病院", "眼科", "内科", "小児科"])
    assert [r["診療科目"] for r in rows] == ["内科、小児科", "眼科"]


def test_definition_and_alternate_headers_have_consistent_targets(definitions):
    for item in definitions.values():
        columns = {judge.header_key(c["name"]): c["name"] for c in item["columns"]}
        for heading, target in item.get("alternate_headers", {}).items():
            assert target in columns.values()
            assert columns.setdefault(judge.header_key(heading), target) == target


def test_numbered_fields_and_categories_do_not_supply_facility_values(definitions):
    rows = read_rows(definitions, "preschool", ["園名", "住所", "認定", "定員", "No", "番号", "_id"],
                     ["幼稚園", "○○市", "1号", "10", "1", "1", "7"])
    assert not rows[0]["ID"] and not rows[0]["収容定員"]


def test_cultural_property_with_coordinates_is_not_a_section(definitions):
    rows = read_rows(definitions, "cultural_property", ["名称", "文化財分類", "緯度", "経度"],
                     ["", "", "35", "139"])
    assert rows[0]["緯度"] == "35"


def test_xls_designation_date_respects_workbook_epoch(monkeypatch):
    from types import SimpleNamespace

    import xlrd

    from municipalities import read

    values = [["指定年月日"], [1.0], [2.0]]
    sheet = SimpleNamespace(nrows=3, row_values=values.__getitem__,
                            cell_type=lambda i, j: xlrd.XL_CELL_DATE if i == 1 else xlrd.XL_CELL_NUMBER)
    workbook = SimpleNamespace(datemode=1, sheet_by_index=lambda i: sheet)
    monkeypatch.setattr(xlrd, "open_workbook", lambda **kwargs: workbook)
    assert read.read(b"", "XLS").rows == [["指定年月日"], ["1904-01-02"], ["2"]]


def test_variant_required_headers_can_follow_a_title(definitions):
    rows = read_rows(definitions, "public_facility", ["名称"],
                     ["名称（必須）", "所在地（連結表記）"], ["公民館", "○○市"])
    assert [(r["名称"], r["所在地_連結表記"]) for r in rows] == [("公民館", "○○市")]


@pytest.mark.parametrize("address", ["所在地_連結表記", "所在地_町字", "所在地_番地以下"])
def test_property_address_identifies_an_unnamed_row(definitions, address):
    rows = read_rows(definitions, "cultural_property", ["名称", "文化財分類", address],
                     ["", "建造物", "○○"], ["", "小見出し", ""])
    assert [r[address] for r in rows] == ["○○"]


@pytest.mark.parametrize(("item", "heading", "target"), [
    ("public_facility", "休館日", "利用可能時間特記事項"),
    ("hospital", "休診曜日", "診療日時特記事項"),
    ("tourism", "定休日", "利用可能日時特記事項"),
    ("public_toilet", "利用可能日", "利用可能時間特記事項"),
])
def test_one_schedule_note_keeps_the_heading(definitions, item, heading, target):
    rows = read_rows(definitions, item, ["名称", "所在地_連結表記", heading, target, "設置位置"],
                     ["施設", "○○市", "月曜", "", "入口"], ["別館", "○○市", "火曜", "無休", "入口"])
    assert [r[target] for r in rows] == [f"{heading}：月曜", "無休"]


@pytest.mark.parametrize("reverse", [True, False])
def test_supplement_label_survives_deduplication(definitions, reverse):
    data = [["公園", "○○市", "", "コウエン"], ["公園", "○○市", "コウエン", ""]]
    rows = read_rows(definitions, "public_facility", ["名称", "住所", "名称_カナ", "ふりがな"],
                     *(reversed(data) if reverse else data), ["会館", "○○市", "カイカン", "カイカン"])
    assert len(rows) == 2
    assert rows[0]["_fixes"].count("supplemented_column") == 1
    assert "supplemented_column" not in rows[1]["_fixes"]


def test_owners_only_come_from_existing_standard_column(definitions):
    rows = read_rows(definitions, "cultural_property",
                     ["名称", "文化財分類", "所有者等", "所有者", "owner", "所有者等"],
                     ["公園", "史跡", "", "非公開", "非公開", "非公開"],
                     ["別館", "建造物", "市", "非公開", "", ""])
    assert [r["所有者等"] for r in rows] == ["", "市"]


def test_supplement_is_written_to_the_corrections_list(definitions, tmp_path, monkeypatch):
    import duckdb

    from municipalities import catalog, national_keys

    item = definitions["public_facility"]
    source = catalog.Source("公共施設", "一覧", "https://example.org/data.csv", "CSV", "", "", "")
    result = judge.judge(item, item["columns"], item["aliases"],
                         [["名称", "所在地_連結表記", "名称_カナ", "ふりがな", "休館日"],
                          ["会館", "○○市", "", "カイカン", "月曜"],
                          ["会館", "○○市", "カイカン", "", "月曜"]],
                         "014346", "", date.today())
    national_keys.assign(item, "014346", result.rows)
    monkeypatch.setattr(build_city, "BUILD", tmp_path)
    build_city.write_tables({"lg_code": "014346"}, [(item, source, result)])
    with duckdb.connect() as conn:
        corrections, = conn.execute('select "直した箇所" as corrections from read_parquet(?)',
                                    [str(tmp_path / "ods_public_facility.parquet")]).fetchone()
    assert corrections.count("supplemented_column") == 1
    assert [i.count for i in result.issues if i.label == "supplemented_column"] == [1]


def test_private_free_text_and_unverified_contacts_are_not_supplemented(definitions):
    rows = read_rows(definitions, "cultural_property",
                     ["名称", "文化財分類", "備考", "備考", "電話番号", "連絡先電話番号", "availableDateNote"],
                     ["公園", "史跡", "", "非公開", "", "非公開", "非公開"])
    assert not any(rows[0][k] for k in ("備考", "電話番号", "利用可能日時特記事項"))


def test_address_column_in_a_separate_summary_is_no_longer_an_address(definitions):
    rows = read_rows(definitions, "cultural_property",
                     ["名称", "文化財分類", "指定年月日", "所在地"],
                     ["石橋", "史跡", "", "○○町"],
                     ["", "", "", "○○村"],
                     ["", "指定区分", "件数", "内訳"],
                     ["", "県指定", "2", "史跡2"],
                     ["", "計", "2", ""],
                     ["", "", "", "○○市"])
    assert [r["所在地_連結表記"] for r in rows] == ["○○町", "○○村", "○○市"]


@pytest.mark.parametrize(("lat", "lng", "other_lat", "other_lng", "expected"), [
    ("35", "", "36", "139", ("35", "")),
    ("", "140", "36", "139", ("", "140")),
    ("35", "", "", "139", ("35", "")),
    ("", "", "36", "", ("", "")),
    ("35", "", "35", "139", ("35", "139")),
    ("", "139", "36", "139", ("36", "139")),
    ("", "", "36", "139", ("36", "139")),
])
def test_coordinates_come_from_one_pair(definitions, lat, lng, other_lat, other_lng, expected):
    row, = read_rows(definitions, "aed",
                     ["名称", "住所", "設置位置", "緯度", "経度", "設置場所_緯度", "設置場所_経度"],
                     ["会館", "○○市", "玄関", lat, lng, other_lat, other_lng])
    assert (row["緯度"], row["経度"]) == expected


@pytest.mark.parametrize(("headings", "values"), [
    (["緯度", "施設_緯度", "施設_経度"], ["35", "36", "139"]),
    (["緯度", "原点(経度)", "緯度(10進法)"], ["35", "139", "35"]),
    (["緯度", "経度", "緯度", "経度", "緯度", "経度"], ["35", "", "35", "", "36", "139"]),
])
def test_unrelated_coordinate_columns_never_form_a_pair(definitions, headings, values):
    row, = read_rows(definitions, "public_facility", ["名称", "住所", *headings], ["会館", "○○市", *values])
    assert (row["緯度"], row["経度"]) == ("35", "")


@pytest.mark.parametrize(("item", "left", "right", "other_left", "other_right"), [
    ("aed", "開始時間", "終了時間", "利用可能開始時間", "利用可能終了時間"),
    ("aed", "画像1", "画像1_ライセンス", "AED画像_画像", "AED画像_ライセンス"),
    ("cultural_property", "員数（数）", "員数（単位）", "数量", "単位"),
])
def test_related_values_must_agree(definitions, item, left, right, other_left, other_right):
    rows = read_rows(definitions, item,
                     ["名称", "住所", "設置位置", "文化財分類", left, right, other_left, other_right],
                     ["会館", "○○市", "入口", "史跡", "1", "", "2", "A"],
                     ["公園", "○○市", "入口", "史跡", "1", "", "1", "B"])
    assert [r[right] for r in rows] == ["", "B"]


def test_building_numbers_only_affect_supplemented_ids(definitions):
    rows = read_rows(definitions, "public_facility",
                     ["名称", "所在地_連結表記", "ID", "棟名称（必須）", "施設番号"],
                     ["会館", "○○市", "", "東", "1"], ["会館", "○○市", "", "西", "2"],
                     ["図書館", "○○市", "A", "東", "1"], ["図書館", "○○市", "B", "西", "2"])
    assert [r["ID"] for r in rows] == ["", "A", "B"]
    assert all("supplemented_column" not in r["_fixes"] for r in rows)


def test_source_checks_precede_supplementation(definitions):
    item = definitions["public_facility"]
    header = ["名称", "所在地_連結表記", *item["identifiers"]]
    data = ["会館", "○○市", "014346", "", "", ""]
    result = judge.judge(item, item["columns"], {},
                         [header + ["所在地_全国地方公共団体コード", "緯度", "経度"],
                          data + ["014346", "35", "139"]], "014346", "", date.today())
    assert result.rows[0]["緯度"] == "35"
    assert {i.column for i in result.issues if i.label == "empty_code"} == set(header[3:])
    assert judge.stage(True, result.issues, build_city.load_labels()) == 2


def test_empty_required_value_is_checked_before_deduplication(definitions):
    item = definitions["public_facility"]
    result = judge.judge(item, item["columns"], {},
                         [["名称", "所在地_連結表記", "名称"], ["", "○○市", "会館"], ["会館", "○○市", ""]],
                         "014346", "", date.today())
    assert len(result.rows) == 1
    assert any(i.label == "empty_value" and i.column == "名称" for i in result.issues)
    assert not any(i.label == "duplicate_row" for i in result.issues)


def test_certification_with_form_instructions_is_not_total_capacity(definitions):
    row, = read_rows(definitions, "preschool", ["園名", "住所", "認定（必須）", "定員"],
                     ["幼稚園", "○○市", "1号", "10"])
    assert not row["収容定員"]


def test_empty_id_column_does_not_split_buildings(definitions):
    rows = read_rows(definitions, "public_facility", ["名称", "所在地", "棟名称", "施設番号", "ID"],
                     ["会館", "○○市", "東", "1", ""], ["会館", "○○市", "西", "2", ""])
    assert [r["ID"] for r in rows] == [""]


def test_matching_earlier_coordinates_can_complete_a_standard_pair(definitions):
    row, = read_rows(definitions, "public_facility", ["名称", "住所", "緯度", "施設_緯度", "施設_経度"],
                     ["会館", "○○市", "35", "35", "139"])
    assert (row["緯度"], row["経度"]) == ("35", "139")


def test_earlier_coordinates_from_distinct_sources_are_not_a_pair(definitions):
    row, = read_rows(definitions, "public_facility", ["名称", "住所", "施設_緯度", "地物型_地理座標_経度"],
                     ["会館", "○○市", "35", "139"])
    assert not row["緯度"] and not row["経度"]


def test_legacy_coordinate_pair_can_fill_only_matching_blanks(definitions):
    rows = read_rows(definitions, "public_facility",
                     ["名称", "住所", "緯度", "経度", "施設_緯度", "施設_経度"],
                     ["会館", "○○市", "35", "", "35", "139"],
                     ["図書館", "○○市", "34", "", "35", "139"])
    assert [r["経度"] for r in rows] == ["139", ""]


def test_source_stage_does_not_depend_on_using_an_alternative(definitions):
    item = definitions["aed"]
    header = ["名称", "所在地_連結表記", "設置位置", *item["identifiers"], "設置場所_緯度", "設置場所_経度"]
    data = ["会館", "○○市", "玄関", "014346", "014346", "", ""]
    labels = build_city.load_labels()
    for alt in (["", ""], ["35", "139"]):
        result = judge.judge(item, item["columns"], {}, [header, data + alt], "014346", "", date.today())
        assert judge.stage(True, result.issues, labels) == 2
        assert {i.column for i in result.issues if i.label == "empty_code"} == {"緯度", "経度"}


def test_supplement_cannot_hide_a_source_duplicate(definitions):
    item = definitions["public_facility"]
    result = judge.judge(item, item["columns"], {},
                         [["名称", "所在地_連結表記", "ID", "施設番号"],
                          ["会館", "○○市", "", "A"], ["会館", "○○市", "", "B"]],
                         "014346", "", date.today())
    assert len(result.rows) == 2
    assert any(i.label == "duplicate_row" and i.count == 1 for i in result.issues)


@pytest.mark.parametrize(("headings", "aliases"), [
    (["⑧緯度", "⑨経度"], {"⑧緯度": "緯度", "⑨経度": "経度"}),
    (["35.123", "経度"], {"35.123": "緯度"}),
])
def test_explicit_source_coordinate_layouts_remain_intact(definitions, headings, aliases):
    item = definitions["aed"]
    rows = [["名称", "所在地_連結表記", "設置位置", *headings], ["会館", "○○市", "入口", "35", "139"]]
    row, = judge.judge(item, item["columns"], aliases, rows, "014346", "", date.today()).rows
    assert (row["緯度"], row["経度"]) == ("35", "139")


def test_variant_license_is_paired_with_its_image(definitions):
    row, = read_rows(definitions, "public_facility", ["名称", "住所", "画像", "画像ライセンス"],
                     ["会館", "○○市", "https://example.org/image", "CC0"])
    assert row["画像_ライセンス"] == "CC0"


def test_repeated_end_time_has_no_matching_start(definitions):
    row, = read_rows(definitions, "public_facility",
                     ["名称", "住所", "開始時間", "終了時間", "終了時間"],
                     ["会館", "○○市", "08:00", "", "17:00"])
    assert row["終了時間"] == ""


def test_lone_legacy_coordinate_is_not_a_pair(definitions):
    row, = read_rows(definitions, "public_facility", ["名称", "住所", "施設_緯度"], ["会館", "○○市", "35"])
    assert not row["緯度"] and not row["経度"]


@pytest.mark.parametrize("headings,values", [
    (["緯度（必須）", "経度"], ["35", "139"]),
    (["緯度（必須）", "経度", "緯度", "経度"], ["35", "139", "36", "140"]),
])
def test_standard_pair_occurrence_precedes_spelling_preference(definitions, headings, values):
    row, = read_rows(definitions, "public_facility", ["名称", "住所", *headings], ["会館", "○○市", *values])
    assert (row["緯度"], row["経度"]) == ("35", "139")


@pytest.mark.parametrize("extra", [[], ["名称"]])
def test_capacity_is_checked_on_source_regardless_of_other_columns(definitions, extra):
    item = definitions["evacuation_space"]
    rows = [["名称", "所在地_連結表記", "想定収容人数", "収容人数", *extra],
            ["会館", "○○市", "-", "350"]]
    result = judge.judge(item, item["columns"], item["aliases"], rows, "014346", "", date.today())
    assert result.rows[0]["想定収容人数"] == "350"
    assert "supplemented_column" in result.rows[0]["_fixes"]
    assert any(i.label == "capacity_unknown" for i in result.issues)
    assert not any(i.label in ("renamed_column", "number_format") for i in result.issues)


def test_earlier_start_time_beside_a_standard_end_time_is_kept(definitions):
    row = read_rows(definitions, "event",
                    ["イベント名", "開始日", "終了日", "開始時刻", "終了時間", "場所名称", "住所"],
                    ["祭り", "2026-12-28", "2026-12-28", "10:00", "12:00", "公園", "○○市"])[0]
    assert (row["開始時間"], row["終了時間"]) == ("10:00", "12:00")


def test_misspelled_longitude_beside_latitude(definitions):
    row = read_rows(definitions, "public_facility", ["名称", "住所", "緯度", "軽度"],
                    ["会館", "○○市", "35", "139"])[0]
    assert (row["緯度"], row["経度"]) == ("35", "139")


def test_building_numbers_are_compared_regardless_of_notes(definitions):
    rows = read_rows(definitions, "public_facility",
                     ["名称", "住所", "棟名称", "施設番号", "備考"],
                     ["会館", "○○市", "東", "1", "旧館"], ["会館", "○○市", "西", "2", "新館"])
    assert [r["ID"] for r in rows] == ["", ""]


def test_misspelled_longitude_is_not_guessed_among_repeated_coordinates(definitions):
    row = read_rows(definitions, "public_facility", ["名称", "住所", "緯度（必須）", "軽度", "緯度", "軽度"],
                    ["会館", "○○市", "35", "139", "36", "140"])[0]
    assert (row["緯度"], row["経度"]) != ("36", "139")


def test_building_numbers_stay_with_facilities_of_other_municipalities(definitions):
    rows = read_rows(definitions, "public_facility",
                     ["名称", "所在地_連結表記", "所在地_市区町村", "所在地_町字", "棟名称", "施設番号"],
                     ["会館", "", "甲市", "中央", "東", "1"], ["会館", "", "乙市", "中央", "西", "2"])
    assert [r["ID"] for r in rows] == ["1", "2"]
