"""広島市「人口・世帯数（町丁目別）」「年齢別人口（町丁目別）」の取得処理のテスト。"""

import json
from datetime import date
from pathlib import Path

import openpyxl
import pytest

from pipelines import town_population as tp
from pipelines.town_population import (
    WARD_CODES,
    _age_group,
    _as_of,
    _blank_row,
    _check_license,
    _files,
    _number,
    _parse_age_csv,
    _parse_age_excel,
    _parse_population_csv,
    _parse_population_excel,
    _parse_ward_csv,
    _pick,
    _select_points,
    _sex,
    _sheet_ward,
    _town_name,
    parse_age,
    parse_population,
)

WARDS = list(WARD_CODES)


def test_as_of_is_the_month_end_in_the_label():
    assert _as_of("令和7年12月末現在 （CSV 845.7KB）") == date(2025, 12, 31)
    assert _as_of("平成17年2月末現在 （Excel 102.1KB）") == date(2005, 2, 28)
    assert _as_of("令和元年9月末現在 （Excel 1.5MB）") == date(2019, 9, 30)
    assert _as_of("令和2年2月末現在") == date(2020, 2, 29)
    assert _as_of("広島市オープンデータ利用規約") is None


def test_number_accepts_floats_text_and_the_source_marks():
    assert _number(86805.0) == "86805"
    assert _number("1,866") == "1866"
    assert _number("１，２３４") == "1234"
    assert _number("136,992 ") == "136992"
    assert _number("x") == ""
    assert _number("") == ""
    assert _number(None) == ""
    with pytest.raises(ValueError):
        _number("あ")
    with pytest.raises(ValueError):
        _number(1.5)
    with pytest.raises(TypeError):
        _number(True)


def test_town_name_removes_spaces_and_makes_digits_half_width_but_keeps_other_spellings():
    assert _town_name("白島北町\u3000\u3000\u3000") == "白島北町"
    assert _town_name("江波二本松１丁目") == "江波二本松1丁目"
    assert _town_name("中島町 ") == "中島町"
    assert _town_name("綾ケ谷") == "綾ケ谷"  # 「ヶ」「ケ」は原典のまま
    assert _town_name("可部町大字綾ヶ谷") == "可部町大字綾ヶ谷"


def test_town_name_maps_the_gaiji_of_akebono_and_stops_at_other_private_use_characters():
    assert _town_name("\ue02b一丁目") == "曙一丁目"
    with pytest.raises(ValueError):
        _town_name("\ue001町")


def test_age_group_labels():
    assert _age_group("0歳:人") == ("0歳", 0, 0)
    assert _age_group("０歳") == ("0歳", 0, 0)
    assert _age_group("99歳") == ("99歳", 99, 99)
    assert _age_group("100歳以上:人") == ("100歳以上", 100, None)
    assert _age_group("105歳以上:人") == ("105歳以上", 105, None)
    assert _age_group("１００歳以上") == ("100歳以上", 100, None)
    assert _age_group("性別") is None
    assert _age_group("年") is None


def test_sex_labels_in_every_spelling():
    assert _sex("総数（男女計）") == "total"
    assert _sex("総数(男女計)") == "total"
    assert _sex("男") == "male"
    assert _sex("・男") == "male"
    assert _sex("・女") == "female"
    with pytest.raises(ValueError):
        _sex("0")


def test_sheet_ward_reads_the_sheet_names_of_every_year():
    assert _sheet_ward("中") == "中区"
    assert _sheet_ward("安佐南") == "安佐南区"
    assert _sheet_ward("西 (総数)") == "西区"
    assert _sheet_ward("安芸（総数）") == "安芸区"
    assert _sheet_ward("広島市") is None
    assert _sheet_ward("目次") is None


def test_blank_row_treats_empty_and_zero_cells_as_blank():
    assert _blank_row([None, "", None])
    assert _blank_row([0, None, 0, 0.0])
    assert not _blank_row(["中区", None])
    assert not _blank_row([None, 1])


def test_select_points_keeps_the_point_nearest_to_each_january_first_and_the_latest():
    points = [date(2005, m, 28 if m == 2 else 30 if m in (4, 6, 9, 11) else 31) for m in range(1, 13)]
    points += [date(2006, 1, 31), date(2006, 12, 31), date(2007, 11, 30), date(2007, 12, 31)]
    # 2005-01-01 の最寄りは 1 月末（30 日）、2006 年は前年 12 月末（1 日）、2007 年は 2006-12-31、2008 年は 2007-12-31
    assert _select_points(points + [date(2008, 1, 31)]) == [
        date(2005, 1, 31),
        date(2005, 12, 31),
        date(2006, 12, 31),
        date(2007, 12, 31),
        date(2008, 1, 31),
    ]


