from datetime import date

from municipalities import judge

COLUMNS = [
    {"name": "全国地方公共団体コード", "requirement": "推奨", "format": "文字列"},
    {"name": "名称", "requirement": "必須", "format": "文字列"},
    {"name": "所在地_連結表記", "requirement": "必須", "format": "文字列"},
    {"name": "緯度", "requirement": "推奨", "format": "文字列"},
    {"name": "経度", "requirement": "推奨", "format": "文字列"},
    {"name": "収容人数", "requirement": "任意", "format": "数値（半角数字）"},
]
ITEM = {"row_name": "名称", "identifiers": ["全国地方公共団体コード", "緯度", "経度"]}
LABELS = {
    "rows_before_header": {"requirement": "レコードの単位"},
    "total_row": {"requirement": "レコードの単位"},
    "example_row": {"requirement": "レコードの単位"},
    "renamed_column": {"requirement": "項目の統一"},
    "empty_code": {"requirement": "共通コード"},
    "latlng_swapped": {"requirement": "共通コード"},
    "stale": {"requirement": "バージョン"},
}
TODAY = date(2026, 12, 2)


def run(rows, modified="2026-11-01"):
    return judge.judge(ITEM, COLUMNS, {"住所": "所在地_連結表記"}, rows, "252018", modified, TODAY)


def labels(result):
    return [i.label for i in result.issues]


def test_check_digit():
    assert judge.check_digit("25201") == "252018"
    assert judge.valid_lg_code("252018")
    assert not judge.valid_lg_code("252019")


def test_clean_file_has_no_issues():
    rows = [
        ["全国地方公共団体コード", "名称", "所在地_連結表記", "緯度", "経度", "収容人数"],
        ["252018", "A小学校", "滋賀県大津市1", "35.0", "135.9", "100"],
    ]
    result = run(rows)
    assert result.issues == []
    assert judge.stage(True, result.issues, LABELS) == 3


def test_fixes_are_labeled_and_the_stage_stays_on_the_published_file():
    rows = [
        ["AED一覧"],
        ["全国地方公共団体コード", "名称", "住所", "緯度", "経度", "収容人数"],
        ["", "A小学校", "滋賀県大津市1", "135.9", "35.0", "1,200"],
        ["", "合計", "", "", "", "1,200"],
    ]
    result = run(rows)
    assert labels(result) == [
        "rows_before_header", "renamed_column", "total_row",
        "empty_code", "latlng_swapped", "number_format",
    ]
    [row] = result.rows
    assert row["全国地方公共団体コード"] == "252018"
    assert (row["緯度"], row["経度"]) == ("35.0", "135.9")
    assert row["収容人数"] == "1200"
    assert row["_fixes"] == ["empty_code", "latlng_swapped", "number_format"]
    assert judge.stage(True, result.issues, LABELS | {"number_format": {"requirement": "項目の統一"}}) == 1


def test_drops_sample_rows_left_in_a_file():
    rows = [
        ["全国地方公共団体コード", "名称", "所在地_連結表記", "緯度", "経度"],
        ["252018", "○○公民館", "北海道札幌市厚別区2○-○ ○○ビル1階", "35.0", "135.9"],
        ["252018", "○○家住宅", "滋賀県大津市1", "35.0", "135.9"],
    ]
    result = run(rows)
    assert labels(result) == ["example_row"]
    assert [r["名称"] for r in result.rows] == ["○○家住宅"]


def test_drops_sample_rows_with_renketsu_column():
    polling_columns = [
        {"name": "全国地方公共団体コード", "requirement": "推奨", "format": "文字列"},
        {"name": "名称", "requirement": "必須", "format": "文字列"},
        {"name": "連結表記", "requirement": "必須", "format": "文字列"},
    ]
    rows = [
        ["全国地方公共団体コード", "名称", "連結表記"],
        ["011002", "○○投票所", "北海道札幌市厚別区青葉町一丁目○-○　○○ビル1階"],
        ["032140", "大更コミュニティセンター", "岩手県八幡平市"],
    ]
    result = judge.judge(ITEM, polling_columns, {}, rows, "032140", "2026-11-01", TODAY)
    assert labels(result) == ["example_row"]
    assert [r["名称"] for r in result.rows] == ["大更コミュニティセンター"]


