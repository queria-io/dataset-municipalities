"""Add to municipalities.csv the municipalities of the catalogs in portals.csv that publish
at least one item.

    uv run python scripts/targets.py

portals.csv gives each catalog (CKAN, dataeye, SHIRASAGI or ArcGIS, municipalities/catalog.py),
and either the prefecture its organizations belong to or the lg_code of the one municipality
it holds. Each item is searched once in the whole catalog, and the packages found are grouped
by the organization that published them. An organization is a municipality when its id is
an lg_code (with or without the check digit), or when its name is the municipality's name
(in the prefecture, with the prefecture in front, or a name no other municipality has).
A prefecture's bureaus (東京都福祉局) are the prefecture; its organizations are kept
separated by | (some catalogs have spaces in their names).

What was found is kept in build/targets/<host>.json; delete it to search the catalog again.
"""

import csv
import hashlib
import json
import re
import sys
import urllib.parse
from collections import Counter, defaultdict
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from municipalities import catalog, judge, registry  # noqa: E402


def matcher(prefecture: str | None):
    """A function from an organization's id and name to the lg_code it stands for, or None."""
    names = [n for n in registry.names() if n["dataset"]]
    codes = {n["lg_code"] for n in names}
    in_pref = {n["name"]: n["lg_code"] for n in names if n["prefecture"] == prefecture}
    full = {n["prefecture"] + n["name"]: n["lg_code"] for n in names}
    once = Counter(n["name"] for n in names)
    unique = {n["name"]: n["lg_code"] for n in names if once[n["name"]] == 1}

    def match(organization: str, name: str) -> str | None:
        if organization in codes:
            return organization
        if re.fullmatch(r"\d{5}", organization) and judge.check_digit(organization) in codes:
            return judge.check_digit(organization)
        name = catalog.normalize(name).strip()
        bare = re.sub(r"^.{1,4}郡", "", name.split("/")[-1])
        if name in full or bare in in_pref:
            return full.get(name) or in_pref[bare]
        # A longer name such as 相生市 ArcGIS Online: the municipality's name inside it,
        # with its prefecture, or one that no other municipality shares
        inside = {code for n, code in full.items() if n in name} or {
            code for n, code in unique.items() if n in name
        }
        return inside.pop() if len(inside) == 1 else None

    return match


def search(portal: str, prefecture: str | None, city: str | None, items: list[dict]) -> dict[str, dict]:
    """lg_code to the organization and the URL of each item's file (None when not found)."""
    match = matcher(prefecture)
    found: dict[str, dict] = {}
    for item in items:
        by_org: dict[str, list[catalog.Package]] = defaultdict(list)
        for p in catalog.packages(portal, "", item):
            by_org[p.organization].append(p)
        for org, packages in by_org.items():
            code = city or match(org, packages[0].organization_name)
            if not code:
                continue
            entry = found.setdefault(code, {"organization": "", "found": {}})
            if not city and org not in entry["organization"].split("|"):
                entry["organization"] = "|".join(o for o in [*entry["organization"].split("|"), org] if o)
            source = catalog.choose(item, packages)
            entry["found"][item["id"]] = entry["found"].get(item["id"]) or (source and source.url)
    for entry in found.values():
        for item in items:
            entry["found"].setdefault(item["id"], None)
    return found


def main(portal: str, prefecture: str | None = None, city: str | None = None) -> None:
    items = yaml.safe_load((ROOT / "items/items.yml").read_text())
    url = portal.removeprefix(catalog.SITE)
    # One file per catalog; a website's open data pages each get their own
    name = urllib.parse.urlparse(url).netloc + (f"-{hashlib.sha1(url.encode()).hexdigest()[:8]}" if url != portal else "")
    cache = ROOT / "build/targets" / f"{name}.json"
    cache.parent.mkdir(parents=True, exist_ok=True)
    if cache.exists():
        seen = json.loads(cache.read_text())
    else:
        seen = search(portal, prefecture, city, items)
        cache.write_text(json.dumps(seen, ensure_ascii=False, indent=1))
    targets = list(csv.DictReader(open(ROOT / "municipalities.csv")))
    # Datasets another repository builds (names_manual.csv elsewhere) are left to it
    elsewhere = {r["lg_code"] for r in csv.DictReader(open(ROOT / "names_manual.csv")) if r["elsewhere"]}
    have = {t["lg_code"] for t in targets} | elsewhere
    # Only prefectures and municipalities with a dataset name (names.csv)
    named = {n["lg_code"] for n in registry.names() if n["dataset"]}
    added = [
        {"lg_code": code, "portal": portal, "portal_organization": v["organization"]}
        for code, v in sorted(seen.items())
        if code not in have and code in named and any(v["found"].values())
    ]
    with open(ROOT / "municipalities.csv", "w", newline="") as f:
        w = csv.DictWriter(f, ["lg_code", "portal", "portal_organization"], lineterminator="\n")
        w.writeheader()
        w.writerows(sorted(targets + added, key=lambda t: t["lg_code"]))
    print(f"  {len(seen)} municipalities, {len(added)} added", flush=True)
    for item in items:
        print(f"  {item['id']}", sum(1 for v in seen.values() if v["found"][item["id"]]), flush=True)


def portals() -> list[tuple[str, str | None, str | None]]:
    """The catalogs of portals.csv, then the open data pages of catalogs.csv for the
    municipalities no catalog has the items of."""
    listed = [(p["portal"], p["prefecture"] or None, p["lg_code"] or None)
              for p in csv.DictReader(open(ROOT / "portals.csv"))]
    sites = [(catalog.SITE + r["url"], None, r["lg_code"])
             for r in csv.DictReader(open(ROOT / "catalogs.csv")) if r["kind"] == "site"]
    return listed + sites


if __name__ == "__main__":
    for portal, prefecture, city in portals():
        if portal.startswith(catalog.SITE) and city in {t["lg_code"] for t in csv.DictReader(open(ROOT / "municipalities.csv"))}:
            continue
        print(portal, flush=True)
        try:
            main(portal, prefecture, city)
        except OSError as e:
            # One catalog that cannot be reached does not stop the others; run again later
            print(f"  not reached: {e}", flush=True)