def test_select_points_prefers_the_earlier_point_when_two_are_equally_near():
    # 2005-01-01 から 183 日: 2004-07-02 と 2005-07-03 は同じ近さ
    assert _select_points([date(2004, 7, 2), date(2005, 7, 3)])[0] == date(2004, 7, 2)
    # 183 日より遠い時点は選ばない（最新の時点だけ残る）
    assert _select_points([date(2003, 6, 30), date(2004, 12, 31), date(2005, 1, 31)]) == [
        date(2003, 6, 30),
        date(2004, 12, 31),
        date(2005, 1, 31),
    ]


# ---- CSV ----

POP_HEADER_OLD = "年,月,区名,住所名,人口:人,男:人,女:人,世帯数:世帯"
POP_HEADER_MID = "年,月,区名,住所名,人口（総数計）:人,人口（総数男）:人,人口（総数女）:人,人口（日本人計）:人,人口（日本人男）:人,人口（日本人女）:人,人口（外国人）:人,世帯（総数）:世帯,世帯（日本人世帯）:世帯"
POP_HEADER_NEW = "年,月,区名,住所名,秘匿区分,人口（総数計）:人,人口（総数男）:人,人口（総数女）:人,人口（日本人計）:人,人口（日本人男）:人,人口（日本人女）:人,人口（外国人）:人,世帯（総数）:世帯,世帯（日本人世帯）:世帯"


def _csv(title: str, header: str, rows: list[str], encoding="utf-8-sig") -> bytes:
    return "\n".join([title, "令和7年12月末現在", ",,,,,", header, *rows, ""]).encode(encoding)


def test_parse_population_csv_reads_the_oldest_layout_in_cp932():
    data = _csv(
        "町丁目・大字別人口及び世帯",
        POP_HEADER_OLD,
        ["2010,12,中区,白島北町,2028,877,1151,1091", "2010,12,東区,二葉の里一丁目,\"1,197\",559,638,591"],
        encoding="cp932",
    )
    result = _parse_population_csv(data, date(2010, 12, 31), "x")
    assert result["中区"] == [{"name": "白島北町", "household_total": "1091", "population_total": "2028", "population_male": "877", "population_female": "1151"}]
    assert result["東区"][0]["population_total"] == "1197"
    assert result["南区"] == []


def test_parse_population_csv_reads_the_layout_with_the_secret_mark():
    data = _csv(
        "町丁目・大字別人口及び世帯",
        POP_HEADER_NEW,
        [
            '2025,12,中区,江波南三丁目,@1-1,767,367,400,741,354,387,26,408,393',
            "2025,12,中区,江波沖町,*1-1,x,x,x,x,x,x,x,x,x",
            '2025,12,中区,白島北町,,"1,866",798,"1,068","1,775",748,"1,027",91,"1,185","1,136"',
        ],
    )
    towns = _parse_population_csv(data, date(2025, 12, 31), "x")["中区"]
    assert [t["name"] for t in towns] == ["江波南三丁目", "江波沖町", "白島北町"]
    assert towns[1] == {"name": "江波沖町", "household_total": "", "population_total": "", "population_male": "", "population_female": ""}
    assert towns[2]["population_total"] == "1866" and towns[2]["household_total"] == "1185"


def test_parse_population_csv_reads_the_middle_layout():
    data = _csv("x", POP_HEADER_MID, ["2013,12,佐伯区,石内東一丁目,492,259,233,485,253,232,7,191,187"], encoding="cp932")
    assert _parse_population_csv(data, date(2013, 12, 31), "x")["佐伯区"][0]["household_total"] == "191"


