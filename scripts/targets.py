"""Add to municipalities.csv the municipalities of the catalogs in portals.csv that publish
at least one item.

    uv run python scripts/targets.py

portals.csv gives each catalog (CKAN, dataeye, SHIRASAGI or ArcGIS, municipalities/catalog.py),
and either the prefecture its organizations belong to or the lg_code of the one municipality
(or prefecture) it holds. On a prefecture's catalog, own is the start of the ids of the
prefecture's sections when their names do not say the prefecture (山梨県 ymns_). Each item is searched once in the whole catalog, and the packages found are grouped
by the organization that published them. An organization is a municipality when its id is
an lg_code (with or without the check digit), or when its name is the municipality's name
(in the prefecture, with the prefecture in front, or a name no other municipality has).
On a prefecture's catalog, only an id that is the code of a municipality of the prefecture counts.
A prefecture's bureaus (東京都福祉局) are the prefecture; its organizations are kept
separated by | (some catalogs have spaces in their names).

With --prefectures, only the prefectures are added.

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
from municipalities.registrations import read_registrations  # noqa: E402


def matcher(prefecture: str | None):
    """A function from an organization's id and name to the lg_code it stands for, or None."""
    # Every municipality, named or not: 愛知県安城市 is 安城市 even before it has a dataset name
    names = registry.names()
    # The ids of a prefecture's catalog may look like the codes of another prefecture's municipalities
    # (岐阜県 40210 is 海津市, not 八女市 402109)
    codes = {n["lg_code"] for n in names if not prefecture or n["prefecture"] == prefecture}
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


def search(portal: str, prefecture: str | None, city: str | None, items: list[dict],
           own: str = "") -> dict[str, dict]:
    """lg_code to the organization and the URL of each item's file (None when not found).
    On a prefecture's catalog, organizations whose id starts with own are the prefecture's
    sections (山梨県 ymns_), whatever their names."""
    by_name = matcher(prefecture)
    home = next((n["lg_code"] for n in registry.names() if n["name"] == prefecture), None)

    def match(organization: str, name: str) -> str | None:
        return home if own and organization.startswith(own) else by_name(organization, name)

    found: dict[str, dict] = {}
    for item in items:
        by_org: dict[str, list[catalog.Package]] = defaultdict(list)
        packages = catalog.packages(portal, "", item)
        # A municipality's own page on a shared portal links other municipalities' files too
        if city and catalog.kind(portal) == "site":
            packages = catalog.owned_by(city, packages)
        for p in packages:
            by_org[p.organization].append(p)
        for org, packages in by_org.items():
            code = city or match(org, packages[0].organization_name)
            if not code:
                continue
            entry = found.setdefault(code, {"organization": "", "found": {}})
            if not city and org not in entry["organization"].split("|"):
                entry["organization"] = "|".join(o for o in [*entry["organization"].split("|"), org] if o)
            source = catalog.choose(item, packages)
            # A document taken when there is no table does not make the municipality a target
            if source and "formats" not in item and source.format in catalog.DOCUMENT:
                source = None
            entry["found"][item["id"]] = entry["found"].get(item["id"]) or (source and source.url)
    for entry in found.values():
        for item in items:
            entry["found"].setdefault(item["id"], None)
    return found


def cache_of(portal: str) -> Path:
    url = portal.removeprefix(catalog.SITE)
    # One file per catalog; a website's open data pages each get their own
    name = urllib.parse.urlparse(url).netloc + (f"-{hashlib.sha1(url.encode()).hexdigest()[:8]}" if url != portal else "")
    return ROOT / "build/targets" / f"{name}.json"


def found(portal: str, prefecture: str | None, city: str | None, own: str, items: list[dict]) -> dict:
    """What search() finds in the catalog, kept in build/targets/<host>.json."""
    cache = cache_of(portal)
    cache.parent.mkdir(parents=True, exist_ok=True)
    if not cache.exists():
        cache.write_text(json.dumps(search(portal, prefecture, city, items, own), ensure_ascii=False, indent=1))
    return json.loads(cache.read_text())


