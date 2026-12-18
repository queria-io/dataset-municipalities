import re

import yaml

from municipalities import status

EFFECTS = {
    "not_vector": "document",
    "missing_column": "different",
    "renamed_column": "aligned",
    "unreachable": "unread",
    "empty_code": "flag",
    "stale": "flag",
    "national_key_derived": "none",
}
FOUND = {"found": True, "searched": True, "measured": False, "listed": False, "has_definition": True}
MISSING = {"found": False, "searched": False, "measured": False, "listed": False, "has_definition": True}


def test_every_label_has_an_effect():
    labels = yaml.safe_load((status.ROOT / "labels.yml").read_text())
    effects = {"document", "different", "aligned", "unread", "flag", "none"}
    assert {label["effect"] for label in labels} <= effects
    assert all("effect" in label for label in labels)


def test_definitions_are_in_order():
    codes = [d["code"] for d in status.definitions()]
    assert codes == ["unchecked", "not_found", "listed", "document", "malformed", "different", "aligned",
                     "conforming"]


def test_not_looked_at_is_unchecked():
    assert status.derive([], EFFECTS, **MISSING) == ("unchecked", [])


def test_looked_at_and_absent_is_not_found():
    assert status.derive([], EFFECTS, **MISSING | {"searched": True}) == ("not_found", [])
    assert status.derive([], EFFECTS, **MISSING | {"measured": True}) == ("not_found", [])


def test_title_in_catalog_is_listed():
    assert status.derive([], EFFECTS, **MISSING | {"measured": True, "listed": True}) == ("listed", [])


def test_file_not_read_is_listed_with_the_reason():
    assert status.derive(["unreachable"], EFFECTS, **FOUND) == ("listed", ["unreachable"])


def test_document():
    assert status.derive(["not_vector"], EFFECTS, **FOUND) == ("document", [])


def test_missing_required_column_is_different():
    assert status.derive(["missing_column", "renamed_column"], EFFECTS, **FOUND) == ("different", [])


def test_differences_queria_aligns():
    assert status.derive(["renamed_column"], EFFECTS, **FOUND) == ("aligned", [])


def test_no_difference_is_conforming():
    assert status.derive([], EFFECTS, **FOUND) == ("conforming", [])


def test_item_without_specification_is_at_most_aligned():
    assert status.derive([], EFFECTS, **FOUND | {"has_definition": False}) == ("aligned", [])


def test_marks_do_not_change_the_status():
    labels = ["empty_code", "stale", "national_key_derived"]
    assert status.derive(labels, EFFECTS, **FOUND) == ("conforming", ["empty_code", "stale"])


def test_rows_cover_every_entity_and_item():
    items = [{"id": "aed", "ods_no": 8}, {"id": "chiban"}]
    out = status.rows(
        ["011002", "012025", "013030"], items, EFFECTS,
        checks={("011002", "aed"): True, ("011002", "chiban"): False},
        issues={("011002", "aed"): {"renamed_column", "stale"}},
        searched={("011002", "aed"), ("011002", "chiban")},
        discovery={"012025": {8}},
    )
    assert out == [
        ("011002", "aed", "aligned", ["stale"]),
        ("011002", "chiban", "not_found", []),
        ("012025", "aed", "listed", []),
        ("012025", "chiban", "unchecked", []),
        ("013030", "aed", "unchecked", []),
        ("013030", "chiban", "unchecked", []),
    ]


def test_every_label_that_shows_has_a_fix():
    labels = yaml.safe_load((status.ROOT / "labels.yml").read_text())
    for label in labels:
        if label["effect"] != "none":
            assert label.get("fix"), label["code"]
            # Only the column name is in the issues table, so only it can be filled in
            assert set(re.findall(r"\{(\w+)\}", label["fix"])) <= {"column"}, label["code"]


def test_fatal_readability_is_malformed():
    assert status.derive({"renamed_column"}, EFFECTS, **FOUND, malformed=True)[0] == "malformed"
    assert status.derive(set(), EFFECTS, **FOUND, malformed=True)[0] == "malformed"


def test_document_stays_document_when_malformed():
    assert status.derive({"not_vector"}, EFFECTS, **FOUND, malformed=True)[0] == "document"
