from municipalities import registry
from municipalities.id_history import compare


ITEMS = {item["id"]: item for item in registry.items()}


def test_compare_reports_id_changes_and_reused_ids_without_guessing():
    item = ITEMS["aed"]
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
    item = ITEMS["aed"]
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
    item = ITEMS["aed"]
    before = [{"名称": name, "所在地_連結表記": "大通1丁目", "ID": f" ００{i} "}
              for i, name in enumerate(("個人宅", "個人宅前", "施設A"), 1)]
    after = [row | {"ID": str(i)} for i, row in enumerate(before, 1)]
    result = compare(item, tuple(before[0]), before, after)
    assert result["before_without_identity"] == result["after_without_identity"] == 2
    assert result["compared"] == result["reassigned"] == result["format_only"] == 1


def test_owner_is_not_an_identifier_when_an_address_is_missing():
    row = {"ID": "1", "名称": "見本の文化財", "所有者等": "見本太郎"}
    after = row | {"ID": "2", "所有者等": "個人"}
    result = compare(ITEMS["cultural_property"], tuple(row), [row], [after])
    assert result["before_without_identity"] == result["after_without_identity"] == 1


def facilities(numbers, url=None):
    return [{"名称": f"施設{i}", "所在地_連結表記": f"町{i}", "ID": number, "source_url": url}
            for i, number in enumerate(numbers)]


def evacuation(previous, current, after_url=None):
    item = ITEMS["evacuation_space"]
    return compare(item, ("名称", "所在地_連結表記", "ID"), previous, current, after_url=after_url)


def test_same_catalog_dated_files_separate_serial_changes_from_scheme_changes():
    folder = "https://example.org/dataset/town/resource/"
    old = folder + "a/download/123456evacuationspace201806.csv"
    new = folder + "b/download/123456_evacuation-space_202204.csv"
    previous = facilities(["1", "2", "3"], old)
    current = facilities(["0010000002", "0010000001", "0010000003"])
    report = evacuation(previous, current, new)
    assert report["after_sources"] == [new]
    assert report["reassigned"] == 3
    assert report["renumbered"] == 2
    assert report["format_only"] == report["unresolved"] == 0
    for row in current:
        row["_source_url"] = new
    reverse = evacuation(current, previous)
    assert reverse["renumbered"] == 0
    assert reverse["unresolved"] == 2


def test_serial_changes_require_a_known_series_and_multiple_unique_matches():
    url = "https://example.org/evacuation.csv"
    previous = facilities(["001", "002"], url)
    current = facilities(["002", "001"])
    assert evacuation(previous, current, url)["renumbered"] == 2
    for source in [None, "https://example.org/other.csv", "https://other.org/evacuation.csv"]:
        report = evacuation(previous, current, source)
        assert report["unresolved"] == 2
        assert report["renumbered"] == 0
    partial = [previous[0], previous[1] | {"source_url": None}]
    assert evacuation(partial, current, url)["renumbered"] == 0
    current[0]["_source_url"] = "https://example.org/other.csv"
    assert evacuation(previous, current, url)["renumbered"] == 0
    assert evacuation(previous, facilities(["001", "003"]), url)["unresolved"] == 1
    assert evacuation(previous, facilities(["002", "001", "01"]), url)["renumbered"] == 0


def test_complete_sequences_can_be_reassigned_without_overlap_between_the_matched_rows():
    url = "https://example.org/evacuation.csv"
    previous = facilities(["3", "4", "1", "2"], url)
    current = facilities(["0010000001", "0010000002"], url)
    assert evacuation(previous, current)["renumbered"] == 2


def test_serial_prefixes_and_spreadsheet_number_formats_are_not_reassignments():
    url = "https://example.org/aed.csv"
    for old, new in [
        (["043231-008-00001", "043231-008-00002"], ["0000100001", "0000100002"]),
        (["462187A80001", "462187A80002"], ["008AA0000001", "008AA0000002"]),
    ]:
        report = evacuation(facilities(old, url), facilities(new, url))
        assert report["reassigned"] == 2
        assert report["renumbered"] == report["unresolved"] == report["format_only"] == 0
    report = evacuation(facilities(["０１.０", "1,234"], url), facilities(["1", "1234"], url))
    assert report["format_only"] == 2
    assert report["renumbered"] == report["unresolved"] == 0


def test_population_date_correction_does_not_look_like_renumbering():
    item = ITEMS["population"]
    row = {item["row_name"]: "地域A", "総人口": "30", "地域コード": "02445", "調査年月日": "2026-10-01"}
    previous = [row | {"調査年月日": "2026-10-01 00:00:00"}]
    report = compare(item, tuple(row), previous, [row])
    assert report["reassigned"] == report["format_only"] == 1
    assert report["renumbered"] == report["unresolved"] == 0
    report = compare(item, tuple(row), previous, [row | {"地域コード": "02446"}])
    assert report["unresolved"] == 1
    assert report["renumbered"] == 0


def test_dropping_the_first_row_does_not_shift_the_numeric_prefix():
    url = "https://example.org/evacuation.csv"
    old = facilities(["1", "2", "3"], url)
    current = facilities(["0010000001", "0010000002", "0010000003"], url)[1:]
    result = evacuation(old, current)
    assert result["reassigned"] == 2
    assert result["renumbered"] == result["unresolved"] == 0
    swapped = [current[0] | {"ID": "0010000003"}, current[1] | {"ID": "0010000002"}]
    assert evacuation(old, swapped)["renumbered"] == 2
