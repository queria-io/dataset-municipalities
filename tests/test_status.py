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
    "private_home": "none",
}
FOUND = {"found": True, "searched": True, "measured": False, "listed": False, "has_definition": True}
MISSING = {"found": False, "searched": False, "measured": False, "listed": False, "has_definition": True}


def test_every_label_has_an_effect():
    labels = yaml.safe_load((status.ROOT / "labels.yml").read_text())
    effects = {"document", "different", "aligned", "unread", "flag", "none"}
    assert {label["effect"] for label in labels} <= effects
    assert all("effect" in label for label in labels)


def test_definitions_are_in_order():
    codes = [(d["axis"], d["code"]) for d in status.definitions()]
    assert codes == [
        ("readability", "unchecked"), ("readability", "not_found"), ("readability", "listed"),
        ("readability", "document"), ("readability", "malformed"), ("readability", "table"),
        ("standard", "no_standard"), ("standard", "different"), ("standard", "aligned"),
        ("standard", "conforming"),
    ]


def test_not_looked_at_is_unchecked():
    assert status.derive([], EFFECTS, **MISSING) == ("unchecked", None, [])


def test_looked_at_and_absent_is_not_found():
    assert status.derive([], EFFECTS, **MISSING | {"searched": True}) == ("not_found", None, [])
    assert status.derive([], EFFECTS, **MISSING | {"measured": True}) == ("not_found", None, [])


def test_title_in_catalog_is_listed():
    assert status.derive([], EFFECTS, **MISSING | {"measured": True, "listed": True}) == ("listed", None, [])


def test_file_not_read_is_listed_with_the_reason():
    assert status.derive(["unreachable"], EFFECTS, **FOUND) == ("listed", None, ["unreachable"])


def test_document_has_no_conformance():
    assert status.derive(["not_vector"], EFFECTS, **FOUND) == ("document", None, [])
    assert status.derive(["not_vector"], EFFECTS, **FOUND, malformed=True) == ("document", None, [])


def test_missing_required_column_is_different():
    assert status.derive(["missing_column", "renamed_column"], EFFECTS, **FOUND) == ("table", "different", [])


def test_differences_queria_aligns():
    assert status.derive(["renamed_column"], EFFECTS, **FOUND) == ("table", "aligned", [])


def test_no_difference_is_conforming():
    assert status.derive([], EFFECTS, **FOUND) == ("table", "conforming", [])


def test_item_without_specification_has_no_standard():
    assert status.derive([], EFFECTS, **FOUND | {"has_definition": False}) == ("table", "no_standard", [])


def test_malformed_keeps_its_conformance():
    assert status.derive(["renamed_column"], EFFECTS, **FOUND, malformed=True) == ("malformed", "aligned", [])


def test_marks_do_not_change_the_status():
    labels = ["empty_code", "stale", "national_key_derived"]
    assert status.derive(labels, EFFECTS, **FOUND) == ("table", "conforming", ["empty_code", "stale"])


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
        ("011002", "aed", "table", "aligned", ["stale"]),
        ("011002", "chiban", "not_found", None, []),
        ("012025", "aed", "listed", None, []),
        ("012025", "chiban", "unchecked", None, []),
        ("013030", "aed", "unchecked", None, []),
        ("013030", "chiban", "unchecked", None, []),
    ]


def test_every_label_that_shows_has_a_fix():
    labels = yaml.safe_load((status.ROOT / "labels.yml").read_text())
    for label in labels:
        if label["effect"] != "none":
            assert label.get("fix"), label["code"]
            # Only the column name is in the issues table, so only it can be filled in
            assert set(re.findall(r"\{(\w+)\}", label["fix"])) <= {"column"}, label["code"]



def test_website_survey_only_fills_unchecked_pairs():
    items = [{"id": k, "ods_no": n} for n, k in enumerate(("aed", "hospital", "other", "new"), 1)]
    result = status.rows(
        ["A", "B"], items, EFFECTS, checks={("A", "aed"): True}, issues={}, searched=set(),
        discovery={"B": {1}},
        websites={("A", "aed"): "not_found", ("A", "hospital"): "document",
                  ("A", "other"): "listed", ("B", "aed"): "not_found"},
    )
    assert [row[2] for row in result] == [
        "table", "document", "listed", "unchecked", "listed", "not_found", "not_found", "not_found",
    ]


def test_site_search_only_covers_recorded_pairs():
    import csv
    from datetime import date

    from municipalities import registry

    with (status.ROOT / "coverage/reference/site_search.csv").open(encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    pairs = {(r["lg_code"], r["item"]) for r in rows}
    assert len(pairs) == len(rows)
    codes = {r["lg_code"] for r in registry.names()}
    items = {i["id"] for i in registry.items(catalog_only=True)}
    for r in rows:
        assert r["lg_code"] in codes and r["item"] in items
        assert r["page_url"].startswith("https://")
        date.fromisoformat(r["checked_on"])
    assert status.derive([], EFFECTS, **MISSING | {"searched": True, "listed": True})[0] == "listed"
