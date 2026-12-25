"""Latest municipality population and household snapshot at the published reference date."""

import re
import unicodedata
from calendar import monthrange
from dataclasses import dataclass, replace
from datetime import date
from urllib.parse import urlsplit

from municipalities import catalog, judge, observations, ownership, read, site


@dataclass(frozen=True)
class Snapshot:
    reference_date: date
    source: catalog.Source


def reference_date(text: str, pattern: str, entry: dict) -> date | None:
    match = re.search(pattern, catalog.normalize(text), re.IGNORECASE)
    if match is None:
        return None
    parts = match.groupdict()
    year = int(parts["year"]) + (2018 if entry.get("reiwa") else entry.get("year_offset", 0))
    month = int(parts.get("month") or 1)
    day = int(parts["day"]) if parts.get("day") else 1
    if entry.get("month_end"):
        day = monthrange(year, month)[1]
    return date(year, month, day)


def row_date(text: str, month_end: bool = False) -> date | None:
    parts = [int(part) for part in re.findall(r"\d+", catalog.normalize(text))]
    if len(parts) == 1 and len(str(parts[0])) in (6, 8):
        digits = str(parts[0])
        parts = [int(digits[:4]), int(digits[4:6]), *([int(digits[6:])] if len(digits) == 8 else [])]
    if len(parts) == 2:
        parts.append(monthrange(*parts)[1] if month_end else 1)
    return date(*parts[:3]) if len(parts) >= 3 else None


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
            if "file_link" in entry and re.search(entry["file_link"], urlsplit(url).path):
                snapshots.append(Snapshot(date.min, catalog.Source(
                    package_title=entry["title"], resource_name=title, url=url, format=entry.get("format", "CSV"),
                    modified="", page_url=page, license=entry["license"],
                )))
            elif "file_link" not in entry and (day := reference_date(
                    title if entry.get("date_from_title") else urlsplit(url).path, entry["date_pattern"], entry)):
                snapshots.append(Snapshot(day, catalog.Source(
                    package_title=entry["title"], resource_name=title, url=url, format=entry.get("format", "CSV"),
                    modified="", page_url=page, license=entry["license"],
                )))
    return snapshots[-1:] if entry.get("last_link") else snapshots


def catalog_snapshots(entry: dict) -> list[Snapshot]:
    item = {"keywords": [entry["keyword"]], "excludes": [],
            "shirasagi_publisher_id": entry.get("shirasagi_publisher_id", "")}
    packages = catalog.packages(entry["portal"], entry["organization"], item)
    snapshots = []
    for package in catalog.owned_by(entry["lg_code"], packages):
        for resource in package.resources:
            if resource.format not in entry.get("resource_formats", ["CSV"]) or site.origin(resource.url) != site.origin(entry["portal"]):
                continue
            label = package.title if entry.get("date_from_title") else resource.name
            if day := reference_date(label, entry["date_pattern"], entry):
                snapshots.append(Snapshot(day, catalog.Source(
                    package.title, resource.name, resource.url, resource.format, resource.modified,
                    package.page_url, resource.license or package.license,
                    license_origin=package.license_origin, license_terms=resource.license_terms + package.license_terms,
                )))
    return snapshots


def latest(entry: dict, today: date) -> Snapshot:
    if "file_url" in entry:
        return Snapshot(today, catalog.Source(entry["title"], entry["title"], entry["file_url"], entry.get("format", "CSV"), "",
                                              entry["page_url"], entry["license"]))
    candidates = catalog_snapshots(entry) if "portal" in entry else website_snapshots(entry)
    available = [snapshot for snapshot in candidates if snapshot.reference_date <= today]
    if not available:
        raise ValueError(f"No dated population CSV for {entry['lg_code']}")
    latest_date = max(snapshot.reference_date for snapshot in available)
    latest_files = {snapshot.source.url: snapshot for snapshot in available if snapshot.reference_date == latest_date}
    newest = max(snapshot.source.modified for snapshot in latest_files.values())
    latest_files = {url: snapshot for url, snapshot in latest_files.items() if snapshot.source.modified == newest}
    if len(latest_files) != 1:
        raise ValueError(f"Multiple population CSVs for {entry['lg_code']} on {latest_date}")
    selected = next(iter(latest_files.values()))
    if allowed := entry.get("catalog_licenses"):
        license_id = catalog.normalize(selected.source.license).casefold().replace("_", "-")
        if license_id not in {catalog.normalize(value).casefold().replace("_", "-") for value in allowed}:
            raise ValueError(f"Missing or unexpected population license at {selected.source.page_url}")
    return replace(selected, source=replace(selected.source, license=entry.get("license", selected.source.license)))


def cells(spec) -> list:
    return spec if isinstance(spec, list) else [spec]


