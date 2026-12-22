"""北九州市「各月町・世帯・男女・年齢別」の取得処理のテスト。"""

from datetime import date
from pathlib import Path

import openpyxl
import pytest

from pipelines import town_population as tp
from pipelines.town_population import (
    STRAY_ROWS,
    WARD_CODES,
    WARDS,
    _age_cell,
    _as_of,
    _check_file_name,
    _count,
    _download,
    _resources,
    _select_points,
    _town_name,
    parse_age_ward,
    parse_point,
    parse_sheet,
)

HEADER3 = ["", "", "総  数", "男", "女", "5歳未満", "5～ 9歳", "10～14", "15～19", "20～24", "25～29", "30～34", "35～39", "40～44", "45～49", "50～54", "55～59", "60～64", "65～69", "70～74", "75～79", "80～84", "85歳以上", "年齢不詳", ""]


def _row(name, household, total, male, female, ages, unknown=0):
    return [name, household, total, male, female, *ages, unknown, name]


def _ages(first=0, *, total=None):
    """18 階級。first を最初の階級に置き、残りを 0 にして、総数が total になるように最後の階級で合わせる。"""
    ages = [first] + [0] * 16 + [0]
    if total is not None:
        ages[-1] = total - first
    return ages


def _sheet(path: Path, sheet_name: str, ward: str, rows: list[list], title: str | None = None, header=HEADER3) -> Path:
    book = openpyxl.Workbook()
    sheet = book.active
    sheet.title = sheet_name
    sheet.append([title if title is not None else f"＜＜　{ward}　＞＞"] + [""] * 24)
    sheet.append([""] * 25)
    sheet.append(["町 丁 字 名", "世帯数", "人　　　　口"] + [""] * 22)
    sheet.append(header)
    sheet.append([""] * 25)
    for row in rows:
        sheet.append(row)
    book.save(path)
    return path


def _ward_rows(towns: list[list], ward_name: str | None = "門司区") -> list[list]:
    """区の合計の行（町丁の和）と町丁の行。年齢の合計行は町丁の年齢の和（秘匿された町丁は総数を最後の階級に足す）。"""
    if ward_name is None:
        return towns
    sums = [sum(t[i] for t in towns) for i in range(1, 5)]
    ages = [0] * 18
    for t in towns:
        values = t[5:23]
        if isinstance(values[0], str):
            ages[-1] += t[2]
        else:
            ages = [a + v for a, v in zip(ages, values, strict=True)]
    return [_row(ward_name, *sums, ages, sum(t[23] for t in towns if not isinstance(t[23], str))), [""] * 25, *towns]


TOWNS = [
    _row("青葉台　　　", 134, 229, 102, 127, _ages(229)),
    _row("稲積一丁目　　", 385, 773, 360, 413, _ages(700, total=773)),
    _row("柳町１丁目", 4, 10, 5, 5, ["X"] * 18, 0),
    _row("大字今津", 2, 5, 3, 2, ["…"] * 18, "…"),
]
AS_OF = date(2026, 3, 31)


def _file(tmp_path, towns=TOWNS, ward_name="門司区", name="moji.xlsx", **kwargs):
    return _sheet(tmp_path / name, "門司", "門司区", _ward_rows(towns, ward_name), **kwargs)


def test_as_of_reads_the_resource_names_of_every_era():
    assert _as_of("2026(令和8)年9月30日現在町・世帯・男女・年齢別人口（門司区）") == date(2026, 9, 30)
    assert _as_of("2019(令和元)年9月30日現在町・世帯・男女・年齢別人口（門司区）") == date(2019, 9, 30)
    assert _as_of("平成31年3月31日現在町・世帯・男女・年齢別人口（門司区）") == date(2019, 3, 31)
    assert _as_of("平成1年9月30日現在年齢・区・男女別人口") == date(1989, 9, 30)
    assert _as_of("北九州市の人口") is None


def test_check_file_name_requires_the_month_in_the_file_name():
    _check_file_name("https://x/download/2026_09_machibetsujinkoumoji.xls", date(2026, 9, 30), "x")
    _check_file_name("https://x/download/201609machibetsujinkoumoji.xlsx", date(2016, 9, 30), "x")
    with pytest.raises(RuntimeError, match="ファイル名"):
        _check_file_name("https://x/download/2026_03_machibetsujinkoumoji.xls", date(2026, 9, 30), "x")