def test_parse_population_csv_stops_on_a_wrong_month_an_unknown_ward_or_a_missing_column():
    row = "2025,12,中区,白島北町,,1,1,0,1,1,0,0,1,1"
    with pytest.raises(ValueError, match="時点が違う"):
        _parse_population_csv(_csv("x", POP_HEADER_NEW, [row]), date(2025, 11, 30), "x")
    with pytest.raises(ValueError, match="区として読めません"):
        _parse_population_csv(_csv("x", POP_HEADER_NEW, [row.replace("中区", "湯来区")]), date(2025, 12, 31), "x")
    with pytest.raises(ValueError, match="列が見つかりません"):
        _parse_population_csv(_csv("x", POP_HEADER_NEW.replace("住所名", "町名"), [row]), date(2025, 12, 31), "x")
    with pytest.raises(ValueError, match="見出しの行"):
        _parse_population_csv(b"a,b\n1,2\n", date(2025, 12, 31), "x")
    with pytest.raises(ValueError, match="数値として読めない"):
        _parse_population_csv(_csv("x", POP_HEADER_NEW, [row.replace(",1,1,0,", ",あ,1,0,", 1)]), date(2025, 12, 31), "x")


WARD_HEADER = "年,月,区分,所管,男（計）,男（日本人）,男（外国人）,女（計）,女（日本人）,女（外国人）,総数（計）,総数（日本人）,総数（外国人）,世帯（計）,世帯（日本人）,世帯（外国人）,世帯（複数国籍）"
WARD_HEADER_OLD = "年,月,区分,所管,総数（世帯数）,総数（人口）,住民基本台帳人口（世帯数）,住民基本台帳人口（人口）,住民基本台帳人口（男）,住民基本台帳人口（女）,外国人登録人口（世帯数）,外国人登録人口（人口）,外国人登録人口（男）,外国人登録人口（女）"


def _ward_rows() -> list[str]:
    rows = []
    for index, ward in enumerate(WARDS, 1):
        rows.append(f'2025,12,{ward},市民課,1 ,1 ,0 ,1 ,1 ,0 ,2 ,2 ,0 ,1 ,1 ,0 ,0 ')
        rows.append(f'2025,12,{ward},計,"{index},000 ","{index},000 ",0 ,"{index},001 ","{index},001 ",0 ,"{index},00{index} ",0 ,0 ,"{index}00 ",0 ,0 ,0 ')
    rows.append("2025,12,広島市,合計,1,1,0,1,1,0,2,2,0,1,1,0,0")
    return rows


def test_parse_ward_csv_takes_only_the_total_row_of_each_ward():
    result = _parse_ward_csv(_csv("x", WARD_HEADER, _ward_rows()), date(2025, 12, 31), "x")
    assert list(result) == WARDS
    assert result["東区"] == {"household_total": "200", "population_total": "2002", "population_male": "2000", "population_female": "2001"}


def test_parse_ward_csv_reads_the_layout_of_2010_and_2011():
    rows = [f"2010,12,{ward},計,100 ,2000 ,100 ,1900 ,900 ,1000 ,0 ,100 ,50 ,50 " for ward in WARDS]
    result = _parse_ward_csv(_csv("x", WARD_HEADER_OLD, rows), date(2010, 12, 31), "x")
    assert result["中区"] == {"household_total": "100", "population_total": "1900", "population_male": "900", "population_female": "1000"}


def test_parse_ward_csv_stops_when_a_ward_total_is_missing_or_repeated():
    rows = _ward_rows()
    without = [r for r in rows if not r.startswith("2025,12,佐伯区,計")]
    with pytest.raises(ValueError, match="区の合計の行がありません"):
        _parse_ward_csv(_csv("x", WARD_HEADER, without), date(2025, 12, 31), "x")
    with pytest.raises(ValueError, match="重複"):
        _parse_ward_csv(_csv("x", WARD_HEADER, rows + [r for r in rows if r.startswith("2025,12,中区,計")]), date(2025, 12, 31), "x")


AGE_HEADER = "年,月,区名,住所名,秘匿区分,性別," + ",".join(f"{i}歳:人" for i in range(3)) + ",3歳以上:人"


def _age_rows(ward="中区", town="白島北町", mark="", values=((4, 9, 6, 12), (2, 5, 3, 6), (2, 4, 3, 6)), labels=("総数（男女計）", "・男", "・女")):
    return [f"2025,12,{ward},{town},{mark},{label}," + ",".join(str(v) for v in vs) for label, vs in zip(labels, values)]


def test_parse_age_csv_groups_the_three_rows_of_a_town():
    blocks = _parse_age_csv(_csv("x", AGE_HEADER, _age_rows()), date(2025, 12, 31), "x")
    assert list(blocks) == [("中区", "白島北町")]
    total = blocks[("中区", "白島北町")]["total"]
    assert total == [(("0歳", 0, 0), "4"), (("1歳", 1, 1), "9"), (("2歳", 2, 2), "6"), (("3歳以上", 3, None), "12")]


