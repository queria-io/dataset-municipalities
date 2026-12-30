import json
from datetime import date

import pytest

from municipalities import catalog, observations, ownership
from scripts import archive_observations, build_city


def test_exact_name_disambiguation():
    assert ownership.name_codes("愛媛県上浮穴郡久万高原町") == {"383864"}
    assert ownership.name_codes("宮崎県西諸県郡高原町") == {"453617"}
    assert ownership.name_codes("府中市") == {"132063", "342084"}
    assert ownership.name_codes("府中市", "東京都") == {"132063"}
    assert ownership.name_codes("郡上市") == {"212199"}


def package(name, url, org=""):
    return catalog.Package("1", name, "", "https://example.jp/download", "",
                           [catalog.Resource("data", url, "CSV", "")], organization_name=org)


def test_metadata_before_resource_selection():
    ours = package("子育て施設一覧", "https://example.jp/402109_preschool.csv")
    candidates = [
        package("【海津市】子育て施設一覧", "https://example.jp/a.csv"),
        package("子育て施設一覧", "https://example.jp/b.csv", "海津市"),
        package("子育て施設一覧", "https://example.jp/212211_preschool.csv"),
        ours,
    ]
    assert catalog.owned_by("402109", candidates) == [ours]
    assert not catalog.owned_by("453617", [package("AED", "https://example.jp/a.csv", "久万高原町")])


@pytest.mark.parametrize("code,other,name", [
    ("453617", "383864", "愛媛県久万高原町"),
    ("402303", "213039", "笠松町"),
    ("402109", "212211", "海津市"),
    ("012262", "12297", "富良野市"),
    ("014338", "", "月形町"),
    ("013030", "012297", ""),
])
def test_foreign_rows_are_rejected_before_code_completion(code, other, name):
    rows = [["市区町村コード", "市区町村名"], [other, name], ["", ""]]
    assert ownership.select_rows(code, rows, 0, {}) == []


def test_a_publisher_may_operate_facilities_outside_its_boundaries():
    rows = [["全国地方公共団体コード", "地方公共団体名", "所在地_市区町村"],
            ["131016", "千代田区", "中央区"], ["131024", "千代田区", "千代田区"]]
    # A code discrepancy with a matching publisher name remains visible for review.
    assert ownership.select_rows("131016", rows, 0, {}) == rows
    assert ownership.select_rows("130001", rows, 0, {}) == rows


def test_legacy_regional_rows_are_selected_before_generating_keys_or_previews(monkeypatch):
    item = next(i for i in build_city.load_items() if i["id"] == "evacuation_space")
    item["sources"] = [{"lg_code": "212121", "url": "https://example.jp/shared.csv", "format": "CSV",
                        "page_url": "https://example.jp/region"}]
    data = ("市区町村コード,市区町村名,名称,住所,NO\n"
            "212121,土岐市,会館,市内,1\n"
            "212059,関市,別の会館,市内,1\n"
            ",,不明,市内,1\n").encode()
    monkeypatch.setattr(build_city.read, "download", lambda *args: data)
    files = {}
    _, result = build_city.judge_item({"lg_code": "212121"}, item, date.today(), files)
    assert [r["名称"] for r in result.rows] == ["会館"]
    assert result.rows[0]["national_key"].startswith("212121:evacuation_space:")
    assert "national_key_duplicate_id" not in {i.label for i in result.issues}
    assert not files


def test_filename_disagreement_requires_independent_row_evidence(monkeypatch, tmp_path):
    item = next(i for i in build_city.load_items() if i["id"] == "public_wireless_lan")
    item["sources"] = []
    candidate = package("公衆無線LAN", "https://example.jp/011002_public_wireless_lan.csv", "森町")
    monkeypatch.setattr(catalog, "packages", lambda *args: [candidate])
    m = {"lg_code": "224618", "portal": "https://opendata.pref.shizuoka.jp", "portal_organization": "森町"}
    header = ["市区町村名", "市区町村コード", "名称", *(c["name"] for c in item["columns"]
                                                    if c["requirement"] == "必須" and c["name"] != "名称")]
    data = (",".join(header) + "\n森町,224618,施設\n").encode()
    monkeypatch.setattr(build_city.read, "download", lambda *args: data)
    _, result = build_city.judge_item(m, item, date.today())
    assert len(result.rows) == 1

    log = tmp_path / "observations.jsonl"
    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)
    monkeypatch.setenv("MUNICIPAL_OBSERVATIONS", str(log))
    data = "名称,住所\n施設,市内\n".encode()
    with observations.observe(m["lg_code"], item["id"]) as check:
        source, result = build_city.judge_item(m, item, date.today())
        assert (source, result) == (None, None)
        check.finish(source, result, searched=True)
    row = json.loads(log.read_text().splitlines()[-1])
    assert archive_observations.valid(row)
    assert row["state"] == "failed" and row["error"] == "publisher_mismatch"
    assert "operations" not in row and not row["issues"]


