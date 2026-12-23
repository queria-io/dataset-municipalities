from municipalities import registry
from municipalities.id_history import compare


def test_compare_reports_id_changes_and_reused_ids_without_guessing():
    item = next(item for item in registry.items() if item["id"] == "aed")
    columns = ("ID", "名称", "所在地_連結表記", "設置位置")

    def location(identifier, name, address="大通1丁目"):
        return dict(zip(columns, (identifier, name, address, "入口")))

    before = [
        location("001", "施設A"),
        location("002", "施設B"),
        location("003", "施設C"),
        location("004", "施設D"),
        location("004", "施設E"),
        location("005", "施設F"),
        location("006", "施設F"),
        location("007", "施設G"),
        {"ID": "008", "名称": "施設H"},
    ]
    after = [
        location("002", "施設A"),
        location("001", "施設B"),
        location("003", "施設C"),
        location("009", "施設D"),
        location(None, "施設E"),
        location("005", "施設F"),
        location("010", "施設I"),
        {"ID": "011", "名称": "施設H"},
    ]
    result = compare(item, columns, before, after)
    assert result["compared"] == 3
    assert result["unchanged"] == 1
    assert result["changes"] == [
        {"before_id": ("001",), "after_id": ("002",)},
        {"before_id": ("002",), "after_id": ("001",)},
    ]
    assert result["reassigned"] == 2
    assert result["format_only"] == 0
    assert result["duplicate_id"] == 1
    assert result["missing_id"] == 1
    assert result["ambiguous_matches"] == 1
    assert result["before_unmatched_rows"] == result["after_unmatched_rows"] == 1
    assert result["before_without_identity"] == result["after_without_identity"] == 1


def test_compare_uses_the_exact_source_id_with_whitespace_only_treated_as_empty():
    item = next(item for item in registry.items() if item["id"] == "aed")
    rows = [
        {"名称": "施設A", "所在地_連結表記": "大通1丁目"},
        {"名称": "施設B", "所在地_連結表記": "大通2丁目"},
    ]
    before = [rows[0] | {"ID": " 001 "}, rows[1] | {"ID": "   "}]
    after = [rows[0] | {"ID": "001"}, rows[1] | {"ID": "002"}]

    result = compare(item, ("ID", "名称", "所在地_連結表記"), before, after)

    assert result["format_only"] == 1
    assert result["changes"] == [{"before_id": (" 001 ",), "after_id": ("001",)}]
    assert result["missing_id"] == 1


def test_compare_omits_hidden_names_and_counts_only_format_differences():
    item = next(item for item in registry.items() if item["id"] == "aed")
    before = [{"名称": name, "所在地_連結表記": "大通1丁目", "ID": f" ００{i} "}
              for i, name in enumerate(("個人宅", "個人宅前", "施設A"), 1)]
    after = [row | {"ID": str(i)} for i, row in enumerate(before, 1)]
    result = compare(item, tuple(before[0]), before, after)
    assert result["before_without_identity"] == result["after_without_identity"] == 2
    assert result["compared"] == result["reassigned"] == result["format_only"] == 1