def test_parse_age_csv_accepts_every_spelling_of_the_sex_label():
    rows = _age_rows(labels=("総数（男女計）", "男", "女"))
    assert set(_parse_age_csv(_csv("x", AGE_HEADER, rows), date(2025, 12, 31), "x")[("中区", "白島北町")]) == {"total", "male", "female"}


def test_parse_age_csv_stops_on_a_repeated_sex_row_and_reads_secret_values_as_blank():
    rows = _age_rows()
    with pytest.raises(ValueError, match="重複"):
        _parse_age_csv(_csv("x", AGE_HEADER, rows + rows[:1]), date(2025, 12, 31), "x")
    secret = _age_rows(town="江波沖町", mark="*1-1", values=(("x",) * 4,) * 3)
    blocks = _parse_age_csv(_csv("x", AGE_HEADER, secret), date(2025, 12, 31), "x")
    assert {value for _, value in blocks[("中区", "江波沖町")]["male"]} == {""}


def _age_files(tmp_path: Path, rows_by_ward: dict[str, list[str]]) -> tuple[date, dict]:
    """全区の町丁目の行がそろった年齢別人口の CSV。"""
    rows = []
    for ward in WARDS:
        rows += rows_by_ward.get(ward) or _age_rows(ward=ward, town=f"{ward}の町")
    path = tmp_path / "age.csv"
    path.write_bytes(_csv("x", AGE_HEADER, rows))
    return date(2025, 12, 31), {"town": ("https://example.test/age.csv", path)}


def test_parse_age_makes_one_row_per_town_and_age_with_the_source_url(tmp_path):
    as_of, files = _age_files(tmp_path, {})
    rows = parse_age(as_of, files)
    assert len(rows) == 8 * 4
    first = rows[0]
    assert first | {"row_order": 1} == {
        "year": "2025",
        "as_of_date": "2025-12-31",
        "row_order": 1,
        "city_code": "34101",
        "city_and_county": "中区",
        "row_type": "町丁目",
        "street_address": "中区の町",
        "age_group": "0歳",
        "age_from": "0",
        "age_to": "0",
        "population_total": "4",
        "population_male": "2",
        "population_female": "2",
        "source_url": "https://example.test/age.csv",
    }
    over = [r for r in rows if r["age_group"] == "3歳以上"][0]
    assert over["age_from"] == "3" and over["age_to"] == ""
    assert [r["row_order"] for r in rows if r["age_group"] == "0歳"] == list(range(1, 9))


def test_parse_age_stops_when_a_ward_is_missing_or_a_town_lacks_a_sex_row(tmp_path):
    path = tmp_path / "age.csv"
    path.write_bytes(_csv("x", AGE_HEADER, _age_rows()))
    with pytest.raises(ValueError, match="区がそろいません"):
        parse_age(date(2025, 12, 31), {"town": ("u", path)})
    as_of, files = _age_files(tmp_path, {"南区": _age_rows(ward="南区")[:2]})
    with pytest.raises(ValueError, match="そろいません"):
        parse_age(as_of, files)


# ---- Excel（openpyxl で作る .xlsx。xlrd で読む .xls と同じ見出しの読み方） ----


def _book(path: Path, sheets: dict[str, list[list]]) -> Path:
    book = openpyxl.Workbook()
    book.remove(book.active)
    for name, rows in sheets.items():
        sheet = book.create_sheet(name)
        for row in rows:
            sheet.append(row)
    book.save(path)
    return path


def _population_sheets(towns=None, date_text="平成２１年１２月末現在") -> dict[str, list[list]]:
    sheets = {"広島市": [["住民基本台帳による町丁目・大字別人口及び世帯数\u3000《広島市／TAVAA》"], [date_text], ["住所名", "人口：人", "男：人", "女：人", "世帯数：世帯"]]}
    for index, ward in enumerate(WARDS, 1):
        name = ward.removesuffix("区")
        rows = [
            [f"住民基本台帳による町丁目・大字別人口及び世帯数\u3000《{ward}／TAVAB》", "", "", "", "", "目次へ戻る"],
            [date_text, "", "", "", "", ""],
            ["住所名", "人口：人", "男：人", "女：人", "世帯数：世帯", ""],
            [f"{name}\u3000区\u3000\u3000計", 30.0 * index, 14.0 * index, 16.0 * index, 10.0 * index, ""],
            ["", "", "", "", "", ""],
            [f"{ward}の町\u3000\u3000\u3000", 10.0 * index, 4.0 * index, 6.0 * index, 3.0 * index, ""],
            [f"{ward}の町１丁目\u3000\u3000", 20.0 * index, 10.0 * index, 10.0 * index, 7.0 * index, ""],
        ]
        sheets[name] = (towns or {}).get(ward, rows)
    return sheets