def read_rows(entry: dict, data: bytes, listed_format: str = "CSV") -> list[list[str]]:
    fmt = entry.get("format", listed_format)
    return read.read(data, "XLSX" if fmt.startswith("XLS") else fmt, sheet=entry.get("sheet", "")).rows


def named_columns(entry: dict) -> list[str]:
    fields = [spec for value in entry["fields"].values() for spec in cells(value)]
    dates = cells(entry["row_date"]) if "row_date" in entry else []
    return [spec for spec in [*fields, *entry.get("population_parts", []), *dates, *entry.get("where", {})]
            if isinstance(spec, str)]


def locate(entry: dict, rows: list[list[str]], url: str) -> tuple[int, list[str]]:
    """The index of the last header row and the header cells that name the columns."""
    if "header_rows" in entry:
        return entry["header_rows"] - 1, []
    names = [judge.normalize(value) for value in named_columns(entry)]
    for i, row in enumerate(rows[:30]):
        columns = [judge.normalize(value) for value in row]
        if all(columns.count(name) == 1 for name in names):
            return i, columns
    raise ValueError(f"Population CSV header changed: {url}")


def column(spec, columns: list[str]) -> int:
    return spec if isinstance(spec, int) else columns.index(judge.normalize(spec))


def count_text(row: list[str], specs: list[int], entry: dict) -> str:
    """The sum of the cells as digits, empty when a cell is not a count."""
    values = [judge.normalize(row[i]).replace(",", "") for i in specs]
    if entry.get("blank_zero"):
        values = ["0" if value in ("-", "ー") else value for value in values]
    if not all(re.fullmatch(r"[0-9]+", value) for value in values):
        return ""
    return str(sum(map(int, values)))


def period_of(entry: dict, row: list[str], columns: list[int]) -> date | None:
    return row_date("/".join(row[i] for i in columns), bool(entry.get("month_end")))


def file_period(entry: dict, data: bytes) -> date:
    """The newest reference date among the rows of a file that keeps several periods."""
    rows = read_rows(entry, data)
    head, header = locate(entry, rows, entry.get("file_url", ""))
    where = {column(k, header): v for k, v in entry.get("where", {}).items()}
    date_columns = [column(spec, header) for spec in cells(entry["row_date"])]
    days = {period_of(entry, row, date_columns) for row in rows[head + 1:]
            if len(row) > max(date_columns, default=0)
            and all(re.fullmatch(v, judge.normalize(row[k])) for k, v in where.items())}
    days.discard(None)
    if not days:
        raise ValueError(f"No dated rows in {entry.get('file_url')}")
    return max(days)


def body_date(entry: dict, data: bytes) -> date:
    """The reference date written above the table of a file that has no date in its name."""
    rows = read_rows(entry, data)
    head, _ = locate(entry, rows, entry.get("file_url", ""))
    preamble = " ".join(cell for row in rows[:head] for cell in row)
    body_entry = entry | {"reiwa": entry.get("body_reiwa", entry.get("reiwa"))}
    if (day := reference_date(preamble, entry["body_date_pattern"], body_entry)) is None:
        raise ValueError(f"No reference date above the table of {entry.get('file_url')}")
    return day


def expand_groups(entry: dict, rows: list[list[str]]) -> list[list[str]]:
    """Rows that place several tables side by side, one row for each table of a row."""
    keep = entry.get("header_rows", 0)
    wide = [[row[i] if i < len(row) else "" for i in group] for row in rows[keep:] for group in entry["groups"]]
    return [*rows[:keep], *(row for row in wide if any(cell.strip() for cell in row))]