def test_select_points_keeps_the_point_nearest_to_each_january_first_and_the_latest():
    points = [date(1989, 9, 30), date(1990, 9, 30), date(1999, 9, 30), date(2000, 3, 31), date(2000, 9, 30), date(2001, 3, 31), date(2001, 9, 30)]
    # 1990: 1989-09-30（93 日前）。1991 年の 1 月 1 日は 1990-09-30。2000: 3 月末（90 日後）が前年 9 月末（93 日前）より近い。
    # 2001: 3 月末が近い。1999 の 1 月 1 日は 1998-09-30 が無く 1999-09-30 は 272 日先なので選ばない。最新の時点は必ず残る
    assert _select_points(points) == [date(1989, 9, 30), date(1990, 9, 30), date(2000, 3, 31), date(2001, 3, 31), date(2001, 9, 30)]


def test_select_points_prefers_the_earlier_point_when_two_are_equally_near():
    # 2005-01-01 から 183 日: 2004-07-02 と 2005-07-03 は同じ近さ
    assert _select_points([date(2004, 7, 2), date(2005, 7, 3)])[0] == date(2004, 7, 2)


def test_count_accepts_numbers_only():
    assert _count(229.0, "x") == "229"
    assert _count(0.0, "x") == "0"
    for bad in ("x", "", None, 1.5, -1.0, True):
        with pytest.raises(ValueError):
            _count(bad, "x")


def test_age_cell_reads_numbers_and_the_suppression_marks():
    assert _age_cell(7.0, "x") == "7"
    assert _age_cell("x", "x") is None
    assert _age_cell("X", "x") is None
    assert _age_cell("     …", "x") is None
    assert _age_cell("", "x") is None
    with pytest.raises(ValueError):
        _age_cell("あ", "x")
    with pytest.raises(ValueError):
        _age_cell(1.5, "x")
    with pytest.raises(TypeError):
        _age_cell(True, "x")


def test_town_name_removes_spaces_and_makes_digits_half_width_but_keeps_other_spellings():
    assert _town_name("青葉台\u3000\u3000\u3000") == "青葉台"
    assert _town_name("柳町１丁目") == "柳町1丁目"
    assert _town_name("三ケ森一丁目") == "三ケ森一丁目"
    with pytest.raises(ValueError):
        _town_name("\ue001町")


def test_parse_sheet_reads_the_ward_row_and_the_towns(tmp_path):
    block = parse_sheet(_file(tmp_path), "門司区", AS_OF, "x")
    assert block["ward"]["population_total"] == str(229 + 773 + 10 + 5)
    assert block["ward"]["household_total"] == str(134 + 385 + 4 + 2)
    assert [t["name"] for t in block["towns"]] == ["青葉台", "稲積一丁目", "柳町1丁目", "大字今津"]
    assert block["towns"][0]["ages"][0] == "229" and block["towns"][1]["ages"][-2] == "73"
    # 秘匿された町丁は年齢階級が None。年齢不詳が数値のことと、…のことがある
    assert block["towns"][2]["ages"][:-1] == [None] * 18 and block["towns"][2]["ages"][-1] == "0"
    assert block["towns"][3]["ages"] == [None] * 19


def test_parse_sheet_without_a_ward_row_returns_none(tmp_path):
    assert parse_sheet(_file(tmp_path, ward_name=None), "門司区", AS_OF, "x")["ward"] is None


def test_parse_sheet_accepts_the_short_sheet_name_and_a_missing_title(tmp_path):
    path = _sheet(tmp_path / "a.xlsx", "小倉北", "小倉北区", _ward_rows(TOWNS, "小倉北区"), title="")
    assert parse_sheet(path, "小倉北区", AS_OF, "x")["ward"]["name"] == ""


def test_parse_sheet_stops_on_a_wrong_ward_sheet_or_title(tmp_path):
    with pytest.raises(ValueError, match="シート名"):
        parse_sheet(_file(tmp_path), "若松区", AS_OF, "x")
    with pytest.raises(ValueError, match="ファイルの区名"):
        parse_sheet(_file(tmp_path, title="＜＜　若松区　＞＞"), "門司区", AS_OF, "x")


def test_parse_sheet_stops_on_a_changed_header(tmp_path):
    header = list(HEADER3)
    header[10] = "25～30"
    with pytest.raises(ValueError, match="見出しが想定と違います"):
        parse_sheet(_file(tmp_path, header=header), "門司区", AS_OF, "x")


def test_parse_sheet_stops_on_a_row_without_a_name(tmp_path):
    rows = _ward_rows(TOWNS)
    rows.insert(4, ["", 1, 2, 1, 1] + [0] * 19)
    path = _sheet(tmp_path / "a.xlsx", "門司", "門司区", rows)
    with pytest.raises(ValueError, match="先頭（町丁字名）が読めません"):
        parse_sheet(path, "門司区", AS_OF, "x")