def test_education_location_and_prefectural_rows():
    assert ownership.select_rows("012343", [["教育機関_学校所在地_市区町村"], ["恵庭市"]], 0, {}) == []
    assert ownership.select_rows("394246", [["全国地方公共団体コード"], ["390003"]], 0, {}) == []


def test_a_prefecture_in_the_municipality_column_is_not_another_municipality():
    rows = [["教育機関_学校名", "教育機関_学校所在地_市区町村"], ["阿山小学校", "三重県"]]
    assert ownership.select_rows("242161", rows, 0, {}) == rows


@pytest.mark.parametrize("code,rows", [
    # The name column holds the prefecture
    ("262072", [["全国地方公共団体コード", "地方公共団体名", "所在地_市区町村"], ["262072", "京都府", "城陽市"]]),
    # The name column holds a slip for another municipality
    ("402231", [["都道府県コード又は市区町村コード", "市区町村名"], ["402231", "福岡市"]]),
])
def test_the_publishers_own_code_settles_the_row(code, rows):
    assert ownership.select_rows(code, rows, 0, {}) == rows


def test_the_town_column_settles_a_row_whose_code_is_the_prefectures():
    rows = [["都道府県コード又は市区町村コード", "都道府県名", "振興局", "市町村", "名称"],
            ["10006", "北海道", "空知総合振興局", "秩父別町", "秩父別町立診療所"]]
    assert ownership.select_rows("014346", rows, 0, {}) == rows
    assert ownership.select_rows("014338", rows, 0, {}) == []


def test_a_blank_publisher_is_read_from_the_town_column():
    rows = [["全国地方公共団体コード", "地方公共団体名", "都道府県コード又は市区町村コード", "都道府県名", "市区町村名"],
            ["", "", "430005", "熊本県", "多良木町"]]
    assert ownership.select_rows("435058", rows, 0, {}) == rows
    assert ownership.select_rows("435015", rows, 0, {}) == []


def test_the_definitions_example_publisher_names_nobody():
    rows = [["全国地方公共団体コード", "地方公共団体名", "名称"], ["011002", "北海道札幌市", "施設"]]
    assert ownership.select_rows("465305", rows, 0, {}) == rows
    # In Hokkaido they may be Sapporo's own rows
    assert ownership.select_rows("012025", rows, 0, {}) == []


@pytest.mark.parametrize("item_id,header,row", [
    ("care_service", "サービスの種類,都道府県コード又は市町村コード,都道府県名,市区町村名,事業所名,事業所名カナ,住所,緯度,経度,電話番号",
     "訪問介護,14346,北海道,秩父別町,施設,シセツ,町内,43.7,141.9,0000"),
    ("hospital", "都道府県コード又は市区町村コード,都道府県名,市町村,名称,名称_カナ,医療機関の種類,所在地,緯度,経度,電話番号",
     "10006,北海道,秩父別町,施設,シセツ,診療所,町内,43.7,141.9,0000"),
])
def test_older_column_names_of_care_and_hospital_lists_are_read(monkeypatch, item_id, header, row):
    item = next(i for i in build_city.load_items() if i["id"] == item_id)
    item["sources"] = [{"lg_code": "014346", "url": "https://example.jp/list.csv", "format": "CSV",
                        "page_url": "https://example.jp/list"}]
    monkeypatch.setattr(build_city.read, "download", lambda *args: f"{header}\n{row}\n".encode())
    _, result = build_city.judge_item({"lg_code": "014346"}, item, date.today())
    assert [(r["全国地方公共団体コード"], r["所在地_連結表記"]) for r in result.rows] == [("014346", "町内")]


def test_same_name_across_prefectures_must_match_within_a_regional_table():
    rows = [["地方公共団体名", "全国地方公共団体コード"],
            ["府中市", "132063"], ["府中市", "342084"], ["府中市", ""]]
    assert ownership.select_rows("132063", rows, 0, {}) == rows[:2]


