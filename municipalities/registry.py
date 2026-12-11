"""The municipalities and prefectures and their dataset names.

names.csv: every prefecture and municipality and the name of its Queria dataset (scripts/names.py)
municipalities.csv: the municipalities built, and the catalog that holds their files
"""

import csv
from pathlib import Path

import yaml

from municipalities import gsi_evacuation
from municipalities.registrations import read_registrations

ROOT = Path(__file__).resolve().parent.parent


def _read(name: str) -> list[dict]:
    with open(ROOT / name, encoding="utf-8") as f:
        return list(csv.DictReader(f))


def items(*, catalog_only: bool = False) -> list[dict]:
    """Items discovered from catalogs or built from designated city models."""
    items = yaml.safe_load((ROOT / "items/items.yml").read_text())
    return [
        gsi_evacuation.with_sources(item, ROOT / "items/gsi_evacuation") if item["id"] == "evacuation_space" else item
        for item in items if not catalog_only or "city_codes" not in item
    ]


def applies(item: dict, lg_code: str) -> bool:
    """Items restricted to listed sources are only built by those municipalities."""
    return not item.get("sources_only") or any(
        source["lg_code"] == lg_code for source in item.get("sources", [])
    )


def table(item: dict) -> str:
    """The item's table name in the ods schema: the item id, unless items.yml names it."""
    return item.get("table", item["id"])


def is_prefecture(lg_code: str) -> bool:
    """A prefecture's lg_code has 000 after the prefecture's two digits (130001)."""
    return lg_code[2:5] == "000"


def directory(m: dict) -> str:
    """Where the dataset's directory is: prefectures/<dataset> or cities/<dataset>."""
    return "prefectures" if is_prefecture(m["lg_code"]) else "cities"


def names() -> list[dict]:
    return _read("names.csv")


def listed() -> list[dict]:
    """Municipalities that an item lists in items.yml, independently of catalog search.
    They are built with no catalog. Those another repository
    builds (names_manual.csv elsewhere) are left to it."""
    elsewhere = {r["lg_code"] for r in _read("names_manual.csv") if r["elsewhere"]}
    all_items = items()
    codes = {s["lg_code"] for item in all_items for s in item.get("sources", [])}
    codes.update(code for item in all_items for code in item.get("city_codes", []))
    codes -= elsewhere
    return [{"lg_code": c, "portal": "", "portal_organization": ""} for c in sorted(codes)]


def targets() -> list[dict]:
    """The municipalities built, with lg_code, name, prefecture, dataset, portal and portal_organization."""
    by_code = {n["lg_code"]: n for n in names()}
    found = read_registrations(ROOT)
    have = {t["lg_code"] for t in found}
    extra = [t for t in listed() if t["lg_code"] not in have and by_code.get(t["lg_code"], {}).get("dataset")]
    return sorted((by_code[t["lg_code"]] | t for t in found + extra), key=lambda t: t["lg_code"])
