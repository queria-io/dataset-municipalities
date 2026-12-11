from municipalities import registry
from scripts.check_id_reassignments import compare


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
    assert result["duplicate_id"] == 1
    assert result["missing_id"] == 1
    assert result["ambiguous_matches"] == 1
    assert result["before_unmatched_rows"] == result["after_unmatched_rows"] == 1
    assert result["before_without_identity"] == result["after_without_identity"] == 1