def test_drops_template_description_rows():
    sd_columns = [
        {"name": "学校ID", "requirement": "必須", "format": "文字列"},
        {"name": "学校所在地_市区町村名", "requirement": "必須", "format": "文字列"},
        {"name": "学校所在地_全国地方公共団体コード", "requirement": "推奨", "format": "文字列"},
        {"name": "学校名称", "requirement": "必須", "format": "文字列"},
    ]
    sd_item = {"row_name": "学校名称", "identifiers": ["情報の管理主体_全国地方公共団体コード"]}
    rows = [
        ["学校ID", "学校所在地_市区町村名", "学校所在地_全国地方公共団体コード", "学校名称"],
        ["学校を一意に特定するためのID。", "学校所在地の市町村名。", "学校所在地の全国地方公共団体コード（6桁）を記載。", "学校の正式名称を記載。"],
        ["ES005", "日立市", "082023", "仲町小学校"],
    ]
    result = judge.judge(sd_item, sd_columns, {}, rows, "082023", "2026-11-01", TODAY)
    assert labels(result) == ["example_row"]
    assert [r["学校名称"] for r in result.rows] == ["仲町小学校"]


def test_only_code_issues_make_stage_2():
    rows = [
        ["全国地方公共団体コード", "名称", "所在地_連結表記", "緯度", "経度"],
        ["252018", "A小学校", "滋賀県大津市1", "", ""],
    ]
    assert judge.stage(True, run(rows).issues, LABELS) == 2


def test_stale_does_not_lower_the_stage():
    rows = [
        ["全国地方公共団体コード", "名称", "所在地_連結表記", "緯度", "経度"],
        ["252018", "A小学校", "滋賀県大津市1", "35.0", "135.9"],
    ]
    result = run(rows, modified="2024-01-01")
    assert labels(result) == ["stale"]
    assert judge.stage(True, result.issues, LABELS) == 3


def test_a_further_venue_takes_the_name_of_the_event_above_it():
    item = {"row_name": "名称", "identifiers": []}
    rows = [
        ["名称", "所在地_連結表記", "収容人数"],
        ["催し", "○○市中央1", "10"],
        ["", "○○市中央2", ""],
        ["", "", ""],
        ["別の催し", "○○市中央3", "30"],
    ]
    args = COLUMNS, {}, rows, "252018", "", TODAY

    result = judge.judge(item | {"continued_names": True}, *args)

    assert [r["名称"] for r in result.rows] == ["催し", "催し", "別の催し"]
    assert [r["収容人数"] for r in result.rows] == ["10", "", "30"]
    assert [r["_fixes"] for r in result.rows] == [[], ["continued_row"], []]
    assert [i.count for i in result.issues if i.label == "continued_row"] == [1]
    assert [r["名称"] for r in judge.judge(item, *args).rows] == ["催し", "", "別の催し"]


def test_another_layout_gets_one_label_and_no_rows():
    result = run([["校区", "0歳", "1歳"], ["A校区", "10", "12"]])
    assert labels(result) == ["other_format"]
    assert result.rows == []


def test_not_published_is_stage_0():
    assert judge.stage(False, [], LABELS) == 0


def test_missing_lg_code_column_is_filled_with_the_publisher():
    rows = [
        ["名称", "所在地_連結表記", "緯度", "経度"],
        ["A小学校", "滋賀県大津市1", "35.0", "135.9"],
    ]
    result = run(rows)
    assert [(i.label, i.column, i.fixed) for i in result.issues] == [
        ("missing_code", "全国地方公共団体コード", True),
    ]
    assert result.rows[0]["全国地方公共団体コード"] == "252018"
    assert result.rows[0]["_fixes"] == ["missing_code"]
    assert judge.stage(True, result.issues, LABELS | {"missing_code": {"requirement": "共通コード"}}) == 2



def test_linkdata_schema_rows_do_not_become_records():
    rows = [
        ["#property", "名称", "住所", "緯度", "経度"],
        ["#object_type_xsd", "string", "string", "string", "string"],
        ["#property_context", "Assertion", "Assertion", "Assertion", "Assertion"],
        ["1", "A小学校", "滋賀県大津市1", "35.0", "135.9"],
    ]
    [row] = run(rows).rows
    assert row["名称"] == "A小学校"
    assert row["所在地_連結表記"] == "滋賀県大津市1"



