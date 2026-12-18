"""Latest municipality population and household snapshot at the published reference date."""

import re
import unicodedata
from calendar import monthrange
from dataclasses import dataclass, replace
from datetime import date
from urllib.parse import urlsplit

from municipalities import catalog, judge, read, site


@dataclass(frozen=True)
class Snapshot:
    reference_date: date
    source: catalog.Source


def reference_date(text: str, pattern: str, entry: dict) -> date | None:
    match = re.search(pattern, catalog.normalize(text), re.IGNORECASE)
    if match is None:
        return None
    parts = match.groupdict()
    year = int(parts["year"]) + (2018 if entry.get("reiwa") else 0)
    month = int(parts["month"])
    day = int(parts["day"]) if parts.get("day") else 1
    if entry.get("month_end"):
        day = monthrange(year, month)[1]
    return date(year, month, day)


def row_date(text: str) -> date | None:
    parts = re.findall(r"\d+", catalog.normalize(text))
    return date(*map(int, parts)) if len(parts) == 3 else None


def page_links(url: str) -> list[tuple[str, str]]:
    final, page = site.get(url, html_only=True, same_origin=True)
    if not page:
        raise ValueError(f"Could not read population listing: {url}")
    return [(link, text) for link, text in site.anchors(final, page) if site.origin(link) == site.origin(url)]


def listing_pages(entry: dict) -> list[str]:
    """The page listing the files, or the two latest yearly pages linked from it."""
    if "annual_link" not in entry:
        return [entry["page_url"]]
    years = {url: int(match["year"]) for url, title in page_links(entry["page_url"])
             if (match := re.search(entry["annual_link"], catalog.normalize(title)))}
    return sorted(years, key=years.get, reverse=True)[:2]


def website_snapshots(entry: dict) -> list[Snapshot]:
    snapshots = []
    for page in listing_pages(entry):
        for url, title in page_links(page):
            if day := reference_date(urlsplit(url).path, entry["date_pattern"], entry):
                snapshots.append(Snapshot(day, catalog.Source(
                    package_title=entry["title"], resource_name=title, url=url, format="CSV",
                    modified="", page_url=page, license=entry["license"],
                )))
    return snapshots


def catalog_snapshots(entry: dict) -> list[Snapshot]:
    item = {"keywords": [entry["keyword"]], "excludes": [],
            "shirasagi_publisher_id": entry.get("shirasagi_publisher_id", "")}
    packages = catalog.packages(entry["portal"], entry["organization"], item)
    snapshots = []
    for package in packages:
        for resource in package.resources:
            if resource.format != "CSV" or site.origin(resource.url) != site.origin(entry["portal"]):
                continue
            label = package.title if entry.get("date_from_title") else resource.name
            if day := reference_date(label, entry["date_pattern"], entry):
                snapshots.append(Snapshot(day, catalog.Source(
                    package.title, resource.name, resource.url, "CSV", resource.modified,
                    package.page_url, resource.license or package.license,
                )))
    return snapshots


def latest(entry: dict, today: date) -> Snapshot:
    candidates = catalog_snapshots(entry) if "portal" in entry else website_snapshots(entry)
    available = [snapshot for snapshot in candidates if snapshot.reference_date <= today]
    if not available:
        raise ValueError(f"No dated population CSV for {entry['lg_code']}")
    latest_date = max(snapshot.reference_date for snapshot in available)
    latest_files = {snapshot.source.url: snapshot for snapshot in available if snapshot.reference_date == latest_date}
    if len(latest_files) != 1:
        raise ValueError(f"Multiple population CSVs for {entry['lg_code']} on {latest_date}")
    selected = next(iter(latest_files.values()))
    if allowed := entry.get("catalog_licenses"):
        license_id = catalog.normalize(selected.source.license).casefold().replace("_", "-")
        if license_id not in {catalog.normalize(value).casefold().replace("_", "-") for value in allowed}:
            raise ValueError(f"Missing or unexpected population license at {selected.source.page_url}")
    return replace(selected, source=replace(selected.source, license=entry.get("license", selected.source.license)))


