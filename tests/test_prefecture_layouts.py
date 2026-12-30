import io

import openpyxl
import pytest

from municipalities.prefecture_layouts import arrange


def test_ehime_joins_only_shop_address_and_rejects_changed_columns():
    header = [""] * 8 + ["営業所所在地"] + ["営業所所在地（続き）"] * 3 + ["営業所電話番号"]
    row = [""] * 8 + ["○○市", "中央", "1", "番地", "000"]
    rows = [[], header, row]
    fixed = arrange("380008", "food_business", b"", rows)
    assert fixed[1][8:] == ["○○市中央1番地", "000"]
    assert row[8] == "○○市"
    header[9] = "申請者住所"
    with pytest.raises(ValueError):
        arrange("380008", "food_business", b"", rows)


def test_yamagata_duplicate_heading_is_specific_to_the_reviewed_layout():
    row = ["№", "住所", "名称_カナ", "公私", "郵便番号", "住所"]
    fixed = arrange("060003", "preschool", b"", [row, ["住所", "住所"]])
    assert fixed[0][1:6:4] == ["名称", "住所"]
    assert fixed[1] == ["住所", "住所"]
    assert row[1] == "住所"


def test_ibaraki_keeps_only_marked_services():
    header = ["番号", "法人", "事業所-名称", "事業所-電話番号", "事業所-郵便番号",
              "事業所-所在地", "訪問看護", "予防訪問看護", "所在地コード"]
    rows = [[], [], header, ["1", "", "○○", "", "", "○○市", "○", "×", ""]]
    assert arrange("080004", "care_service", b"", rows)[1][-1] == "訪問看護"
    rows[-1][7] = "?"
    with pytest.raises(ValueError):
        arrange("080004", "care_service", b"", rows)


def test_hyogo_ignores_cover_and_counts_each_district_once():
    book = openpyxl.Workbook()
    for name in ("甲", "乙"):
        sheet = book.create_sheet(name)
        sheet.append(["病院名", "郵便番号", "所在地"])
        sheet.append([name, "000-0000", "○○市"])
        sheet.append(["合計"])
    data = io.BytesIO()
    book.save(data)
    assert [r[0] for r in arrange("280003", "hospital", data.getvalue(), [])] == ["名称", "甲", "乙"]


def test_niigata_joins_clinic_address_and_skips_totals():
    rows = [[], [], ["No", "施設名", "〒", "所在地１\n（市町村名）", "所在地2", "℡"],
            ["1", "○○", "", "○○市", "中央", ""], ["計"]]
    assert arrange("150002", "hospital", b"", rows)[1:] == [["○○", "", "○○市中央", ""]]


def test_kumamoto_excludes_operator_table():
    rows = [["", "", "", "番号", "医療機関名", "所在地"], ["", "", "", "1", "医院", "○○市"],
            ["", "", "", "番号", "運営団体", "医療機関名・所在地"], ["", "", "", "1", "団体", ""]]
    assert arrange("430005", "hospital", b"", rows)[1:] == [["医院", "○○市"]]


def test_akita_flattens_hazards_without_counting_subheaders():
    rows = [[], [], ["NO", "施設・場所名", "住所", "連絡先", "災害種別"],
            ["", "", "", "", "洪水", "高潮"], ["1", "駅", "○○市", "", "○", ""]]
    actual = arrange("050008", "evacuation_space", b"", rows)
    assert actual[0][4:] == ["災害種別_洪水", "災害種別_高潮"]
    assert actual[1:] == rows[4:]


def test_hokkaido_requires_all_subprefectures_and_keeps_installation():
    book = openpyxl.Workbook()
    for i in range(14):
        sheet = book.create_sheet() if i else book.active
        sheet.append([""] * 8)
        sheet.append([""] * 8)
        sheet.append([""] * 8)
        sheet.append(["振興局", "保健所", "市町村名", "設置者区分", "施設名", "設置台数", "設置場所", "住所"])
        sheet.append(["", "", "○○市", "", "駅", 1, "改札", "○○市中央"])
    data = io.BytesIO()
    book.save(data)
    assert arrange("010006", "aed", data.getvalue(), [])[1:] == [["○○市", "駅", "改札", "○○市中央"]] * 14
    book.remove(book.active)
    data = io.BytesIO()
    book.save(data)
    with pytest.raises(ValueError):
        arrange("010006", "aed", data.getvalue(), [])


def test_aichi_reads_longitude_first_and_preserves_overview():
    rows = [["位置情報", "設置場所の住所", "設置場所概要", "利用可能時間帯", "備考"],
            ["POINT(136.9 35.1)", "○○市中央", "駅 1階 改札", "", ""]]
    assert arrange("230006", "aed", b"", rows)[1][:5] == ["駅 1階 改札", "駅 1階 改札", "○○市中央", "136.9", "35.1"]


def test_kanagawa_care_service_sheets_ignore_trailing_spaces_and_blank_rows():
    book = openpyxl.Workbook()
    sheet = book.active
    sheet.append(["一覧"])
    sheet.append([""])
    sheet.append(["項番", "ｻｰﾋﾞｽ種類", "介護保険\n事業所番号", "事業所名", "郵便番号",
                  "所在地", "開設者", "指定年月日", "電話番号　"])
    sheet.append([1, "訪問介護", "123", "○○", "", "○○市", "", "", "045"])
    sheet.append([2])
    data = io.BytesIO()
    book.save(data)
    assert arrange("140007", "care_service", data.getvalue(), [])[1:] == [
        ["訪問介護", "123", "○○", "", "○○市", "045"]
    ]


def test_ehime_hazards_start_after_three_address_cells():
    hazards = ["洪水", "崖崩れ、土石流及び地滑り", "高潮", "地震", "津波", "大規模な火事", "内水氾濫", "火山現象"]
    header = ["共通ID", "施設・場所名", "住所"] + [""] * 12 + ["想定収容人数"]
    row = ["E1", "広場", "愛媛県", "松山市", "1", ""] + ["1"] + [""] * 8 + ["25"]
    data = [[], [], header, [""] * 6 + hazards, row]
    names, result = arrange("380008", "evacuation_space", b"", data)
    assert result[:4] == ["E1", "広場", "愛媛県松山市1", "1"]
    assert result[names.index("想定収容人数")] == "25"
    header[15] = "算定基準"
    with pytest.raises(ValueError):
        arrange("380008", "evacuation_space", b"", data)