def test_spreadsheet_midnight_is_normalized_for_date_columns():
    columns = [{"name": "名称", "requirement": "必須", "format": "文字列"},
               {"name": "調査年月日", "requirement": "必須", "format": "日付（YYYY-MM-DD）"}]
    rows = [
        ["名称", "調査年月日"],
        ["地区A", "2026-03-12 00:00:00"],
        ["地区B", "2026-03-12"],
        ["地区C", "2026-03-12 01:30:00"],
    ]
    result = judge.judge({"row_name": "名称", "identifiers": []}, columns, {}, rows, "", "", TODAY)
    assert [row["調査年月日"] for row in result.rows] == [
        "2026-03-12", "2026-03-12", "2026-03-12 01:30:00",
    ]
    assert [row["_fixes"] for row in result.rows] == [["date_format"], [], []]


def test_values_are_checked_against_the_definition_and_fixed_only_when_derivable():
    columns = COLUMNS + [{"name": "名称_カナ", "requirement": "推奨", "format": "文字列（全角カナ）"},
                         {"name": "法人番号", "requirement": "推奨", "format": "文字列（半角数字）"}]
    rows = [
        [c["name"] for c in columns],
        ["252018", "", "滋賀県大津市1", "35.0", "135.9", "", "ｴｰ", "8.00002E+12"],
        ["252018", "B小学校", "滋賀県大津市2", "", "", "", "ビー", "8000020252018"],
    ]
    result = judge.judge(ITEM, columns, {}, rows, "252018", "2026-11-01", TODAY)
    assert {(i.label, i.column, i.count, i.fixed) for i in result.issues} == {
        ("empty_value", "名称", 1, False),
        ("value_format", "名称_カナ", 1, True),
        ("value_format", "法人番号", 1, False),
        ("empty_code", "緯度", 1, False),
        ("empty_code", "経度", 1, False),
    }
    assert result.rows[0]["名称_カナ"] == "エー" and "value_format" in result.rows[0]["_fixes"]
    assert result.rows[0]["法人番号"] == "8.00002E+12"


def test_legacy_inventory_keeps_dataset_fields_without_inventing_file_metadata():
    from scripts.build_city import load_aliases, load_items

    item = next(i for i in load_items() if i["id"] == "open_data_list")
    aliases = load_aliases() | item["aliases"]

    def inventory(header, values):
        return judge.judge(item, item["columns"], aliases, [header, values], "016918", "", TODAY)

    header = ["都道府県コード又は市区町村コード", "NO", "市区町村名", "データ名称", "データ形式", "最終更新日", "URL"]
    row = ["16918", "1", "別海町", "016918_care_service", "CSV", "2020/1/8", "https://example.jp/list"]
    result = inventory(header, row)
    assert {i.column for i in result.issues if i.label == "missing_column" and not i.fixed} == {
        "ファイル_ID", "ファイル_タイトル", "ファイル_最終更新日"
    }
    record, = result.rows
    assert record["全国地方公共団体コード"] == "016918"
    assert record["データセット_最終更新日"] == "2020-01-08"
    assert record["データセット_URL"] == "https://example.jp/list"
    assert not any(record[n] for n in ("ファイル_ID", "ファイル_タイトル", "ファイル_最終更新日"))

    # A title or identifier is still required; an AED list cannot substitute for this inventory.
    assert not inventory(header, row[:3] + [""] + row[4:]).rows
    assert not inventory(header, row[:1] + [""] + row[2:]).rows
    assert not inventory(header[:3] + ["名称", "住所", "緯度", "経度"], row).rows
    assert not inventory(header[:5], row[:5]).rows
    assert inventory(header + ["ファイル_タイトル", "ファイル_最終更新日"], row + ["施設.csv", ""]).rows


def test_duplicate_ignores_unmapped_columns():
    result = run([
        ["名称", "所在地_連結表記", "区分"],
        ["体育館", "○○市", "屋内"],
        ["体育館", "○○市", "屋外"],
        ["体育館", "○○市", "屋内"],
    ])
    assert len(result.rows) == 1
    assert [i.count for i in result.issues if i.label == "duplicate_row"] == [2]


