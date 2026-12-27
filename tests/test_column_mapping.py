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
        ("A", "カイカン", "36"), ("B", "カイカン", "36"), ("C", "カイカン", "35")]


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