def test_parse_population_excel_reads_the_ward_total_row_and_the_town_rows(tmp_path):
    path = _book(tmp_path / "pop.xlsx", _population_sheets())
    towns, wards = _parse_population_excel(path, date(2009, 12, 31), "x")
    assert list(towns) == WARDS
    assert wards["中区"] == {"household_total": "10", "population_total": "30", "population_male": "14", "population_female": "16"}
    assert [t["name"] for t in towns["東区"]] == ["東区の町", "東区の町1丁目"]


def test_parse_population_excel_stops_on_a_wrong_month_a_repeated_total_or_a_missing_ward(tmp_path):
    path = _book(tmp_path / "pop.xlsx", _population_sheets())
    with pytest.raises(ValueError, match="時点が違う"):
        _parse_population_excel(path, date(2009, 11, 30), "x")
    sheets = _population_sheets()
    sheets["中"].append(["中\u3000区\u3000\u3000計", 1, 1, 1, 1, ""])
    with pytest.raises(ValueError, match="重複"):
        _parse_population_excel(_book(tmp_path / "dup.xlsx", sheets), date(2009, 12, 31), "x")
    sheets = _population_sheets()
    del sheets["佐伯"]
    with pytest.raises(ValueError, match="区がそろいません"):
        _parse_population_excel(_book(tmp_path / "missing.xlsx", sheets), date(2009, 12, 31), "x")
    sheets = _population_sheets()
    sheets["中"].append(["", "", 5, "", "", ""])
    with pytest.raises(ValueError, match="名前が空"):
        _parse_population_excel(_book(tmp_path / "blank.xlsx", sheets), date(2009, 12, 31), "x")


def test_parse_population_excel_accepts_the_date_written_with_the_day(tmp_path):
    path = _book(tmp_path / "pop.xlsx", _population_sheets(date_text="平成１７年１月３１日現在"))
    assert _parse_population_excel(path, date(2005, 1, 31), "x")[1]["中区"]["population_total"] == "30"


def test_parse_population_gives_the_ward_row_first_and_uses_the_excel_url_for_both(tmp_path):
    path = _book(tmp_path / "pop.xlsx", _population_sheets())
    rows = parse_population(date(2009, 12, 31), {"town": ("https://example.test/pop.xls", path)})
    assert [r["row_type"] for r in rows[:3]] == ["区", "町丁目", "町丁目"]
    assert rows[0]["street_address"] == "" and rows[0]["city_code"] == "34101"
    assert rows[1]["street_address"] == "中区の町" and rows[2]["street_address"] == "中区の町1丁目"
    assert {r["source_url"] for r in rows} == {"https://example.test/pop.xls"}
    assert [r["row_order"] for r in rows] == list(range(1, len(rows) + 1))


def test_parse_population_takes_the_ward_row_of_a_csv_year_from_the_ward_file(tmp_path):
    town = tmp_path / "pop.csv"
    town.write_bytes(_csv("x", POP_HEADER_NEW, [f"2025,12,{ward},{ward}の町,,1,1,0,1,1,0,0,1,1" for ward in WARDS]))
    ward = tmp_path / "ward.csv"
    ward.write_bytes(_csv("x", WARD_HEADER, _ward_rows()))
    rows = parse_population(date(2025, 12, 31), {"town": ("https://example.test/pop.csv", town), "ward": ("https://example.test/ward.csv", ward)})
    assert len(rows) == 16
    assert rows[0]["row_type"] == "区" and rows[0]["source_url"] == "https://example.test/ward.csv"
    assert rows[1]["row_type"] == "町丁目" and rows[1]["source_url"] == "https://example.test/pop.csv"