def test_skip_subheaders_only_when_all_required_facility_fields_are_blank():
    result = run([
        ["区分", "名称", "住所", "収容人数"],
        ["", "　", "", "内訳"],
        ["休止中の施設"],
        ["", "保育所", "", ""],
        ["", "", "○○市", ""],
    ])
    assert [(r["名称"], r["所在地_連結表記"]) for r in result.rows] == [("保育所", ""), ("", "○○市")]
    assert [i.count for i in result.issues if i.label == "empty_facility_row"] == [2]
    assert "duplicate_row" not in labels(result)


def test_evacuation_capacity_uses_source_headings_and_marks_unknown_values():
    from scripts.build_city import load_items

    item = next(i for i in load_items() if i["id"] == "evacuation_space")
    for heading in ("収容人数", "収容可能人数", "想定収容人数（人）", "想定収容人数"):
        rows = [["名称", "住所", heading], *[["体育館", "○○市", v] for v in ("395", "319", "-", "0")]]
        result = judge.judge(item, item["columns"], item["aliases"], rows, "", "", TODAY)
        assert [r["想定収容人数"] for r in result.rows] == ["395", "319", "", "0"]
        assert "capacity_unknown" in result.rows[2]["_fixes"]
        assert rows[3][2] == "-"


def test_keep_facility_with_alternate_name_and_do_not_filter_other_layouts():
    columns = COLUMNS + [{"name": "名称_通称", "requirement": "推奨", "format": "文字列"}]
    rows = [["名称", "所在地_連結表記", "名称_通称"], ["", "", "児童館"]]
    assert judge.judge(ITEM, columns, {}, rows, "", "", TODAY).rows
    columns = [{"name": "種別", "requirement": "必須", "format": "文字列"}, COLUMNS[3]]
    rows = [["種別", "緯度"], ["", "35.0"]]
    assert judge.judge(ITEM | {"row_name": "種別"}, columns, {}, rows, "", "", TODAY).rows


def test_evacuation_capacity_prefers_the_site_to_the_shelter_and_respects_exact_names():
    from scripts.build_city import load_items

    item = next(i for i in load_items() if i["id"] == "evacuation_space")
    rows = [["名称", "住所", "想定収容人数（避難所）", "想定収容人数（避難場所）"], ["学校", "○○市", "50", "300"]]
    result = judge.judge(item, item["columns"], item["aliases"], rows, "", "", TODAY)
    assert result.rows[0]["想定収容人数"] == "300"
    rows[0].append("想定収容人数")
    rows[1].append("100")
    result = judge.judge(item, item["columns"], item["aliases"], rows, "", "", TODAY)
    assert result.rows[0]["想定収容人数"] == "100"
    for missing in ("", "-"):
        rows[1][-1] = missing
        result = judge.judge(item, item["columns"], item["aliases"], rows, "", "", TODAY)
        assert result.rows[0]["想定収容人数"] == "300"


def test_capacity_column_ignores_totals_examples_and_empty_facility_rows():
    from scripts.build_city import load_items

    item = next(i for i in load_items() if i["id"] == "evacuation_space")
    for excluded in (["合計", "", "100"], ["○○学校", "○○市", "50"], ["", "", "内訳"]):
        rows = [
            ["名称", "住所", "想定収容人数", "収容人数"],
            excluded,
            ["体育館", "○○市", "", "395"],
            ["体育館", "○○市", "", "319"],
        ]
        result = judge.judge(item, item["columns"], item["aliases"], rows, "", "", TODAY)
        assert [r["想定収容人数"] for r in result.rows] == ["395", "319"]
        assert any(i.column == "想定収容人数" and i.original == "収容人数" for i in result.issues)


