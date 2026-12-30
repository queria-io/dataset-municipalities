"""Layouts used only by the specified prefectural source files."""

import io
import re
from itertools import islice

import openpyxl
import xlrd

from municipalities import judge


def hospital_sheets(data, code):
    """Skip covers, subtotals and separate breakdowns of the same hospitals."""
    result = [["名称", "所在地_連結表記", "医療機関の種類"]]
    if code == "080004":
        book = xlrd.open_workbook(file_contents=data)
        for name in "水戸市 中央 ひたちなか 日立 潮来 竜ケ崎 土浦 つくば 筑西 古河".split():
            sheet = book.sheet_by_name(name)
            headers = [judge.normalize(v) for v in sheet.row_values(1)[:5]]
            if headers[:2] != ["整理番号", "病院名"] or headers[4] != "所在地":
                raise ValueError(f"Check hospital columns: {name}")
            for i in range(2, sheet.nrows):
                number, hospital, _, _, address = sheet.row_values(i)[:5]
                if isinstance(number, float) or str(number).isdigit():
                    result.append([hospital, address, "病院"])
    elif code == "280003":
        book = openpyxl.load_workbook(io.BytesIO(data), read_only=True, data_only=True)
        try:
            for sheet in book.worksheets:
                rows = iter(sheet.values)
                if not any(row[:3] == ("病院名", "郵便番号", "所在地") for row in islice(rows, 6)):
                    continue
                for row in rows:
                    if all(row[:3]):
                        result.append([str(row[0]), str(row[2]), "病院"])
        finally:
            book.close()
    if len(result) == 1:
        raise ValueError("Missing hospital sheets")
    return result


