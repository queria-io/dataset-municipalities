"""The status of each municipality and item, as statuses.yml defines it.

A status is derived from facts recorded elsewhere: the labels a municipality's file got when it was
judged against the specification (checks in the municipality's dataset), and the catalog survey that
matched dataset titles to items (catalog_item_discovery). Nothing is read again here, so changing how
a status is derived only needs open_data_coverage to be built again.
"""

import csv
from collections.abc import Iterable
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
# Labels that put the file at a conformance, the first that applies wins
CONFORMANCE = (("different", "different"), ("aligned", "aligned"))
# Labels shown as marks next to the status
MARKS = {"unread", "flag"}


def definitions() -> list[dict]:
    return yaml.safe_load((ROOT / "statuses.yml").read_text())


def derive(labels: Iterable[str], effects: dict[str, str], *, found: bool, searched: bool,
           measured: bool, listed: bool, has_definition: bool,
           malformed: bool = False) -> tuple[str, str | None, list[str]]:
    """The status, the conformance and the labels shown as marks, for one municipality and item.

    The status answers how the data is published and whether a machine can read it. The conformance
    answers how far a table follows the item's standard; it is None when there is no table to compare.

    found: the municipality's dataset judged a file for the item
    searched: the municipality's dataset looked for the item (in its catalog or the sources items.yml lists)
    measured: the catalog survey read every catalog of the municipality, and the survey covers the item
    listed: the catalog survey found a dataset title matching the item
    has_definition: the item has a specification
    malformed: harunobu scored the file 0 at level 1, because it broke a fatal rule
    """
    labels = set(labels)
    kinds = {effects[label] for label in labels}
    marks = sorted(label for label in labels if effects[label] in MARKS)
    if not found or "unread" in kinds:
        if found or listed:
            return "listed", None, marks
        return ("not_found" if searched or measured else "unchecked"), None, marks
    if "document" in kinds:
        return "document", None, marks
    if has_definition:
        conformance = next((c for effect, c in CONFORMANCE if effect in kinds), "conforming")
    else:
        conformance = "no_standard"
    return ("malformed" if malformed else "table"), conformance, marks


def website_survey() -> dict[tuple[str, str], str]:
    """Dated findings for specific items. Never extend an absence to future items."""
    findings = {}
    with (ROOT / "coverage/reference/website-survey.csv").open(encoding="utf-8", newline="") as source:
        for row in csv.DictReader(source):
            for item in row["items"].split():
                key = (row["lg_code"], item)
                if key in findings or row["status"] not in {"listed", "document", "not_found"}:
                    raise ValueError(f"Invalid website survey entry: {key}")
                findings[key] = row["status"]
    return findings


def rows(entities: list[str], items: list[dict], effects: dict[str, str], *,
         checks: dict[tuple[str, str], bool], issues: dict[tuple[str, str], set[str]],
         searched: set[tuple[str, str]], discovery: dict[str, set[int]],
         websites: dict[tuple[str, str], str] | None = None,
         malformed: frozenset[tuple[str, str]] = frozenset()) -> list[tuple[str, str, str, str | None, list[str]]]:
    """(local_government_code, item, status, conformance, marks) for every entity and item.

    checks: (code, item) -> whether a file was found, for the pairs a municipality's dataset judged
    issues: (code, item) -> the labels of the file
    searched: the pairs a municipality's dataset looked for
    discovery: code -> the item numbers whose titles matched, for the municipalities the survey measured
    malformed: the pairs whose file harunobu scored 0 at level 1
    """
    out = []
    for code in entities:
        numbers = discovery.get(code)
        for item in items:
            key = (code, item["id"])
            # The survey matches titles to the 31 numbered items only
            surveyed = numbers is not None and "ods_no" in item
            status, conformance, marks = derive(
                issues.get(key, set()), effects,
                found=checks.get(key, False),
                searched=key in searched,
                measured=surveyed,
                listed=surveyed and item["ods_no"] in numbers,
                has_definition="ods_no" in item,
                malformed=key in malformed,
            )
            if status == "unchecked" and websites:
                status = websites.get(key, status)
            out.append((code, item["id"], status, conformance, marks))
    return out