def test_komae_event_skips_only_rows_without_any_event_information(monkeypatch):
    from scripts import build_city

    item = next(item for item in build_city.load_items() if item["id"] == "event")
    csv_text = (
        "都道府県コード又は市区町村コード,NO,都道府県名,市区町村名,イベント名,"
        "開始日,終了日,開始時間,終了時間,場所名称,住所,補足情報\n"
        "132195,41,東京都,狛江市,催し,2026-01-05,2026-01-05,10:00,11:00,公民館,○○市中央,\n"
        "132195,42,東京都,狛江市,　,,,,,,,\n"
        "132195,43,東京都,狛江市,,,,,,,,記録がある行\n"
    )
    monkeypatch.setattr(build_city.read, "download", lambda *args: csv_text.encode())
    monkeypatch.setattr(build_city.file_dates, "enrich", lambda code, source: source)

    _, result = build_city.judge_item({"lg_code": "132195"}, item, TODAY)

    assert [row["イベント名"] for row in result.rows] == ["催し", ""]
    assert [issue.count for issue in result.issues if issue.label == "metadata_only_row"] == [1]


def test_fixes_mismatched_other_city_code_when_publisher_name_matches():
    columns = COLUMNS + [
        {"name": "地方公共団体名", "requirement": "任意", "format": "文字列"},
        {"name": "所在地_全国地方公共団体コード", "requirement": "推奨", "format": "文字列"},
        {"name": "所在地_都道府県", "requirement": "推奨", "format": "文字列"},
    ]
    rows = [
        ["全国地方公共団体コード", "地方公共団体名", "名称", "所在地_全国地方公共団体コード", "所在地_都道府県", "所在地_連結表記", "緯度", "経度"],
        ["442011", "大分県大分市", "施設A", "442011", "大分県", "大分県大分市1", "33.2", "131.6"],
        ["442020", "大分県大分市", "施設B", "442020", "大分県", "大分県別府市1", "33.2", "131.6"],
        ["442020", "大分県別府市", "施設C", "442020", "大分県", "大分県別府市2", "33.2", "131.6"],
    ]
    result = judge.judge(ITEM, columns, {}, rows, "442011", "2026-11-01", TODAY)
    assert [r["全国地方公共団体コード"] for r in result.rows] == ["442011", "442011", "442020"]
    assert [r["所在地_全国地方公共団体コード"] for r in result.rows] == ["442011", "442020", "442020"]
    assert result.rows[1]["_fixes"] == ["invalid_lg_code"]
    assert result.rows[2]["_fixes"] == []
    assert [(i.label, i.column, i.count, i.fixed) for i in result.issues] == [
        ("invalid_lg_code", "全国地方公共団体コード", 1, True),
    ]
    assert judge.stage(True, result.issues, LABELS | {"invalid_lg_code": {"requirement": "共通コード"}}) == 2


def test_legacy_municipality_name_fixes_dragged_code_only_in_legacy_format():
    columns = COLUMNS + [
        {"name": "地方公共団体名", "requirement": "任意", "format": "文字列"},
        {"name": "所在地_都道府県", "requirement": "推奨", "format": "文字列"},
        {"name": "所在地_市区町村", "requirement": "推奨", "format": "文字列"},
    ]
    aliases = {"都道府県コード又は市区町村コード": "全国地方公共団体コード", "都道府県名": "所在地_都道府県", "市区町村名": "所在地_市区町村"}
    legacy_rows = [
        ["都道府県コード又は市区町村コード", "都道府県名", "市区町村名", "名称", "所在地_連結表記"],
        ["222119", "静岡県", "富士市", "東小学校", "静岡県富士市1"],
    ]
    legacy_res = judge.judge(ITEM, columns, aliases, legacy_rows, "222101", "2026-11-01", TODAY)
    assert legacy_res.rows[0]["全国地方公共団体コード"] == "222101"
    assert legacy_res.rows[0]["_fixes"] == ["invalid_lg_code"]

    modern_rows = [
        ["全国地方公共団体コード", "所在地_都道府県", "所在地_市区町村", "名称", "所在地_連結表記"],
        ["222119", "静岡県", "富士市", "東小学校", "静岡県富士市1"],
    ]
    modern_res = judge.judge(ITEM, columns, aliases, modern_rows, "222101", "2026-11-01", TODAY)
    assert modern_res.rows[0]["全国地方公共団体コード"] == "222119"