def snapshot_rows(entry: dict, snapshot: Snapshot, data: bytes) -> list[list[str]]:
    rows = read.read(data, "CSV").rows
    header = ["local_government_code", "reference_date", "area_name", "source_area_code",
              "population", "households", "source_license"]
    fields = entry["fields"]
    if "total_row" not in entry and "population_parts" not in entry:
        raise ValueError(f"Population entry {entry['lg_code']} has neither a total row nor population parts")
    checked = [*entry.get("population_parts", []), *([entry["row_date"]] if "row_date" in entry else [])]
    field_names = [judge.normalize(value) for value in [*fields.values(), *checked]]
    for i, row in enumerate(rows[:20]):
        columns = [judge.normalize(value) for value in row]
        if all(columns.count(name) == 1 for name in field_names):
            break
    else:
        raise ValueError(f"Population CSV header changed: {snapshot.source.url}")
    if pattern := entry.get("body_date_pattern"):
        preamble = " ".join(cell for row in rows[:i] for cell in row)
        body_entry = entry | {"reiwa": entry.get("body_reiwa", entry.get("reiwa"))}
        if reference_date(preamble, pattern, body_entry) != snapshot.reference_date:
            raise ValueError(f"Population CSV reference date differs from listing: {snapshot.source.url}")

    index = {key: columns.index(judge.normalize(name)) for key, name in fields.items()}
    parts = [columns.index(judge.normalize(name)) for name in entry.get("population_parts", [])]
    date_column = columns.index(judge.normalize(entry["row_date"])) if "row_date" in entry else None
    details = []
    codes = set()
    totals = []
    for row in rows[i + 1:]:
        if not any(cell.strip() for cell in row):
            continue
        if len(row) <= max([*index.values(), *parts, date_column or 0]):
            raise ValueError(f"Short population CSV row: {snapshot.source.url}")
        name = row[index["area_name"]].strip()
        key_name = judge.normalize(name)
        counts = [row[index[key]].strip().replace(",", "") for key in ("population", "households")]
        if "total_row" in entry and re.fullmatch(entry["total_row"], key_name) and all(counts):
            totals.append(counts)
            continue
        if not name:
            if not any(counts):
                continue
            raise ValueError(f"Population CSV row has no area name: {snapshot.source.url}")
        area_code = row[index["source_area_code"]].strip() if "source_area_code" in index else ""
        if re.fullmatch(entry.get("skip_rows", r"(?!)"), key_name):
            continue
        if not all(re.fullmatch(r"[0-9]+", value) for value in counts):
            raise ValueError(f"Population CSV has a missing or invalid count for {name}: {snapshot.source.url}")
        part_counts = [row[column].strip().replace(",", "") for column in parts]
        if parts and (not all(re.fullmatch(r"[0-9]+", value) for value in part_counts)
                      or sum(map(int, part_counts)) != int(counts[0])):
            raise ValueError(f"Population of {name} differs from the sum of its parts: {snapshot.source.url}")
        if date_column is not None and row_date(row[date_column]) != snapshot.reference_date:
            raise ValueError(f"Population CSV row date differs from listing for {name}: {snapshot.source.url}")
        if any(unicodedata.category(character) == "Co" for character in name):
            replacement = entry.get("area_names", {}).get(area_code)
            if replacement is None:
                raise ValueError(f"Unmapped private-use characters in area {area_code}: {snapshot.source.url}")
            name = replacement
        key = area_code or judge.normalize(name)
        if key in codes or ("source_area_code" in index and not area_code):
            raise ValueError(f"Population CSV has a missing or repeated area key for {name}: {snapshot.source.url}")
        codes.add(key)
        details.append([entry["lg_code"], snapshot.reference_date.isoformat(), name, area_code,
                        *counts, snapshot.source.license])
    if not details:
        raise ValueError(f"Population CSV has no district rows: {snapshot.source.url}")
    if "total_row" not in entry:
        return [header, *details]
    sums = [sum(int(row[column]) for row in details) for column in (4, 5)]
    if len(totals) != 1 or [str(value) for value in sums] != totals[0]:
        raise ValueError(f"District counts do not reconcile to the published total: {snapshot.source.url}")
    return [header, *details]


def build(entry: dict, item: dict, today: date) -> tuple[catalog.Source, judge.Result]:
    selected = latest(entry, today)
    data = site.get_bytes(selected.source.url, same_origin=True)
    rows = snapshot_rows(entry, selected, data)
    result = judge.judge(item, item["columns"], {}, rows, entry["lg_code"], selected.source.modified, today)
    if len(result.rows) != len(rows) - 1:
        raise ValueError(f"Population validation did not retain every row: {selected.source.url}")
    return selected.source, result
