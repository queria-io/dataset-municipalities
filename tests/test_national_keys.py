from copy import deepcopy
from datetime import date

from municipalities import catalog, judge, national_keys, read
from scripts import build_city


def standard_items():
    return {item["id"]: item for item in build_city.load_items() if "ods_no" in item}


def test_priority_items_keep_the_published_id_and_label_derived_keys(monkeypatch):
    for item_id in ("aed", "evacuation_space", "polling_place"):
        item = standard_items()[item_id] | {"sources": []}
        address = "連結表記" if item_id == "polling_place" else "所在地_連結表記"
        header = list(dict.fromkeys(["ID", item["row_name"], address, *item["identifiers"],
                                     *(c["name"] for c in item["columns"] if c["requirement"] == "必須")]))
        template = {col: "" for col in header} | {"全国地方公共団体コード": "252018", "所在地_全国地方公共団体コード": "252018",
                                                "緯度": "35.0", "経度": "135.9"}
        body = [
            template | {"ID": "001", item["row_name"]: "施設A", address: "大津市1"},
            template | {"ID": "002", item["row_name"]: "施設B", address: "大津市2"},
            template | {"ID": "002", item["row_name"]: "施設C", address: "大津市3"},
            template | {"ID": "", item["row_name"]: "施設D", address: "大津市4"},
        ]
        table = [header, *[[record[col] for col in header] for record in body]]
        source = catalog.Source("公開一覧", "一覧", "https://example.jp/data.csv", "CSV",
                                "2026-11-01", "https://example.jp/", "CC BY 4.0")
        monkeypatch.setattr(build_city, "find", lambda m, item: source)
        monkeypatch.setattr(read, "download", lambda url, fmt: b"")
        monkeypatch.setattr(read, "read", lambda data, fmt: read.Table(table, "utf-8"))
        today = date(2026, 12, 11)
        plain = judge.judge(item, item["columns"], build_city.load_aliases() | item.get("aliases", {}),
                            table, "252018", source.modified, today)
        _, result = build_city.judge_item({"lg_code": "252018"}, item, today)

        rows = result.rows
        assert len(rows) == len({row["national_key"] for row in rows}) == 4
        assert rows[0]["national_key"] == f"252018:{item_id}:id:001"
        assert [row["ID"] for row in rows] == ["001", "002", "002", ""]
        assert "national_key_missing_id" in rows[-1]["_fixes"]
        assert all("national_key_duplicate_id" in row["_fixes"] for row in rows[1:3])
        labels = build_city.load_labels()
        assert judge.stage(True, result.issues, labels) == judge.stage(True, plain.issues, labels) == 3


def test_all_22_items_have_keys_for_blank_and_duplicate_identity_values():
    items = standard_items()
    assert len(items) == 22
    all_keys = set()
    for item in items.values():
        columns = {col["name"] for col in item["columns"]}
        assert set(national_keys.id_fields(item)) <= columns
        assert set(national_keys.OTHER_IDENTITY_COLUMNS.get(item["id"], ())) <= columns
        rows = [{item["row_name"]: "", "_fixes": []} for _ in range(3)]
        national_keys.assign(item, "252018", rows)
        keys = {row["national_key"] for row in rows}
        assert len(keys) == 3
        assert all(key.startswith(f"252018:{item['id']}:derived:") for key in keys)
        all_keys.update(keys)
    assert len(all_keys) == 66


def test_colliding_fallbacks_have_same_keys_after_reordering():
    item = standard_items()["aed"]
    before = [
        {"名称": "AED", "所在地_連結表記": "大津市1", "設置位置": "入口", "小児対応設備の有無": "あり"},
        {"名称": "AED", "所在地_連結表記": "大津市1", "設置位置": "入口", "小児対応設備の有無": "なし"},
        {"名称": "AED", "所在地_連結表記": "大津市1", "設置位置": "事務室", "小児対応設備の有無": "あり"},
    ]
    after = deepcopy(before[::-1])
    for rows in (before, after):
        national_keys.assign(item, "252018", rows)
    assert before == after[::-1]
    assert len({row["national_key"] for row in before}) == 3


def test_single_source_id_is_kept_verbatim_in_the_key():
    item = standard_items()["aed"]
    identifiers = ["001", " 001 ", "設置:01%2F", "設置%3A01%252F", "  "]
    rows = [{"ID": identifier, "名称": f"施設{index}"} for index, identifier in enumerate(identifiers)]
    issues = national_keys.assign(item, "252018", rows)

    assert [row["ID"] for row in rows] == identifiers
    assert [row["national_key"] for row in rows[:-1]] == [
        f"252018:aed:id:{identifier}" for identifier in identifiers[:-1]
    ]
    assert rows[-1]["national_key"].startswith("252018:aed:derived:")
    assert [(issue.label, issue.count) for issue in issues] == [("national_key_missing_id", 1)]


def test_scope_and_key_namespaces_are_distinct():
    item = standard_items()["open_data_list"]
    rows = [
        {"データセット_ID": "a:", "ファイル_ID": "b"},
        {"データセット_ID": "a", "ファイル_ID": ":b"},
    ]
    national_keys.assign(item, "252018", rows)
    keys = [row["national_key"] for row in rows]
    assert keys == ["252018:open_data_list:id:a%3A:b", "252018:open_data_list:id:a:%3Ab"]
    national_keys.assign(item, "131016", rows)
    assert all(row["national_key"] not in keys for row in rows)
    untouched = [{"町字": "字A", "地番": "1"}]
    assert national_keys.assign({"id": "chiban"}, "252018", untouched) == []
    assert "national_key" not in untouched[0]


def test_matching_non_spatial_fields_use_only_accepted_coordinates_to_resolve_ties():
    item = standard_items()["polling_place"]
    base = {"名称": "投票所", "連結表記": "大津市1", "経度": "135.9", "座標参照系コード": "4326"}
    before = [base | {"緯度": "35.1234561"}, base | {"緯度": "35.1234562"}, base | {"緯度": "0"}]
    after = deepcopy(before[::-1])
    for rows in (before, after):
        national_keys.assign(item, "252018", rows)
    assert before == after[::-1]
    assert len({row["national_key"] for row in before}) == 3
    first, second, rejected = (row["national_key"].split(":") for row in before)
    assert len(first) == len(second) == len(rejected) + 1
    assert first[:-2] == second[:-2] == rejected[:-1]

    invalid = [{"緯度": "35.1", "経度": "135.9", "座標参照系コード": "6677"} for _ in range(2)]
    national_keys.assign(item, "252018", invalid)
    assert all(len(row["national_key"].split(":")) == len(rejected) for row in invalid)
