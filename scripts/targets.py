"""Add to municipalities.csv the municipalities of the CKAN catalogs in portals.csv that publish
at least one item.

    uv run python scripts/targets.py

portals.csv gives each catalog, and either the prefecture its organizations belong to
(organizations are matched by title) or the lg_code of the one municipality it holds.

Each organization of the catalog named by a 6-digit lg_code is searched for every item
(municipalities/catalog.py). What was found is kept in build/targets/<host>.json, so a run
that stops can start again where it left off. The search is sequential and slow on purpose:
the catalog refuses clients that send many requests at once.
"""

import csv
import json
import re
import sys
import time
import urllib.parse
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from municipalities import catalog, judge, registry  # noqa: E402

PAUSE = 1.0


def _organizations(portal: str) -> list[dict]:
    """The organizations with their titles. Some catalogs return fewer than the limit per page,
    so page until one is empty."""
    out: list[dict] = []
    while True:
        q = urllib.parse.urlencode({"all_fields": "true", "limit": 100, "offset": len(out)})
        result = catalog._get(f"{portal}/api/3/action/organization_list?{q}")["result"]
        if not result:
            return out
        out += result
        time.sleep(PAUSE)


def organizations(portal: str, prefecture: str | None) -> dict[str, str]:
    """lg_code to the organization's name. Organizations are named by lg_code (with or without
    the check digit), or else matched by title: the municipality's name in the prefecture,
    or the prefecture and the municipality's name (愛知県安城市)."""
    names = [n for n in registry.names() if n["dataset"]]
    codes = {n["lg_code"] for n in names}

    def by_code(name: str) -> str | None:
        if name in codes:
            return name
        if re.fullmatch(r"\d{5}", name) and judge.check_digit(name) in codes:
            return judge.check_digit(name)
        return None

    plain = catalog._get(f"{portal}/api/3/action/organization_list")["result"]
    out = {code: name for name in plain if (code := by_code(name))}
    if len(out) == len(plain):
        return out
    # Titles are read only when some names are not codes; listing them costs many requests
    by_title = {n["name"]: n["lg_code"] for n in names if n["prefecture"] == prefecture}
    by_full_title = {n["prefecture"] + n["name"]: n["lg_code"] for n in names}
    for o in _organizations(portal):
        if by_code(o["name"]):
            continue
        title = o.get("title") or ""
        code = by_full_title.get(title) or by_title.get(re.sub(r"^.{1,4}郡", "", title))
        if code:
            out[code] = o["name"]
    return out


def found(portal: str, organization: str, items: list[dict]) -> dict[str, str | None]:
    out = {}
    for item in items:
        source = catalog.find(portal, organization, item)
        out[item["id"]] = source and source.url
        time.sleep(PAUSE)
    return out


def main(portal: str, prefecture: str | None = None, city: str | None = None) -> None:
    items = yaml.safe_load((ROOT / "items/items.yml").read_text())
    orgs = {city: ""} if city else organizations(portal, prefecture)
    cache = ROOT / "build/targets" / f"{urllib.parse.urlparse(portal).netloc}.json"
    cache.parent.mkdir(parents=True, exist_ok=True)
    seen = json.loads(cache.read_text()) if cache.exists() else {}
    for code, org in orgs.items():
        if code in seen:
            continue
        seen[code] = {"organization": org, "found": found(portal, org, items)}
        cache.write_text(json.dumps(seen, ensure_ascii=False, indent=1))
    targets = list(csv.DictReader(open(ROOT / "municipalities.csv")))
    have = {t["lg_code"] for t in targets}
    added = [{"lg_code": code, "portal": portal, "portal_organization": v["organization"]}
             for code, v in sorted(seen.items())
             if code not in have and any(v["found"].values())]
    with open(ROOT / "municipalities.csv", "w", newline="") as f:
        w = csv.DictWriter(f, ["lg_code", "portal", "portal_organization"], lineterminator="\n")
        w.writeheader()
        w.writerows(sorted(targets + added, key=lambda t: t["lg_code"]))
    print(f"{len(orgs)} organizations, {len(added)} added")
    for item in items:
        print(item["id"], sum(1 for v in seen.values() if v["found"][item["id"]]))


if __name__ == "__main__":
    for p in csv.DictReader(open(ROOT / "portals.csv")):
        print(p["portal"])
        main(p["portal"], p["prefecture"] or None, p["lg_code"] or None)