def test_a_town_name_other_prefectures_have_does_not_reject_the_rows():
    # 南部町 is in 青森県, 山梨県 and 鳥取県.
    rows = [["学校名", "教育機関_学校所在地_市区町村"], ["南部町立西伯小学校", "西伯郡南部町"]]
    assert ownership.select_rows("313891", rows, 0, {}) == rows
    assert ownership.select_rows("313891", rows, 0, {}, require_match=True) == []
    assert ownership.select_rows("313903", rows, 0, {}) == []


def test_outside_facilities_in_own_location_only_file_are_kept():
    rows = [
        ["教育機関_学校名", "教育機関_学校所在地_市区町村"],
        ["第一小学校", "板橋区"],
        ["第二小学校", "板橋区"],
        ["海浜特別支援学校", "鴨川市"],
    ]
    assert ownership.select_rows("131199", rows, 0, {}) == rows
    # A shared/mismatched file still keeps only matching rows.
    assert ownership.select_rows("131199", rows, 0, {}, require_match=True) == rows[:3]


def test_alternate_publisher_heading_selects_rows():
    rows = [["名称", "住所", "自治体名（必須）"], ["会館", "○○", "市川市"], ["会館", "○○", "大津市"]]
    assert ownership.select_rows("122033", rows, 0, {"自治体名": "地方公共団体名"}) == rows[:2]


def test_standard_publisher_heading_precedes_its_variant():
    rows = [["名称", "地方公共団体名", "地方公共団体名（必須）"], ["会館", "市川市", "大津市"], ["会館", "大津市", "市川市"]]
    assert ownership.select_rows("122033", rows, 0, {}) == rows[:2]


# 23213 is 愛知県西尾市 without its check digit, or 青森県鰺ヶ沢町 (023213) without its first zero
AMBIGUOUS = "23213"


@pytest.mark.parametrize("code", ["232131", "023213"])
def test_an_ambiguous_five_digit_code_does_not_reject_the_publishers_file(code):
    rows = [["全国地方公共団体コード", "名称"], [AMBIGUOUS, "施設A"], [AMBIGUOUS, "施設B"]]
    assert ownership.select_rows(code, rows, 0, {}) == rows
    # A shared or mismatched file needs evidence for each row
    assert ownership.select_rows(code, rows, 0, {}, require_match=True) == []
    # A code that spells neither of them still names another publisher
    assert ownership.select_rows("131016", rows, 0, {}) == []


@pytest.mark.parametrize("heading,ours,theirs", [
    ("地方公共団体名", "愛知県西尾市", "青森県鰺ヶ沢町"),
    ("所在地_市区町村", "西尾市", "鰺ヶ沢町"),
    ("所在地_都道府県", "愛知県", "青森県"),
])
def test_other_columns_choose_the_municipality_of_an_ambiguous_code(heading, ours, theirs):
    rows = [["全国地方公共団体コード", heading, "名称"],
            [AMBIGUOUS, ours, "施設A"], [AMBIGUOUS, theirs, "施設B"], [AMBIGUOUS, "", "施設C"]]
    assert ownership.select_rows("232131", rows, 0, {}) == [rows[0], rows[1]]
    assert ownership.select_rows("023213", rows, 0, {}) == [rows[0], rows[2]]
    assert ownership.select_rows("232131", rows, 0, {}, require_match=True) == [rows[0], rows[1]]


def test_a_facility_elsewhere_does_not_settle_an_ambiguous_code():
    rows = [["全国地方公共団体コード", "所在地_市区町村", "名称"],
            [AMBIGUOUS, "西尾市", "施設A"], [AMBIGUOUS, "安城市", "施設B"]]
    assert ownership.select_rows("232131", rows, 0, {}) == rows


def test_the_publishers_ambiguous_code_is_completed_in_the_table(monkeypatch):
    item = next(i for i in build_city.load_items() if i["id"] == "tourism")
    item["sources"] = [{"lg_code": "232131", "url": "https://example.jp/tourism.csv", "format": "CSV",
                        "page_url": "https://example.jp/"}]
    required = [c["name"] for c in item["columns"] if c["requirement"] == "必須" and c["name"] != item["row_name"]]
    data = (",".join(["全国地方公共団体コード", item["row_name"], *required])
            + f"\n{AMBIGUOUS},施設A{',○○市中央' * len(required)}\n").encode()
    monkeypatch.setattr(build_city.read, "download", lambda *args: data)
    _, result = build_city.judge_item({"lg_code": "232131"}, item, date.today())
    assert [r["全国地方公共団体コード"] for r in result.rows] == ["232131"]