def test_parse_sheet_skips_only_the_listed_stray_rows(tmp_path, monkeypatch):
    rows = _ward_rows(TOWNS)
    stray = ["", "", "", "", "", 5.0] + [""] * 19
    rows.insert(4, stray)
    path = _sheet(tmp_path / "a.xlsx", "門司", "門司区", rows)
    # 見出し 4 行 + 空行の次の行から。位置は rows の先頭からの 0 起点（タイトル・空行・見出し 2 行・空行で 5 行）
    index = 5 + 4
    monkeypatch.setitem(STRAY_ROWS, ("門司区", AS_OF), {index: {5: 5.0}})
    assert len(parse_sheet(path, "門司区", AS_OF, "x")["towns"]) == 4
    monkeypatch.setitem(STRAY_ROWS, ("門司区", AS_OF), {index: {5: 6.0}})
    with pytest.raises(ValueError, match="読めません"):
        parse_sheet(path, "門司区", AS_OF, "x")


def test_parse_sheet_stops_on_a_total_row_a_duplicate_town_a_mismatched_mirror_or_a_mixed_row(tmp_path):
    with pytest.raises(ValueError, match="見出しか合計"):
        parse_sheet(_file(tmp_path, TOWNS + [_row("北九州市計", 1, 1, 1, 0, _ages(1))]), "門司区", AS_OF, "x")
    with pytest.raises(ValueError, match="重複"):
        parse_sheet(_file(tmp_path, TOWNS + [TOWNS[0]]), "門司区", AS_OF, "x")
    mirrored = list(TOWNS[0])
    mirrored[24] = "別の町"
    with pytest.raises(ValueError, match="左右"):
        parse_sheet(_file(tmp_path, [mirrored]), "門司区", AS_OF, "x")
    mixed = _row("混在", 9, 9, 5, 4, ["X"] + [1] * 17)
    with pytest.raises(ValueError, match="混ざっています"):
        parse_sheet(_file(tmp_path, [mixed], ward_name=None), "門司区", AS_OF, "x")
    with pytest.raises(ValueError, match="世帯数・人口として読めない"):
        parse_sheet(_file(tmp_path, [_row("x町", "x", 1, 1, 0, _ages(1))], ward_name=None), "門司区", AS_OF, "x")


def test_parse_sheet_stops_on_a_ward_row_after_towns_or_a_suppressed_ward_row(tmp_path):
    rows = [TOWNS[0], _row("門司区", 1, 1, 1, 0, _ages(1))]
    with pytest.raises(ValueError, match="先頭にありません"):
        parse_sheet(_sheet(tmp_path / "a.xlsx", "門司", "門司区", rows), "門司区", AS_OF, "x")
    rows = [_row("門司区", 1, 1, 1, 0, ["x"] * 18), TOWNS[0]]
    with pytest.raises(ValueError, match="区の合計の年齢"):
        parse_sheet(_sheet(tmp_path / "b.xlsx", "門司", "門司区", rows), "門司区", AS_OF, "x")


def _age_ward_file(tmp_path, total=1019, name="age.xlsx"):
    book = openpyxl.Workbook()
    sheet = book.active
    sheet.title = "年齢別"
    names = list(WARDS)
    sheet.append(["年齢(各歳)", "北九州市", "", ""] + [value for ward in names for value in (ward, "", "")])
    sheet.append([""] * 25)
    sheet.append([""] + ["総数", "男", "女"] * (len(names) + 1))
    sheet.append([""] * 25)
    sheet.append(["総数", 1, 1, 1] + [value for _ in names for value in (total, total - 400, 400)])
    book.save(tmp_path / name)
    return tmp_path / name


def test_parse_age_ward_reads_the_total_male_and_female_of_each_ward(tmp_path):
    result = parse_age_ward(_age_ward_file(tmp_path), "x")
    assert set(result) == set(WARDS)
    assert result["八幡西区"] == {"population_total": "1019", "population_male": "619", "population_female": "400"}


def _files(tmp_path, towns_by_ward=None, drop_ward_row=()):
    files = {}
    for ward, (_, _, sheets) in WARDS.items():
        towns = (towns_by_ward or {}).get(ward, TOWNS)
        name = None if ward in drop_ward_row else ward
        files[ward] = (f"https://example/{ward}.xlsx", _sheet(tmp_path / f"{ward}.xlsx", sheets[0], ward, _ward_rows(towns, name)))
    return files