def add(rows: list[dict]) -> int:
    """Add to municipalities.csv the rows of the codes it does not have yet; the number added."""
    targets = list(csv.DictReader(open(ROOT / "municipalities.csv")))
    # Datasets another repository builds (names_manual.csv elsewhere) are left to it
    elsewhere = {r["lg_code"] for r in csv.DictReader(open(ROOT / "names_manual.csv")) if r["elsewhere"]}
    have = {t["lg_code"] for t in read_registrations(ROOT)} | elsewhere
    # Only prefectures and municipalities with a dataset name (names.csv)
    named = {n["lg_code"] for n in registry.names() if n["dataset"]}
    added = [r for r in rows if r["lg_code"] not in have and r["lg_code"] in named]
    with open(ROOT / "municipalities.csv", "w", newline="") as f:
        w = csv.DictWriter(f, ["lg_code", "portal", "portal_organization"], lineterminator="\n")
        w.writeheader()
        w.writerows(sorted(targets + added, key=lambda t: t["lg_code"]))
    return len(added)


def rows(portal: str, seen: dict) -> list[dict]:
    """The codes with at least one item found in the catalog."""
    return [
        {"lg_code": code, "portal": portal, "portal_organization": v["organization"]}
        for code, v in sorted(seen.items())
        if any(v["found"].values())
    ]


def main(portal: str, prefecture: str | None = None, city: str | None = None, own: str = "") -> None:
    items = registry.items(catalog_only=True)
    seen = found(portal, prefecture, city, own, items)
    print(f"  {len(seen)} municipalities, {add(rows(portal, seen))} added", flush=True)
    for item in items:
        print(f"  {item['id']}", sum(1 for v in seen.values() if v["found"][item["id"]]), flush=True)


def prefectures() -> None:
    """Add each prefecture with the catalog that has the most of its items (a prefecture is
    often on its own catalog and on a regional one too)."""
    items = registry.items(catalog_only=True)
    best: dict[str, tuple[int, dict]] = {}
    # A catalog that answers only from Japan (portals.csv runner) is searched there first
    remote = {p["portal"] for p in csv.DictReader(open(ROOT / "portals.csv")) if p["runner"]}
    for portal, prefecture, city, own in portals():
        if city and not registry.is_prefecture(city):
            continue
        if portal in remote and not cache_of(portal).exists():
            print(f"{portal}\n  not searched: run on a machine in Japan", flush=True)
            continue
        try:
            seen = found(portal, prefecture, city, own, items)
        except OSError as e:
            print(f"{portal}\n  not reached: {e}", flush=True)
            continue
        for row in rows(portal, seen):
            count = sum(1 for f in seen[row["lg_code"]]["found"].values() if f)
            if registry.is_prefecture(row["lg_code"]) and count > best.get(row["lg_code"], (0, {}))[0]:
                best[row["lg_code"]] = (count, row)
    print(f"{add([row for _, row in best.values()])} prefectures added", flush=True)


def portals() -> list[tuple[str, str | None, str | None, str]]:
    """The catalogs of portals.csv, then the open data pages of catalogs.csv for the
    municipalities no catalog has the items of."""
    listed = [(p["portal"], p["prefecture"] or None, p["lg_code"] or None, p["own"])
              for p in csv.DictReader(open(ROOT / "portals.csv"))]
    sites = [(catalog.SITE + r["url"], None, r["lg_code"], "")
             for r in csv.DictReader(open(ROOT / "catalogs.csv")) if r["kind"] == "site"]
    return listed + sites


if __name__ == "__main__":
    if "--prefectures" in sys.argv:
        prefectures()
        sys.exit()
    for portal, prefecture, city, own in portals():
        if portal.startswith(catalog.SITE) and city in {t["lg_code"] for t in read_registrations(ROOT)}:
            continue
        print(portal, flush=True)
        try:
            main(portal, prefecture, city, own)
        except OSError as e:
            # One catalog that cannot be reached does not stop the others; run again later
            print(f"  not reached: {e}", flush=True)