def snapshot_rows(entry: dict, snapshot: Snapshot, data: bytes) -> list[list[str]]:
    rows = read_rows(entry, data, snapshot.source.format)
    if "groups" in entry:
        rows = expand_groups(entry, rows)
    header = ["local_government_code", "reference_date", "area_name", "source_area_code",
              "population", "households", "source_license"]
    fields = entry["fields"]
    if "total_row" not in entry and "population_parts" not in entry and not isinstance(fields["population"], list):
        raise ValueError(f"Population entry {entry['lg_code']} has neither a total row nor population parts")
    head, columns = locate(entry, rows, snapshot.source.url)
    if ownership.select_rows(entry["lg_code"], rows, head, {}) is not rows:
        raise ValueError("Population file contains records for another municipality")
    if pattern := entry.get("body_date_pattern"):
        preamble = " ".join(cell for row in rows[:head] for cell in row)
        body_entry = entry | {"reiwa": entry.get("body_reiwa", entry.get("reiwa"))}
        if reference_date(preamble, pattern, body_entry) != snapshot.reference_date:
            raise ValueError(f"Population CSV reference date differs from listing: {snapshot.source.url}")

    index = {key: [column(spec, columns) for spec in cells(value)] for key, value in fields.items()}
    parts = [column(spec, columns) for spec in entry.get("population_parts", [])]
    date_columns = [column(spec, columns) for spec in cells(entry["row_date"])] if "row_date" in entry else None
    where = {column(k, columns): v for k, v in entry.get("where", {}).items()}
    widest = max([*sum(index.values(), []), *parts, *(date_columns or []), *where, 0])
    details = []
    codes = set()
    totals = []
    for row in rows[head + 1:]:
        if not any(cell.strip() for cell in row):
            continue
        if len(row) <= widest and entry.get("skip_short_rows"):
            continue
        if len(row) <= widest:
            raise ValueError(f"Short population CSV row: {snapshot.source.url}")
        if not all(re.fullmatch(v, judge.normalize(row[k])) for k, v in where.items()):
            continue
        if (entry.get("latest_period") and date_columns is not None
                and period_of(entry, row, date_columns) not in (None, snapshot.reference_date)):
            continue
        name = "".join(row[i].strip() for i in index["area_name"])
        if entry.get("squash_spaces"):
            name = re.sub(r"\s+", "", name)
        area_code = row[index["source_area_code"][0]].strip() if "source_area_code" in index else ""
        if split := entry.get("name_split"):
            if (match := re.fullmatch(split, name)) is None:
                if re.fullmatch(entry.get("skip_rows", r"(?!)"), judge.normalize(name)):
                    continue
                raise ValueError(f"Unreadable area name {name}: {snapshot.source.url}")
            name, area_code = match["name"], match.groupdict().get("code") or area_code
        key_name = judge.normalize(name)
        counts = [count_text(row, index[key], entry) for key in ("population", "households")]
        if "total_row" in entry and re.fullmatch(entry["total_row"], key_name) and all(counts):
            totals.append(counts)
            if entry.get("first_block"):
                break
            continue
        if re.fullmatch(entry.get("skip_rows", r"(?!)"), key_name):
            continue
        if not name:
            if not any(counts):
                continue
            raise ValueError(f"Population CSV row has no area name: {snapshot.source.url}")
        if not all(counts):
            raise ValueError(f"Population CSV has a missing or invalid count for {name}: {snapshot.source.url}")
        part_counts = count_text(row, parts, entry) if parts else ""
        if parts and part_counts != counts[0]:
            raise ValueError(f"Population of {name} differs from the sum of its parts: {snapshot.source.url}")
        if date_columns is not None and period_of(entry, row, date_columns) != snapshot.reference_date:
            raise ValueError(f"Population CSV row date differs from listing for {name}: {snapshot.source.url}")
        if any(unicodedata.category(character) == "Co" for character in name):
            replacement = entry.get("area_names", {}).get(area_code)
            if replacement is None:
                raise ValueError(f"Unmapped private-use characters in area {area_code}: {snapshot.source.url}")
            name = replacement
        key = area_code or judge.normalize(name)
        if entry.get("merge_names") and key in codes:
            merged = next(d for d in details if (d[3] or judge.normalize(d[2])) == key)
            merged[4], merged[5] = (str(int(a) + int(b)) for a, b in zip(merged[4:6], counts))
            continue
        if key in codes or (area_code == "" and "source_area_code" in index):
            raise ValueError(f"Population CSV has a missing or repeated area key for {name}: {snapshot.source.url}")
        codes.add(key)
        details.append([entry["lg_code"], snapshot.reference_date.isoformat(), name, area_code,
                        *counts, snapshot.source.license])
    if not details:
        raise ValueError(f"Population CSV has no district rows: {snapshot.source.url}")
    if "total_row" not in entry:
        return [header, *details]
    sums = [sum(int(row[column]) for row in details) for column in (4, 5)]
    # A file split into pages repeats the same total on several pages.
    if {tuple(total) for total in totals} != {tuple(str(value) for value in sums)}:
        raise ValueError(f"District counts do not reconcile to the published total: {snapshot.source.url}")
    return [header, *details]


def build(entry: dict, item: dict, today: date) -> tuple[catalog.Source, judge.Result]:
    selected = latest(entry, today)
    observations.stage("download", selected.source.url)
    data = site.get_bytes(selected.source.url, same_origin=True)
    observations.stage("parse")
    if entry.get("latest_period"):
        selected = replace(selected, reference_date=file_period(entry, data))
    if entry.get("date_from_body"):
        selected = replace(selected, reference_date=body_date(entry, data))
    rows = snapshot_rows(entry, selected, data)
    observations.stage("normalize")
    result = judge.judge(item, item["columns"], {}, rows, entry["lg_code"], selected.source.modified, today)
    if len(result.rows) != len(rows) - 1:
        raise ValueError(f"Population validation did not retain every row: {selected.source.url}")
    return selected.source, result