def test_prefecture_publisher_and_ambiguous_name_are_not_rewritten():
    columns = COLUMNS + [
        {"name": "地方公共団体名", "requirement": "任意", "format": "文字列"},
        {"name": "所在地_都道府県", "requirement": "推奨", "format": "文字列"},
    ]
    rows = [
        ["全国地方公共団体コード", "地方公共団体名", "名称", "所在地_都道府県", "所在地_連結表記"],
        ["132063", "府中市", "施設A", "", "○○市1"],
    ]
    # Ambiguous without prefecture; disambiguated when prefecture is given.
    assert judge.judge(ITEM, columns, {}, rows, "132063", "2026-11-01", TODAY).rows[0]["全国地方公共団体コード"] == "132063"
    rows[1][0] = "342084"
    assert judge.judge(ITEM, columns, {}, rows, "132063", "2026-11-01", TODAY).rows[0]["全国地方公共団体コード"] == "342084"
    rows[1][3] = "東京都"
    assert judge.judge(ITEM, columns, {}, rows, "132063", "2026-11-01", TODAY).rows[0]["全国地方公共団体コード"] == "132063"
    # Prefecture publisher must never overwrite municipal codes.
    pref_rows = [
        ["全国地方公共団体コード", "地方公共団体名", "名称", "所在地_連結表記"],
        ["131016", "東京都", "施設B", "東京都千代田区1"],
    ]
    assert judge.judge(ITEM, columns, {}, pref_rows, "130001", "2026-11-01", TODAY).rows[0]["全国地方公共団体コード"] == "131016"


def test_drops_version_rows_without_location():
    rows = [
        ["投票区名", "名称", "連結表記", "緯度", "経度"],
        ["第1投票所", "虎ノ門いきいきプラザ", "○○市中央1-2-3", "35.667896", "139.748736"],
        ["第2投票所", "Ver202505", "○○市中央1-2-4", "35.66", "139.74"],
        ["投票所一覧", "Ver202505", "", "", ""],
        ["", "バージョン2", "", "", ""],
    ]
    cols = [
        {"name": "投票区名", "requirement": "推奨", "format": "文字列"},
        {"name": "名称", "requirement": "必須", "format": "文字列"},
        {"name": "連結表記", "requirement": "必須", "format": "文字列"},
        {"name": "緯度", "requirement": "推奨", "format": "文字列"},
        {"name": "経度", "requirement": "推奨", "format": "文字列"},
    ]
    result = judge.judge({"row_name": "名称", "identifiers": ["緯度", "経度"]}, cols, {}, rows, "131032", "", TODAY)
    assert [r["名称"] for r in result.rows] == ["虎ノ門いきいきプラザ", "Ver202505"]
    assert judge.Issue("version_row", column="名称", count=2, fixed=True) in result.issues


def test_keeps_codes_of_the_publishers_wards_and_of_associations():
    columns = COLUMNS + [{"name": "地方公共団体名", "requirement": "任意", "format": "文字列"}]
    rows = [
        ["全国地方公共団体コード", "地方公共団体名", "名称", "所在地_連結表記"],
        ["141011", "横浜市", "区の施設", "○○市中央1-2-3"],
        ["141313", "横浜市", "川崎市の区のコードの施設", "○○市中央1-2-4"],
        ["148016", "横浜市", "組合の施設", "○○市中央1-2-5"],
        ["１４１００３", "横浜市", "全角の施設", "○○市中央1-2-6"],
    ]
    rows[3][0] = judge.check_digit("14801")
    result = judge.judge(ITEM, columns, {}, rows, "141003", "", TODAY)
    assert [r["全国地方公共団体コード"] for r in result.rows] == ["141011", "141003", rows[3][0], "141003"]
    assert [r["_fixes"] for r in result.rows] == [[], ["invalid_lg_code"], [], ["invalid_lg_code"]]


def test_reviewed_wrong_codes_are_replaced_without_a_name_column():
    rows = [["全国地方公共団体コード", "名称", "所在地_連結表記"], ["116734", "施設A", "○○市中央1-2-3"]]
    plain = judge.judge(ITEM, COLUMNS, {}, rows, "112259", "", TODAY)
    assert [r["全国地方公共団体コード"] for r in plain.rows] == ["116734"]
    result = judge.judge(ITEM | {"wrong_codes": ["116734"]}, COLUMNS, {}, rows, "112259", "", TODAY)
    assert [r["全国地方公共団体コード"] for r in result.rows] == ["112259"]
    assert judge.Issue("invalid_lg_code", column="全国地方公共団体コード", count=1, fixed=True) in result.issues