def test_parse_point_makes_the_standard_keys_for_both_tables(tmp_path):
    population, age = parse_point(AS_OF, _files(tmp_path))
    assert len(population) == 7 * 5 and population[0]["row_order"] == 1 and population[-1]["row_order"] == 35
    assert [r["city_code"] for r in population if r["row_type"] == "区"] == [WARD_CODES[w] for w in WARDS]
    ward = population[0]
    assert ward["row_type"] == "区" and ward["street_address"] == "" and ward["source_url"] == "https://example/門司区.xlsx"
    assert ward["year"] == "2026" and ward["as_of_date"] == "2026-03-31" and ward["population_total"] == "1017"
    assert population[1]["row_type"] == "町丁" and population[1]["street_address"] == "青葉台"
    # 年齢別: 区の合計の行と町丁ごとに 20 行（総数・18 階級・年齢不詳）
    assert len(age) == 7 * 5 * 20
    first = [r for r in age if r["row_order"] == 2]
    assert [r["age_group"] for r in first][:4] == ["総数", "0～4歳", "5～9歳", "10～14歳"]
    assert [r["age_group"] for r in first][-2:] == ["85歳以上", "年齢不詳"]
    assert (first[0]["age_from"], first[0]["age_to"]) == ("", "") and (first[1]["age_from"], first[1]["age_to"]) == ("0", "4")
    assert (first[-2]["age_from"], first[-2]["age_to"]) == ("85", "") and (first[-1]["age_from"], first[-1]["age_to"]) == ("", "")
    assert first[0]["population_total"] == "229" and first[1]["population_total"] == "229"
    hidden = [r for r in age if r["row_order"] == 4]
    assert hidden[0]["population_total"] == "10" and {r["population_total"] for r in hidden[1:-1]} == {""}
    assert hidden[-1]["population_total"] == "0"
    assert {r["population_total"] for r in age if r["row_order"] == 5 and r["age_group"] == "年齢不詳"} == {""}


def test_parse_point_fills_the_missing_ward_rows_from_the_age_ward_file(tmp_path):
    files = _files(tmp_path, drop_ward_row=list(WARDS))
    with pytest.raises(ValueError, match="補う"):
        parse_point(AS_OF, files)
    population, age = parse_point(AS_OF, files, ("https://example/age.xlsx", _age_ward_file(tmp_path, total=1017)))
    ward = population[0]
    assert (ward["row_type"], ward["household_total"], ward["population_total"], ward["population_male"]) == ("区", "", "1017", "617")
    assert ward["source_url"] == "https://example/age.xlsx"
    assert not [r for r in age if r["row_type"] == "区"]
    # 町丁の人口の和が違えば止まる
    with pytest.raises(ValueError, match="総数と違います"):
        parse_point(AS_OF, files, ("https://example/age.xlsx", _age_ward_file(tmp_path, total=1018, name="age2.xlsx")))


def test_resources_checks_the_license_and_reads_the_points(monkeypatch):
    def package(license_id="cc-by", state="active", name="2026(令和8)年9月30日現在町・世帯・男女・年齢別人口（門司区）"):
        return {
            "success": True,
            "result": {
                "license_id": license_id,
                "state": state,
                "private": False,
                "title": "北九州市　各月町・世帯・男女・年齢別（門司区）",
                "resources": [
                    {"name": name, "format": "XLS", "url": "https://x/download/2026_09_a.xls"},
                    {"name": "平成31年3月31日現在町・世帯・男女・年齢別人口（門司区）", "format": "XLS", "url": "https://x/download/2019_03_a.xls"},
                ],
            },
        }

    monkeypatch.setattr(tp, "_json", lambda url: package())
    assert _resources("machibetsujinkoumoji", "門司区") == {
        date(2019, 3, 31): ["https://x/download/2019_03_a.xls"],
        date(2026, 9, 30): ["https://x/download/2026_09_a.xls"],
    }
    monkeypatch.setattr(tp, "_json", lambda url: package(license_id="cc-by-nc"))
    with pytest.raises(RuntimeError, match="ライセンス"):
        _resources("machibetsujinkoumoji", "門司区")
    monkeypatch.setattr(tp, "_json", lambda url: package(name="2026(令和8)年9月30日現在町・世帯・男女・年齢別人口（若松区）"))
    with pytest.raises(RuntimeError, match="リソースの名前"):
        _resources("machibetsujinkoumoji", "門司区")
    monkeypatch.setattr(tp, "_json", lambda url: package(name="年齢別人口（門司区）"))
    with pytest.raises(RuntimeError, match="時点が読めません"):
        _resources("machibetsujinkoumoji", "門司区")


def test_download_requires_the_same_content_for_the_same_point(tmp_path, monkeypatch):
    contents = {"https://x/a": b"same", "https://x/b": b"same", "https://x/c": b"other"}
    monkeypatch.setattr(tp, "_get", lambda url: contents[url])
    assert _download(["https://x/a", "https://x/b"], tmp_path / "f.xls") == "https://x/a"
    with pytest.raises(RuntimeError, match="中身が違います"):
        _download(["https://x/a", "https://x/c"], tmp_path / "g.xls")