def arrange(code, item, data, rows):
    if (code, item) == ("380008", "evacuation_space"):
        hazards = ["洪水", "崖崩れ、土石流及び地滑り", "高潮", "地震", "津波", "大規模な火事", "内水氾濫", "火山現象"]
        if rows[2][:5] != ["共通ID", "施設・場所名", "住所", "", ""] or rows[3][6:14] != hazards:
            raise ValueError("Check evacuation address and hazard columns")
        if not rows[2][15].startswith("想定収容人数"):
            raise ValueError("Check evacuation capacity")
        result = [["ID", "名称", "所在地_連結表記", *["災害種別_" + h for h in hazards], "想定収容人数"]]
        for row in rows[4:]:
            if any(row):
                result.append([row[0], row[1], "".join(row[2:5]), *row[6:14], row[15]])
        return result
    if (code, item) == ("140007", "care_service"):
        book = openpyxl.load_workbook(io.BytesIO(data), read_only=True, data_only=True)
        result = [["実施サービス", "事業所番号", "介護サービス事業所名称", "郵便番号", "所在地_連結表記", "電話番号"]]
        try:
            for sheet in book.worksheets:
                values = iter(sheet.values)
                header = next(islice(values, 2, 3))
                if [judge.normalize(v or "") for v in header[:6]] != [
                    "項番", "サービス種類", "介護保険事業所番号", "事業所名", "郵便番号", "所在地"
                ] or judge.normalize(header[8]) != "電話番号":
                    raise ValueError(f"Check care service directory: {sheet.title}")
                for row in values:
                    if row[2] or row[3]:
                        result.append([str(row[j] or "") for j in (1, 2, 3, 4, 5, 8)])
        finally:
            book.close()
        return result
    if (code, item) == ("010006", "aed"):
        book = openpyxl.load_workbook(io.BytesIO(data), read_only=True, data_only=True)
        result = [["所在地_市区町村", "名称", "設置位置", "所在地_連結表記"]]
        try:
            if len(book.worksheets) != 14:
                raise ValueError("Expected all fourteen subprefectures")
            for sheet in book.worksheets:
                values = iter(sheet.values)
                header = [judge.normalize(s) for s in next(islice(values, 3, 4))[:8]]
                if header[2:8] != ["市町村名", "設置者区分", "施設名", "設置台数", "設置場所", "住所"]:
                    raise ValueError(f"Check AED columns: {sheet.title}")
                for row in values:
                    if row[4] or row[7]:
                        result.append([str(row[j] or "") for j in (2, 4, 6, 7)])
        finally:
            book.close()
        return result
    if (code, item) == ("230006", "aed"):
        if rows[0] != ["位置情報", "設置場所の住所", "設置場所概要", "利用可能時間帯", "備考"]:
            raise ValueError("Check AED map columns")
        result = [["名称", "設置位置", "所在地_連結表記", "経度", "緯度", "利用可能日時特記事項", "備考"]]
        for point, address, label, hours, note in rows[1:]:
            xy = re.fullmatch(r"POINT\(([0-9.]+) ([0-9.]+)\)", point)
            # The overview combines facility, floor and location. Keep it intact.
            result.append([label, label, address, *(xy.groups() if xy else ("", "")), hours, note])
        return result
    if (code, item) == ("080004", "care_service"):
        header = rows[2]
        if header[2:6] != ["事業所-名称", "事業所-電話番号", "事業所-郵便番号", "事業所-所在地"] or header[-1] != "所在地コード":
            raise ValueError("Check care service columns")
        result = [["事業所番号", "介護サービス事業所名称", "電話番号", "郵便番号", "所在地_連結表記", "実施サービス"]]
        for row in rows[3:]:
            flags = row[6:-1]
            if not any(row):
                continue
            if "○" not in flags or set(flags) - {"○", "×", ""}:
                raise ValueError("Check care service flags")
            services = [name for name, flag in zip(header[6:-1], flags, strict=True) if flag == "○"]
            result.append([row[0], *row[2:6], "、".join(services)])
        return result
    if (code, item) == ("430005", "hospital"):
        # The same worksheet also lists operators of out-of-hours services.
        result = [["名称", "所在地_連結表記"]]
        in_directory = False
        for row in rows:
            if row[3] == "番号":
                in_directory = row[4:6] == ["医療機関名", "所在地"]
            elif in_directory and row[3].isdigit() and row[4]:
                result.append(row[4:6])
        return result
    if item == "hospital" and code in ("080004", "280003"):
        return hospital_sheets(data, code)
    if code == "150002" and item == "hospital":
        hospital = rows[2][1:4] == ["病院名", "郵便番号", "所在地"]
        if not hospital and [judge.normalize(c) for c in rows[2][1:5]] != [
            "施設名", "〒", "所在地1(市町村名)", "所在地2"
        ]:
            raise ValueError("Check medical directory header")
        return [["名称", "郵便番号", "所在地_連結表記", "電話番号"]] + [
            [r[1], r[2], r[3], r[4]] if hospital else [r[1], r[2], r[3] + r[4], r[5]]
            for r in rows[3:] if r[0].isdigit()
        ]
    if code == "380008" and item == "food_business":
        if rows[1][8:12] != ["営業所所在地"] + ["営業所所在地（続き）"] * 3:
            raise ValueError("Check split address columns")
        return [rows[1][:8] + ["所在地_連結表記"] + rows[1][12:]] + [
            r[:8] + ["".join(r[8:12])] + r[12:] for r in rows[2:] if any(r)
        ]
    if code == "060003" and item == "preschool":
        # In two regional lists the name and address both have the heading 住所.
        fixed = [row.copy() for row in rows]
        for row in fixed:
            if row[1:6] == ["住所", "名称_カナ", "公私", "郵便番号", "住所"]:
                row[1] = "名称"
        return fixed
    if (code, item) == ("050008", "evacuation_space") and rows[2][1:3] == ["施設・場所名", "住所"] and rows[3][4] == "洪水":
        return [rows[2][:4] + ["災害種別_" + s for s in rows[3][4:12]] + rows[2][12:]] + rows[4:]
    raise ValueError("Unknown prefecture layout")