def test_parse_age_excel_reads_the_sheets_with_the_ward_in_the_name(tmp_path):
    header = ["住所名", "項目名", "０歳", "１歳", "１００歳以上"]
    sheets = {"目次": [["目次"]]}
    for ward in WARDS:
        name = ward.removesuffix("区")
        rows = [[f"町丁目別年齢別人口（{ward}）", "", "平成２１年１２月末現在"], header]
        for sex, values in (("総数（男女計）\u3000", (3, 4, 1)), ("・男\u3000\u3000", (1, 2, 0)), ("・女\u3000\u3000", (2, 2, 1))):
            rows.append([f"{ward}の町１丁目\u3000", sex, *values])
        rows.append([0, None, 0, 0, 0])  # 2020 年 12 月末の Excel にある 0 だけの行
        rows.append([None, None, None, None, None])
        sheets[f"{name} (総数)" if name == "西" else name] = rows
    path = _book(tmp_path / "age.xlsx", sheets)
    blocks = _parse_age_excel(path, date(2009, 12, 31), "x")
    assert len(blocks) == 8
    assert blocks[("西区", "西区の町1丁目")]["total"] == [(("0歳", 0, 0), "3"), (("1歳", 1, 1), "4"), (("100歳以上", 100, None), "1")]
    with pytest.raises(ValueError, match="時点が違う"):
        _parse_age_excel(path, date(2010, 12, 31), "x")


# ---- 取得 ----


def test_pick_prefers_csv_and_reads_excel_only_before_2010_or_where_the_csv_is_wrong():
    urls = {"csv": "a.csv", "excel": "a.xlsx"}
    assert _pick(urls, date(2025, 12, 31), "p", "age") == "a.csv"
    assert _pick({"excel": "b.xls"}, date(2009, 12, 31), "p", "age") == "b.xls"
    assert _pick(urls, date(2020, 12, 31), "p", "age") == "a.xlsx"  # 2020 年 12 月末の年齢別の CSV は西区の名前がずれている
    assert _pick(urls, date(2020, 12, 31), "p", "population") == "a.csv"
    with pytest.raises(RuntimeError, match="CSV がありません"):
        _pick({"excel": "b.xlsx"}, date(2012, 12, 31), "p", "age")


PAGE = """<html><body>本データライセンスは、「CC－BY（表示）」としています。<ul>
<li><a href="../_res/projects/x/p/a.csv" target="_blank">令和7年12月末現在 （CSV 78.3KB）<img src="i.png"></a></li>
<li><a href="../_res/projects/x/p/a.xlsx">令和7年12月末現在 （Excel 100KB）</a></li>
<li><a href="../_res/projects/x/p/b.xls">平成21年12月末現在 （Excel 100KB）</a></li>
<li><a href="../shisei/other.html">平成21年12月末現在 （解説）</a></li>
</ul></body></html>"""


def test_files_collects_the_urls_by_month_end_and_format(monkeypatch):
    monkeypatch.setattr(tp, "_text", lambda url: PAGE)
    found = _files("https://www.city.hiroshima.lg.jp/a/b/index.html")
    assert found == {
        date(2009, 12, 31): {"excel": "https://www.city.hiroshima.lg.jp/a/_res/projects/x/p/b.xls"},
        date(2025, 12, 31): {
            "csv": "https://www.city.hiroshima.lg.jp/a/_res/projects/x/p/a.csv",
            "excel": "https://www.city.hiroshima.lg.jp/a/_res/projects/x/p/a.xlsx",
        },
    }


def test_files_stops_without_the_license_mark_or_with_a_repeated_file(monkeypatch):
    monkeypatch.setattr(tp, "_text", lambda url: PAGE.replace("CC－BY", "著作権は市に帰属します"))
    with pytest.raises(RuntimeError, match="ライセンス"):
        _files("https://www.city.hiroshima.lg.jp/a/b/index.html")
    monkeypatch.setattr(tp, "_text", lambda url: PAGE.replace("b.xls", "a2.csv").replace("平成21年12月末現在 （Excel", "令和7年12月末現在 （CSV"))
    with pytest.raises(RuntimeError, match="重複"):
        _files("https://www.city.hiroshima.lg.jp/a/b/index.html")


def test_check_license_accepts_the_full_width_dash():
    _check_license("p", "CC－BY（表示）")
    _check_license("p", "CC-BY")
    with pytest.raises(RuntimeError):
        _check_license("p", "CC BY")


