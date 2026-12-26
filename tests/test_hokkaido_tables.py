from datetime import date
from io import BytesIO

import openpyxl
import pytest

from municipalities import hokkaido_tables as tables, judge, read


def test_iwamizawa_csv_classic_mac_and_quoted_newlines():
    data = '地域名,総人口\r東条丁目,8435\r"複数\r行",4\r'.encode("cp932")
    assert read.read(data, "CSV").rows == [["地域名", "総人口"], ["東条丁目", "8435"], ["複数\r行", "4"]]


def test_filter_before_preview_or_national_keys():
    assert tables.select([["名　称"], ["駐車場"], ["自転車等駐車場"]], "eniwa_bicycles") == [
        ["名　称"], ["自転車等駐車場"]
    ]
    header = ["指定緊急避難場所フラグ", "公開可否"]
    assert tables.select([header, ["○", ""], ["", "○"], ["○", "○"]], "nemuro_evacuation") == [
        header, ["○", "○"]
    ]
    assert tables.select([["表題"], ["振興局", "市町村名"], ["空知", "滝川市"], ["空知", "砂川市"]],
                         "sorachi_aed") == [["振興局", "市町村名"], ["空知", "滝川市"]]
    with pytest.raises(ValueError):
        tables.select([["施設名"], ["避難所"]], "nemuro_evacuation")


def test_provider_location_across_sheets_not_service_area_or_operator():
    book = openpyxl.Workbook()
    for sheet in (book.active, book.create_sheet()):
        sheet.append(["サービス", "申請者名称", "事業所名称", "事業所番号", "事業所所在地",
                      "事業所電話番号", "事業所FAX番号", "通常の事業実施地域"])
        sheet.append([sheet.title, "西興部村", "他町", "01", "興部町", "", "", "西興部村"])
        sheet.append([sheet.title, "道", "村内", "02", "北海道紋別郡西興部村字西興部"])
    data = BytesIO()
    book.save(data)
    table = tables.care_table(data.getvalue(), ("西興部村", "紋別郡西興部村"))
    assert [r[2] for r in table.rows[1:]] == ["村内", "村内"]


def test_coordinate_only_polling_stations_must_be_opted_in_and_located():
    cols = [dict(name=c, requirement="必須" if i < 2 else "任意", format="文字列")
            for i, c in enumerate(["名称", "連結表記", "緯度", "経度"])]
    rows = [["名称", "緯度", "経度"], ["体育館", "44", "141"], ["不明", "", ""]]
    item = dict(id="polling_place", row_name="名称", identifiers=[])
    args = cols, {}, rows, "014851", "", date.today()
    assert not judge.judge(item, *args).rows
    result = judge.judge(item | {"polling_coordinates": True}, *args)
    assert [(r["名称"], r["連結表記"]) for r in result.rows] == [("体育館", "")]
    assert any(i.label == "missing_column" and not i.fixed for i in result.issues)
