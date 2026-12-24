import csv

import pytest

from municipalities import registered_sites, registry

HEADER = ["lg_code", "action", "url", "new_url", "title", "reason", "checked_on"]


def write(path, *rows):
    with path.open("w", encoding="utf-8", newline="") as target:
        csv.writer(target).writerows([HEADER, *rows])
    return path


def test_corrections_change_only_the_named_sites():
    sites = [{"url": f"https://example.org/{name}", "name": name} for name in ("closed", "old", "same", "kept")]
    fixes = [
        {"action": "exclude", "url": "https://example.org/closed"},
        {"action": "move", "url": "https://example.org/old", "new_url": "https://example.org/new", "title": "new"},
        {"action": "move", "url": "https://example.org/same", "new_url": "https://example.org/new", "title": "new"},
        {"action": "unverified", "url": "https://example.org/kept"},
        {"action": "add", "url": "https://example.org/found", "title": "found"},
    ]
    corrected, changed = registered_sites._corrected(sites, fixes)
    assert [site["name"] for site in corrected] == ["new", "kept", "found"]
    assert changed == {"removed": 2, "replaced": 1, "added": 1}


@pytest.mark.parametrize("row, message", [
    (["012131", "delete", "https://example.org", "", "", "開けない", "2026-12-24"], "unknown action"),
    (["012131", "exclude", "example.org", "", "", "開けない", "2026-12-24"], "http"),
    (["012131", "move", "https://example.org", "", "新しい名前", "移転", "2026-12-24"], "http"),
    (["012131", "add", "https://example.org", "", "", "一覧に無い", "2026-12-24"], "title"),
    (["012131", "exclude", "https://example.org", "", "", "", "2026-12-24"], "reason"),
    (["012131", "exclude", "https://example.org", "", "", "開けない", ""], "date"),
])
def test_an_incomplete_correction_stops_the_build(tmp_path, row, message):
    with pytest.raises(ValueError, match=message):
        registered_sites.corrections(write(tmp_path / "corrections.csv", row))


def test_the_same_url_cannot_be_corrected_twice(tmp_path):
    row = ["012131", "exclude", "https://example.org", "", "", "開けない", "2026-12-24"]
    with pytest.raises(ValueError, match="twice"):
        registered_sites.corrections(write(tmp_path / "corrections.csv", row, row))


def test_every_correction_applies_to_a_listed_url_of_a_known_government():
    """A correction to a URL the list does not have would silently do nothing."""
    path, _ = registered_sites.latest_list()
    with path.open(encoding="utf-8-sig", newline="") as source:
        listed = {(row["団体コード"].strip(), value.strip())
                  for row in csv.DictReader(source) for value in row.values()}
    rows = registered_sites.corrections()
    assert {row["lg_code"] for row in rows} <= {name["lg_code"] for name in registry.names()}
    assert [(r["lg_code"], r["url"]) for r in rows
            if r["action"] != "add" and (r["lg_code"], r["url"]) not in listed] == []


def test_field_values_of_the_list():
    assert registered_sites._date("2025/1/3") == "2025-01-03"
    assert registered_sites._date("") is None
    assert [registered_sites._api(v) for v in ("有", "無 ", "対応予定", "－")] == ["yes", "no", "unknown", "unknown"]
    assert [registered_sites._license(v) for v in ("CC-BY ", "PDL1.0", "独自の規約", "－")] == [
        "CC-BY", "PDL1.0", "独自の規約", None]
    assert registered_sites._categories("防災、観光;人口<br>－") == ["防災", "観光", "人口"]