def test_download_writes_the_ndjson_and_the_source_list(monkeypatch, tmp_path):
    """3 つのページと、CSV の年のファイルを差し替えて、取得から出力までを通す。"""
    base = "https://www.city.hiroshima.lg.jp/"
    page = lambda label, name: f'<p>CC－BY</p><a href="{base}_res/projects/z/{name}">{label}</a>'
    pop_csv = _csv("x", POP_HEADER_NEW, [f"2025,12,{ward},{ward}の町,,10,4,6,10,4,6,0,5,5" for ward in WARDS])
    ward_csv = _csv("x", WARD_HEADER, _ward_rows())
    age_csv = _csv("x", AGE_HEADER, [row for ward in WARDS for row in _age_rows(ward=ward, town=f"{ward}の町")])
    pages = {
        tp.POPULATION_PAGE: page("令和7年12月末現在 （CSV 1KB）", "pop.csv"),
        tp.WARD_PAGE: page("令和7年12月末現在 （CSV 1KB）", "ward.csv"),
        tp.AGE_PAGE: page("令和7年12月末現在 （CSV 1KB）", "age.csv"),
    }
    files = {base + "_res/projects/z/pop.csv": pop_csv, base + "_res/projects/z/ward.csv": ward_csv, base + "_res/projects/z/age.csv": age_csv}
    monkeypatch.setattr(tp, "_text", lambda url: pages[url])
    monkeypatch.setattr(tp, "_get", lambda url: files[url])
    tp.download_town_population(str(tmp_path / "out"))
    out = tmp_path / "out"
    population = [json.loads(line) for line in (out / "town_population.ndjson").read_text().splitlines()]
    age = [json.loads(line) for line in (out / "town_population_by_age.ndjson").read_text().splitlines()]
    source = [json.loads(line) for line in (out / "source.ndjson").read_text().splitlines()]
    assert len(population) == 16 and len(age) == 32
    assert {s["kind"] for s in source} == {"population", "age"}
    assert sorted(s["url"].rsplit("/", 1)[1] for s in source) == ["age.csv", "pop.csv", "ward.csv"]
    assert {s["status"] for s in source} == {"downloaded"}
    # 2 度目は最新の年なので取得し直す。キャッシュに置いたファイルは files/ にある
    assert sorted(p.name for p in (out / "files").iterdir()) == ["z_age.csv", "z_pop.csv", "z_ward.csv"]


def _wrong_ward_rows(ward_of=lambda name: "安芸区") -> list[str]:
    rows = [f"2012,12,{ward},{ward}の町,,1,1,0,1,1,0,0,1,1" for ward in WARDS]
    rows += [f"2012,12,{ward_of(name)},{name},,1,1,0,1,1,0,0,1,1" for name in tp.WARD_CORRECTIONS[date(2012, 12, 31)]]
    return rows


def test_correct_wards_moves_the_listed_towns_of_2012_to_saeki_ku():
    data = _csv("x", POP_HEADER_NEW, _wrong_ward_rows())
    towns = _parse_population_csv(data, date(2012, 12, 31), "x")
    assert len(towns["安芸区"]) == 11 and len(towns["佐伯区"]) == 1
    tp._correct_wards(towns, date(2012, 12, 31), "x")
    assert [t["name"] for t in towns["安芸区"]] == ["安芸区の町"]
    assert len(towns["佐伯区"]) == 11 and towns["佐伯区"][1]["name"] == "五月が丘二丁目"


def test_correct_wards_does_not_touch_other_points():
    towns = {ward: [] for ward in WARD_CODES}
    tp._correct_wards(towns, date(2013, 12, 31), "x")
    assert all(not v for v in towns.values())


def test_correct_wards_stops_when_a_listed_town_is_not_in_the_source_ward():
    # すでに佐伯区になっている（原典が直った）
    data = _csv("x", POP_HEADER_NEW, _wrong_ward_rows(lambda name: "佐伯区"))
    towns = _parse_population_csv(data, date(2012, 12, 31), "x")
    with pytest.raises(ValueError, match="原典が直った"):
        tp._correct_wards(towns, date(2012, 12, 31), "x")
    # 原典に無い
    towns = _parse_population_csv(_csv("x", POP_HEADER_NEW, _wrong_ward_rows()[:-1]), date(2012, 12, 31), "x")
    with pytest.raises(ValueError, match="原典が直った"):
        tp._correct_wards(towns, date(2012, 12, 31), "x")
