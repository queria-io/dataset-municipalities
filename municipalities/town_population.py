"""Latest municipality population and household snapshot at the published reference date."""

import csv
import hashlib
import io
import json
import re
import time
import unicodedata
import zipfile
from calendar import monthrange
from collections import Counter, defaultdict
from dataclasses import dataclass, replace
from datetime import date
from itertools import groupby
from pathlib import Path
from urllib.parse import urlencode, urlsplit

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
    if parts.get("era") and parts["year"] == "元":
        parts["year"] = "1"
    year = int(parts["year"]) + (2018 if entry.get("reiwa") else entry.get("year_offset", 0))
    if parts.get("era"):
        year += {"平成": 1988, "令和": 2018, "H": 1988, "R": 2018}[parts["era"].upper()]
    month = int(parts.get("month") or entry.get("month", 1))
    day = int(parts["day"]) if parts.get("day") else 1
    if entry.get("month_end"):
        day = monthrange(year, month)[1]
    return date(year, month, day)


def row_date(text: str, month_end: bool = False) -> date | None:
    era_month = r"^(?P<era>平成|令和)(?P<year>元|\d+)年(?P<month>\d+)月$"
    if day := reference_date(text.strip(), era_month, {"month_end": month_end}):
        return day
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
    """Follow listing pages, limiting each step to two periods for latest-only sources.

    With several patterns the links are followed one step for each. A pattern is matched
    against the link text and then the path."""
    pages = [entry["page_url"]]
    for pattern in cells(entry.get("annual_link", [])):
        periods = {}
        for url, title in (link for page in pages for link in page_links(page)):
            match = re.search(pattern, catalog.normalize(title)) or re.search(pattern, urlsplit(url).path)
            if match:
                periods[url] = (int(match["year"]), int(match.groupdict().get("month") or 0))
        pages = sorted(periods, key=periods.get, reverse=True)
        if not entry.get("history"):
            pages = pages[:2]
    return pages


def website_snapshots(entry: dict) -> list[Snapshot]:
    snapshots = []
    for page in listing_pages(entry):
        links = page_links(page)
        if entry.get("resource_titles"):
            titles = {urlsplit(u).path.rsplit("/", 1)[-1]: t for u, t in links
                      if re.search(r"/resource/[^/]+$", urlsplit(u).path) and re.search(entry["date_pattern"], t)}
            links = [(u, titles[m[1]]) for u, _ in links
                     if (m := re.search(r"/resource/([^/]+)/download/.*[.]csv$", urlsplit(u).path, re.I))
                     and m[1] in titles]
        for url, title in links:
            label = title if entry.get("date_from_title") else urlsplit(url).path
            if "file_link" in entry and re.search(entry["file_link"], label):
                snapshots.append(Snapshot(date.min, catalog.Source(
                    package_title=entry["title"], resource_name=title, url=url, format=entry.get("format", "CSV"),
                    modified="", page_url=page, license=entry["license"],
                )))
            elif "file_link" not in entry and (day := reference_date(
                    label, entry["date_pattern"], entry)):
                actual = entry.get("reference_dates", {}).get(day, day)
                if (actual.year, actual.month) != (day.year, day.month):
                    raise ValueError("Reference date outside the listed month")
                snapshots.append(Snapshot(actual, catalog.Source(
                    package_title=entry["title"], resource_name=title, url=url, format=entry.get("format", "CSV"),
                    modified="", page_url=page, license=entry["license"],
                )))
    return snapshots[-1:] if entry.get("last_link") else snapshots


def dated_resources(entry: dict, package: catalog.Package) -> catalog.Package:
    """A leading YYYYMM can coincide with a different municipality's six-digit code."""
    if (package.organization != entry["lg_code"] or not entry.get("date_from_url")
            or not entry.get("body_date_pattern") or not entry.get("only_package")):
        raise ValueError("A date prefix requires a verified publisher and an in-file date")
    resources = []
    for resource in package.resources:
        path = urlsplit(resource.url).path
        day = reference_date(path, entry["date_pattern"], entry)
        # Keep checking the package, resource label and any codes after the period.
        if day and path.rsplit("/", 1)[-1].startswith(day.strftime("%Y%m")):
            suffix = path.rsplit("/", 1)[-1][6:].lstrip("_-")
            check = replace(resource, url=suffix)
        else:
            check = resource
        if catalog.owned_by(entry["lg_code"], [replace(package, resources=[check])]):
            resources.append(resource)
    return replace(package, resources=resources)


# Seconds before each retry of a release that did not arrive
RELEASE_RETRY_WAITS = (10, 30)


def release_bytes(url: str, *, same_origin: bool) -> bytes:
    """A population file. site.get_bytes answers a timeout or an HTTP error with empty bytes, after one try."""
    for wait in (*RELEASE_RETRY_WAITS, None):
        if data := site.get_bytes(url, same_origin=same_origin):
            return data
        if wait is not None:
            time.sleep(wait)
    raise ValueError(f"Missing population release: {url}")


def catalog_snapshots(entry: dict) -> list[Snapshot]:
    item = {"keywords": [entry["keyword"]], "excludes": [],
            "shirasagi_publisher_id": entry.get("shirasagi_publisher_id", "")}
    descriptions = {}
    if entry.get("only_package"):
        portal = entry["portal"]
        query = urlencode({"id": entry["page_url"].rsplit("/", 1)[-1]})
        raw = site.get_bytes(f"{portal}/api/3/action/package_show?{query}", same_origin=True)
        package = json.loads(raw)["result"]
        if entry.get("date_from_description"):
            descriptions = {r["url"]: r.get("description", "") for r in package["resources"]}
        packages = catalog.ckan_packages(portal, [package])
        if packages[0].organization != entry["organization"]:
            raise ValueError(f"Population publisher changed: {entry['page_url']}")
    else:
        packages = catalog.packages(entry["portal"], entry["organization"], item)
    snapshots = []
    owned = ([dated_resources(entry, p) for p in packages] if entry.get("year_month_prefix")
             else catalog.owned_by(entry["lg_code"], packages))
    for package in owned:
        if entry.get("only_package") and package.page_url != entry["page_url"]:
            continue
        for resource in package.resources:
            if (resource.format not in entry.get("resource_formats", ["CSV"])
                    or site.origin(resource.url) != site.origin(entry["portal"])):
                continue
            label = (descriptions[resource.url] if entry.get("date_from_description")
                     else package.title if entry.get("date_from_title")
                     else urlsplit(resource.url).path if entry.get("date_from_url") else resource.name)
            if day := reference_date(label, entry["date_pattern"], entry):
                snapshots.append(Snapshot(day, catalog.Source(
                    package.title, resource.name, resource.url, resource.format, resource.modified,
                    package.page_url, resource.license or package.license,
                    license_origin=package.license_origin, license_terms=resource.license_terms + package.license_terms,
                )))
    return snapshots


def latest(entry: dict, today: date) -> Snapshot:
    if "file_url" in entry:
        return Snapshot(entry.get("file_date", today), catalog.Source(entry["title"], entry["title"], entry["file_url"], entry.get("format", "CSV"), "",
                                              entry["page_url"], entry["license"]))
    candidates = catalog_snapshots(entry) if "portal" in entry else website_snapshots(entry)
    return select_snapshot(entry, candidates, today)


def select_snapshot(entry: dict, candidates: list[Snapshot], today: date) -> Snapshot:
    """Select one release, resolving revisions and checking its terms."""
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
    if entry.get("district_archive"):
        return district_archive(data, entry)
    if entry.get("office_register"):
        return office_register(data, entry)
    if "ward_archive" in entry:
        return ward_archive(data, entry["lg_code"], entry["ward_archive"])
    if "household_columns" in entry:
        table = read.read(data, fmt, sheet=entry["sheet"]).rows
        return district_blocks(table, entry["household_columns"], entry["block_date"])
    if "town_blocks" in entry:
        return town_blocks(entry, data)
    if "sheets" in entry:
        return sheet_rows(entry, data)
    rows = read.read(data, "XLSX" if fmt.startswith("XLS") else fmt, sheet=entry.get("sheet", "")).rows
    if entry.get("allow_tsv") and rows and len(rows[0]) == 1 and "\t" in rows[0][0]:
        rows = read.read(data, "CSV", delimiter="\t").rows
    if areas := entry.get("monthly_districts"):
        return monthly_districts(rows, areas)
    if header := entry.get("horizontal_header"):
        return horizontal_areas(rows, header)
    if entry.get("fiscal_counts"):
        return fiscal_counts(rows)
    if "annual_prefixes" in entry:
        return annual_counts(rows, entry["annual_prefixes"])
    if "pivot_counts" in entry:
        return pivot_counts(rows, entry["pivot_counts"])
    if "transposed" in entry:
        return latest_rows_as_columns(entry, rows)
    if "measure" in entry:
        return latest_column(entry, rows)
    return latest_block(entry, rows) if "period_blocks" in entry else rows


def district_archive(data: bytes, entry: dict) -> list[list[str]]:
    """Read monthly district workbooks, checking dates and the Japanese-only subtotal."""
    output = [["基準日", "行政区", "世帯数", "男", "女", "人口"]]
    seen = set()
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        files = [f for f in archive.infolist() if f.filename.lower().endswith((".xls", ".xlsx"))]
        if not 1 <= len(files) <= 12 or sum(f.file_size for f in files) > 32_000_000:
            raise ValueError("Unexpected monthly population archive size")
        for member in files:
            name = member.filename.rsplit("/", 1)[-1]
            day = reference_date(name, r"^(?P<era>[HR])(?P<year>\d{2})(?P<month>\d{2})\.xlsx?$",
                                 {"month_end": True})
            if day is None or day in seen:
                raise ValueError(f"Missing or repeated district month: {name}")
            seen.add(day)
            workbook = archive.read(member)
            rows = read.read(workbook, "XLSX").rows
            # Earlier workbooks put an old annual series before the current monthly sheet.
            if not any("行政区別人口統計表" in "".join(row) for row in rows[:5]):
                fiscal = int(name[1:3]) - int(day.month < 4)
                rows = read.read(workbook, "XLSX", sheet=f"月末{fiscal}").rows
            rows = [[v.strip() for v in row] for row in rows if any(v.strip() for v in row)]
            pattern = r"(?P<era>[HR])(?P<year>\d+)\.(?P<month>\d+)\.(?P<day>\d+)\s*現在"
            if (len(rows) < 5 or "行政区別人口統計表" not in "".join(rows[0])
                    or reference_date("".join(rows[1]), pattern, {}) != day):
                raise ValueError(f"District month differs from file name: {name}")
            head = [judge.normalize(v) for v in rows[2]]
            start = head.index("自治区等の名称")
            if (head[start + 2] != "世帯数(世帯)" or rows[3][start + 3:start + 6] != ["男", "女", "計"]):
                raise ValueError(f"Unexpected district columns: {name}")
            area = ""
            for row in rows[4:]:
                group, district, households, male, female, population, note = row[start:start + 7]
                if group == entry["total_row"]:
                    if judge.normalize(note) != "(日本人のみ)":
                        raise ValueError(f"District population scope changed: {name}")
                    output.append([day.isoformat(), group, households, male, female, population])
                    break
                if district:
                    area = group or area
                    output.append([day.isoformat(), area + district, households, male, female, population])
            else:
                raise ValueError(f"Missing district total: {name}")
    return output


def monthly_districts(rows: list[list[str]], areas: list[str]) -> list[list[str]]:
    """Expand one row per month with four adjacent columns per district."""
    measures = ["世帯数", "人口総数", "男性人口", "女性人口"]
    header = ["年/月", "年", *[area + m for area in areas for m in measures]]
    if not rows or rows[0] != header:
        raise ValueError("Unexpected district population header")
    months = "Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split()
    output = [["年月", "地区", *measures]]
    for row in rows[1:]:
        if not any(row):
            continue
        if len(row) != len(header) or not (match := re.fullmatch(r"([A-Z][a-z]{2})-(\d{2})", row[0])):
            raise ValueError("Unexpected monthly district row")
        month = months.index(match[1]) + 1
        year = 2000 + int(match[2])
        era = f"H{year - 1988}" if (year, month) < (2019, 5) else f"R{year - 2018}"
        if row[1] != era:
            raise ValueError("District population years disagree")
        day = date(year, month, monthrange(year, month)[1])
        for i, area in enumerate(areas):
            start = 2 + i * len(measures)
            output.append([day.isoformat(), area, *row[start:start + len(measures)]])
    return output


def office_register(data: bytes, entry: dict) -> list[list[str]]:
    """Read one month per worksheet. Omit branch subtotals and the repeated branch summary."""
    import openpyxl

    def compact(value):
        return re.sub(r"\s+", "", unicodedata.normalize("NFKC", str(value or "")))

    output = [["基準日", "行政町名", "人口総数", "世帯数"]]
    seen = set()
    workbook = openpyxl.load_workbook(io.BytesIO(data), read_only=True, data_only=True)
    try:
        for sheet in workbook:
            label = compact(sheet.title)
            label = entry.get("sheet_aliases", {}).get(label, label)
            match = re.fullmatch(r"([SHR])(\d+)\.(\d+)\.1", label)
            if not match:
                raise ValueError(f"Unknown register month: {label}")
            year = int(match[2]) + {"S": 1925, "H": 1988, "R": 2018}[match[1]]
            day = date(year, int(match[3]), 1)
            if day in seen:
                raise ValueError(f"Duplicate register month: {day}")
            seen.add(day)
            rows = [r for r in sheet.iter_rows(max_col=6, values_only=True)
                    if any(v is not None for v in r)]
            source = "資料:住民基本台帳" + ("及び外国人登録" if day < date(2012, 8, 1) else "")
            if (len(rows) < 6 or compact(rows[1][0]) != source
                    or rows[3] != ("支所名", "行政町名", "人口総数", "人口男性", "人口女性", "世帯数")
                    or compact(rows[-1][0]) != "合計"):
                raise ValueError(f"Unexpected register layout: {day}")
            towns = [(compact(r[1]), r[2], r[5]) for r in rows[4:-1]
                     if compact(r[1]) not in ("", "合計", "支所合計")]
            valid = all(type(v) is int and v >= 0 for _, p, h in towns for v in (p, h))
            if not valid or (sum(p for _, p, _ in towns), sum(h for _, _, h in towns)) != (rows[-1][2], rows[-1][5]):
                if day in entry.get("unbalanced_months", []):
                    continue
                raise ValueError(f"Unbalanced register: {day}")
            for name, population, households in towns + [("合計", rows[-1][2], rows[-1][5])]:
                name = entry.get("office_names", {}).get(name, name)
                output.append([day.isoformat(), name, str(population), str(households)])
    finally:
        workbook.close()
    return output


def ward_archive(data: bytes, city: str, ward_count: int) -> list[list[str]]:
    """Read a city summary plus one CSV per ward. Never allocate unassigned residents."""
    output = [["年月日", "区名", "町名", "世帯数", "人口", "男", "女"]]
    summary = {}
    wards = {}
    days = set()
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        files = [f for f in archive.infolist() if f.filename.lower().endswith(".csv")]
        if len(files) != ward_count + 1 or sum(f.file_size for f in files) > 10_000_000:
            raise ValueError("Unexpected population archive size")
        for f in files:
            reader = csv.reader(io.StringIO(site.decode(archive.read(f), None).lstrip("\ufeff")))
            header = next(reader)
            while header and not header[-1].strip():
                header.pop()
            is_ward = "町名" in header
            expected = ["年月日", "全国地方公共団体コード", "市区名", *(["町名"] if is_ward else []),
                        "世帯数", "人口総数", "男", "女"]
            if [judge.normalize(h).split("[")[0] for h in header] != expected:
                raise ValueError(f"Unexpected population CSV columns: {f.filename}")
            owner = None
            for row in reader:
                # Old exports may end with a DOS EOF marker followed by empty fields.
                if not any(v.strip() for v in row) or (row[0] == "\x1a" and not any(row[1:])):
                    continue
                if any(v.strip() for v in row[len(header):]) or len(row) < len(header):
                    raise ValueError(f"Unexpected population row width: {f.filename}")
                row = [v.strip() for v in row[:len(header)]]
                day, code, name = row[:3]
                days.add(row_date(day))
                if is_ward:
                    owner = owner or code
                    if code != owner:
                        raise ValueError("Multiple wards in one file")
                    if judge.normalize(row[3]) != "-":
                        output.append([day, name, *row[3:]])
                        continue
                target = wards if is_ward else summary
                if code in target:
                    raise ValueError(f"Repeated population total: {code}")
                target[code] = (name, *map(int, row[-4:]))
    total = summary.pop(city, None)
    if (len(days) != 1 or None in days or not total or len(wards) != ward_count or wards != summary
            or any(sum(w[i] for w in wards.values()) != total[i] for i in range(1, 5))):
        raise ValueError("Population archive dates, ward or city totals differ")
    return output


def horizontal_areas(rows: list[list[str]], header: list[str]) -> list[list[str]]:
    """Preserve date notes above an area-per-column table."""
    start = next((i for i, row in enumerate(rows) if row and row[0] == header[0]), None)
    if start is None:
        raise ValueError("Missing horizontal area table")
    block = rows[start:start + len(header)]
    if [r[0] for r in block] != header:
        raise ValueError("Unexpected horizontal population measures")
    columns = zip(*block, strict=True)
    return [*rows[:start], *[list(c) for c in columns if any(v.strip() for v in c)]]


def fiscal_counts(rows: list[list[str]]) -> list[list[str]]:
    """Annual April register with households before population and household size after it."""
    compact = [[re.sub(r"\s+", "", judge.normalize(v)) for v in row] for row in rows]
    if (len(compact) < 9 or len(compact[3]) < 6 or compact[3][0] != "地区名年度"
            or not any(r and "各年4月1日現在" in r[0] for r in compact)
            or not any(r and "住民基本台帳人口" in r[0] for r in compact)):
        raise ValueError("Missing fiscal register reference date or title")
    output = [["基準日", "町名", "世帯数", "人口", "男", "女"]]
    end = next((i for i, r in enumerate(compact[6:], 6) if r and r[0] == "合計"), None)
    if not end or end <= 6:
        raise ValueError("Missing fiscal register total")
    for col in range(1, len(compact[3]), 5):
        day = reference_date(compact[3][col], r"^(?P<era>令和|平成)(?P<year>\d+)年度$", {"month": 4})
        if (not day or compact[4][col:col+5] != ["世帯数", "合計", "", "", "一世帯当たりの人員"]
                or compact[5][col:col+5] != ["", "", "男", "女", ""]):
            raise ValueError("Unexpected fiscal register header")
        for row in compact[6:end+1]:
            output.append([day.isoformat(), row[0], *row[col:col+4]])
    return output


def annual_counts(rows: list[list[str]], prefixes: list[str]) -> list[list[str]]:
    """Unpivot paired annual population and household blocks, ignoring district totals."""
    if len(rows) < 6 or not any("各年1月1日現在" in judge.normalize(r[0]) for r in rows if r):
        raise ValueError("Missing annual population reference date")
    output = [["基準日", "町名", "人口", "男", "女", "世帯数"]]
    for col, label in enumerate(rows[1]):
        if not label.strip() or label in ("増減数", "増減率"):
            continue
        day = reference_date(label, r"^(?P<era>令和|平成)(?P<year>\d+)年$", {})
        if (not day or rows[2][col:col+4] != ["人口", "", "", "世帯数"]
                or rows[3][col:col+4] != ["", "男", "女", ""]):
            raise ValueError(f"Unexpected annual population header: {label}")
        prefix = ""
        for row in rows[4:]:
            if len(row) < 2:
                continue
            if row[0]:
                prefix = row[0] if row[0] in prefixes else ""
            if row[1] or row[0] == "総数":
                output.append([day.isoformat(), prefix + row[1] if row[1] else row[0], *row[col:col+4]])
    return output


def pivot_counts(rows: list[list[str]], header: list[str]) -> list[list[str]]:
    """One row per (date, area), without combining duplicate measures."""
    if not rows or rows[0] != header:
        raise ValueError("Unexpected population measures header")
    values = {}
    measures = []
    for day, area, measure, value in rows[1:]:
        group = values.setdefault((day, area), {})
        if not measure or measure in group:
            raise ValueError(f"Missing or repeated population measure: {day} {area} {measure}")
        group[measure] = value
        if measure not in measures:
            measures.append(measure)
    return [[*header[:2], *measures], *[[*key, *(data.get(m, "") for m in measures)]
                                        for key, data in values.items()]]


def district_blocks(table: list[list[str]], offsets: list[int], label: str) -> list[list[str]]:
    """Kushiro prints six panels with varying widths. District totals occupy a separate column."""
    if len(table) < 6 or label not in table[2] or [i for i, v in enumerate(table[3]) if v == "世帯数"] != offsets:
        raise ValueError("Unexpected town population date or layout")
    rows = [["町名", "世帯", "人口", "男", "女"]]
    for col in offsets:
        if table[4][col+1:col+4] != ["総数", "男", "女"]:
            raise ValueError("Unexpected population measures")
        for row in table[5:]:
            name = row[col-1].strip()
            if row[col-2] == "全市":
                name = "全市"
            if name and not name.startswith(("資料…", "（注）…")):
                rows.append([name, *row[col:col+4]])
    return rows


def town_blocks(entry: dict, data: bytes) -> list[list[str]]:
    """Six-column blocks: town, chome, households, total, male, female."""
    rows = [["町丁", "世帯", "人口", "男", "女"]]
    for sheet, offsets in entry["town_blocks"].items():
        table = read.read(data, "XLSX", sheet=sheet).rows
        label = judge.normalize("".join("".join(row) for row in table[:6]))
        if entry["block_date"] not in label or "町丁・字名" not in label:
            raise ValueError(f"Unexpected population sheet header: {sheet}")
        for start in offsets:
            town = ""
            for row in table[6:]:
                cells = row[start:start + 6]
                if not any(value.strip() for value in cells[2:]) or [v.strip() for v in cells if v.strip()] == ["市民課調べ"]:
                    continue
                name, suffix = (re.sub(r"\s+", "", value) for value in cells[:2])
                if name:
                    town = re.sub(r"\d+丁目$", "", name)
                if suffix and (not town or not re.fullmatch(r"\d+丁目", suffix)):
                    raise ValueError(f"Unexpected chome: {suffix}")
                rows.append([(town + suffix) if suffix else name, *cells[2:]])
    return rows


def sheet_rows(entry: dict, data: bytes) -> list[list[str]]:
    """The sheets whose name matches as one table, each row after its sheet name and the header rows once."""
    names = [name for name in read.sheet_names(data) if re.fullmatch(entry["sheets"], name)]
    tables = [[[name, *row] for row in read.read(data, "XLSX", sheet=name).rows] for name in names]
    keep = entry["header_rows"]
    return [*tables[0][:keep], *(row for table in tables for row in table[keep:] if any(cell.strip() for cell in row[1:]))]


def latest_rows_as_columns(entry: dict, rows: list[list[str]]) -> list[list[str]]:
    """A table with a column for each area and rows for each measure of each year, turned at the newest year.

    `transposed` is the column of the measure; the first two columns are the year."""
    measure = entry["transposed"]
    newest = max((row[0] for row in rows[1:] if row[0].strip()), key=lambda text: int(re.sub(r"\D", "", text)))
    latest_rows = [row for row in rows[1:] if row[0] == newest]
    # An area is written with its chome first: "1丁目/旭町".
    areas = ["".join(reversed(cell.split("/"))) for cell in rows[0]]
    return [[newest], [rows[0][measure], *(row[measure] for row in latest_rows)],
            *([areas[i], *(row[i] for row in latest_rows)] for i in range(measure + 1, len(rows[0])))]


def latest_column(entry: dict, rows: list[list[str]]) -> list[list[str]]:
    """A table with a column for each date and a row for each measure, as one row an area at the newest date."""
    name, measure = (rows[1].index(entry[key]) for key in ("area", "measure"))
    days = {i: day for i, cell in enumerate(rows[1]) if i > measure and (day := row_date(cell))}
    newest = max(days, key=days.get)
    measures = list(dict.fromkeys(row[measure] for row in rows[2:] if row[measure]))
    areas = []
    for row in rows[2:]:
        # The same area can come twice in a row, so a measure seen again starts the next one.
        if not areas or areas[-1][0] != row[name] or row[measure] in areas[-1][1]:
            areas.append((row[name], {}))
        areas[-1][1][row[measure]] = row[newest]
    return [[rows[1][newest]], [entry["area"], *measures],
            *([area, *(values.get(m, "") for m in measures)] for area, values in areas)]


def latest_block(entry: dict, rows: list[list[str]]) -> list[list[str]]:
    """The first column and the last block of columns that has counts, for a table with a block for each month."""
    width = entry["period_blocks"]
    starts = range(1, max(map(len, rows)), width)
    blocks = [[[row[0], *row[start:start + width]] for row in rows] for start in starts]
    filled = [block for block in blocks if any(re.fullmatch(r"[0-9,]+", cell) for row in block for cell in row[1:])]
    if not filled:
        raise ValueError(f"No month with counts for {entry['lg_code']}")
    return filled[-1]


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
        values = ["0" if value in ("-", "ー", "‐", "―") else value for value in values]
    if not all(re.fullmatch(r"[0-9]+", value) for value in values):
        return ""
    return str(sum(map(int, values)))


def period_of(entry: dict, row: list[str], columns: list[int]) -> date | None:
    return row_date("/".join(row[i] for i in columns), bool(entry.get("month_end")))


def file_period(entry: dict, data: bytes) -> date:
    return max(file_periods(entry, data))


def file_periods(entry: dict, data: bytes, *, parsed: list[list[str]] | None = None) -> set[date]:
    """Reference dates of the rows selected by this source configuration."""
    rows = parsed if parsed is not None else read_rows(entry, data)
    head, header = locate(entry, rows, entry.get("file_url", ""))
    where = {column(k, header): v for k, v in entry.get("where", {}).items()}
    date_columns = [column(spec, header) for spec in cells(entry["row_date"])]
    days = {period_of(entry, row, date_columns) for row in rows[head + 1:]
            if len(row) > max(date_columns, default=0)
            and all(re.fullmatch(v, judge.normalize(row[k])) for k, v in where.items())}
    days.discard(None)
    if not days:
        raise ValueError(f"No dated rows in {entry.get('file_url')}")
    return days


def date_text(entry: dict, rows: list[list[str]], head: int) -> str:
    """The text above the table, or after its header when the date is a note below it."""
    return " ".join(cell for row in (rows[head + 1:] if entry.get("date_below") else rows[:head]) for cell in row)


def body_date(entry: dict, data: bytes) -> date:
    """The reference date written above or below the table of a file that has no date in its name."""
    rows = read_rows(entry, data)
    head, _ = locate(entry, rows, entry.get("file_url", ""))
    body_entry = entry | {"reiwa": entry.get("body_reiwa", entry.get("reiwa"))}
    if (day := reference_date(date_text(entry, rows, head), entry["body_date_pattern"], body_entry)) is None:
        raise ValueError(f"No reference date around the table of {entry.get('file_url')}")
    return day


def expand_groups(entry: dict, rows: list[list[str]]) -> list[list[str]]:
    """Tables placed side by side, one after another."""
    keep = entry.get("header_rows", 0)
    wide = [[row[i] if i < len(row) else "" for i in group] for group in entry["groups"] for row in rows[keep:]]
    return [*rows[:keep], *(row for row in wide if any(cell.strip() for cell in row))]


INNER = re.compile(r"[0-9一二三四五六七八九十]+丁目|大?字")


def without_subtotals(details: list[list[str]]) -> list[list[str]]:
    """The rows whose counts are not the sum of the rows with a longer name, such as a town listed above its chome."""
    kept: list[list[str]] = []
    for row in sorted(details, key=lambda row: len(row[2]), reverse=True):
        inner = [r for r in kept if r[2].startswith(row[2]) and INNER.match(judge.normalize(r[2][len(row[2]):]))]
        if not (inner and all(sum(int(r[i]) for r in inner) == int(row[i]) for i in (4, 5))):
            kept.append(row)
    return [row for row in details if row in kept]


def snapshot_rows(entry: dict, snapshot: Snapshot, data: bytes, *,
                  parsed: list[list[str]] | None = None) -> list[list[str]]:
    rows = parsed if parsed is not None else read_rows(entry, data, snapshot.source.format)
    if (variant := entry.get("alternate_layout")) and rows and rows[0][:len(variant["header"])] == variant["header"]:
        entry = entry | variant["settings"]
    if "groups" in entry:
        rows = expand_groups(entry, rows)
    header = ["local_government_code", "reference_date", "area_name", "source_area_code",
              "population", "households", "source_license"]
    fields = entry["fields"]
    if ("total_row" not in entry and "population_parts" not in entry
            and not isinstance(fields["population"], list) and not (entry.get("annual_district_files") and parsed)):
        raise ValueError(f"Population entry {entry['lg_code']} has neither a total row nor population parts")
    head, columns = locate(entry, rows, snapshot.source.url)
    if ownership.select_rows(entry["lg_code"], rows, head, {}) is not rows:
        raise ValueError("Population file contains records for another municipality")
    if pattern := entry.get("body_date_pattern"):
        body_entry = entry | {"reiwa": entry.get("body_reiwa", entry.get("reiwa"))}
        if reference_date(date_text(entry, rows, head), pattern, body_entry) != snapshot.reference_date:
            raise ValueError(f"Population CSV reference date differs from listing: {snapshot.source.url}")

    index = {key: [column(spec, columns) for spec in cells(value)] for key, value in fields.items()}
    parts = [column(spec, columns) for spec in entry.get("population_parts", [])]
    date_columns = [column(spec, columns) for spec in cells(entry["row_date"])] if "row_date" in entry else None
    where = {column(k, columns): v for k, v in entry.get("where", {}).items()}
    widest = max([*sum(index.values(), []), *parts, *(date_columns or []), *where, 0])
    details = []
    codes = set()
    totals = []
    above = ""
    seen: list[str] = []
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
        names = [row[i].strip() for i in index["area_name"]]
        if entry.get("fill_names") and any(names):
            # The first part is written once, on the first of its rows.
            above = names[0] = names[0] or above
        if (section := names[0]) in entry.get("sections", []) and section not in seen:
            # A row with the counts of a section comes before the rows of its areas.
            seen.append(section)
            continue
        if seen:
            section_name = seen[-1].removesuffix(entry.get("section_suffix", ""))
            names = [section_name, *names] if names[0] and not re.fullmatch(entry["total_row"], names[0]) else names
        name = entry.get("name_separator", "").join(names)
        if entry.get("squash_spaces"):
            name = re.sub(r"\s+", "", name)
        area_code = row[index["source_area_code"][0]].strip() if "source_area_code" in index else ""
        if split := entry.get("name_split"):
            if (match := re.fullmatch(split, name)) is None:
                if re.fullmatch(entry.get("skip_rows", r"(?!)"), judge.normalize(name)):
                    continue
                raise ValueError(f"Unreadable area name {name}: {snapshot.source.url}")
            name, area_code = match["name"], match.groupdict().get("code") or area_code
        if "area_note" in index and (note := row[index["area_note"][0]].strip()):
            name += f"（{note}）"
        key_name = judge.normalize(name)
        if entry.get("blank_rows") and not any(row[i].strip() for key in ("population", "households") for i in index[key]):
            continue
        counts = [count_text(row, index[key], entry) for key in ("population", "households")]
        if "households_counted_twice" in index and all(counts):
            counts[1] = str(int(counts[1]) - int(count_text(row, index["households_counted_twice"], entry)))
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
        empty_households = (entry.get("empty_households_at_zero") and counts == ["0", ""]
                            and all(not row[i].strip() for i in index["households"]))
        if not all(counts) and not empty_households and entry.get("masked_counts"):
            # Only explicit suppression marks can become NULL. Typos and blank cells still fail.
            for value, key in zip(counts, ("population", "households")):
                if not value and not all(judge.normalize(row[i]) in entry["masked_counts"] for i in index[key]):
                    raise ValueError(f"Unexpected missing count for {name}: {snapshot.source.url}")
        elif not all(counts) and not empty_households:
            raise ValueError(f"Population CSV has a missing or invalid count for {name}: {snapshot.source.url}")
        part_counts = count_text(row, parts, entry) if parts else ""
        if entry.get("allow_partial_parts") and len(parts) == 2:
            present = [i for i in parts if row[i].strip()]
            if len(present) == 1:
                # Check the reported total against the single visible part. Do not fill the blank.
                part_counts = count_text(row, present, entry)
        empty_parts = empty_households and all(not row[i].strip() for i in parts)
        masked_parts = entry.get("masked_parts") and all(
            judge.normalize(row[i]) in entry["masked_counts"] for i in parts)
        if parts and not empty_parts and not masked_parts and part_counts != counts[0]:
            # Preserve the published total only for a documented release, name and discrepancy.
            expected = entry.get("part_differences", {}).get(snapshot.reference_date, {}).get(name)
            if not part_counts or not counts[0] or int(counts[0]) - int(part_counts) != expected:
                raise ValueError(f"Population of {name} differs from the sum of its parts: {snapshot.source.url}")
        if date_columns is not None and period_of(entry, row, date_columns) != snapshot.reference_date:
            raise ValueError(f"Population CSV row date differs from listing for {name}: {snapshot.source.url}")
        if any(unicodedata.category(character) == "Co" for character in name):
            replacement = entry.get("area_names", {}).get(area_code)
            if replacement is None:
                raise ValueError(f"Unmapped private-use characters in area {area_code}: {snapshot.source.url}")
            name = replacement
        key = area_code or judge.normalize(name)
        if entry.get("repeated_rows") and key in codes and [name, area_code, *counts] in [d[2:6] for d in details]:
            continue
        if entry.get("merge_names") and key in codes:
            merged = next(d for d in details if (d[3] or judge.normalize(d[2])) == key)
            merged[4], merged[5] = (str(int(a) + int(b)) for a, b in zip(merged[4:6], counts))
            continue
        if key in codes or (area_code == "" and "source_area_code" in index):
            raise ValueError(f"Population CSV has a missing or repeated area key for {name}: {snapshot.source.url}")
        codes.add(key)
        details.append([entry["lg_code"], snapshot.reference_date.isoformat(), name, area_code,
                        *counts, snapshot.source.license])
    if entry.get("repeats_with_code"):
        # Different areas with one name are told apart by the code of the source.
        count = Counter(judge.normalize(row[2]) for row in details)
        for row in details:
            row[2] += f"（{row[3]}）" if count[judge.normalize(row[2])] > 1 else ""
    if entry.get("subtotals"):
        details = without_subtotals(details)
    if not details:
        raise ValueError(f"Population CSV has no district rows: {snapshot.source.url}")
    if "total_row" not in entry:
        return [header, *details]
    sums = [sum(int(row[column]) for row in details if row[column]) for column in (4, 5)]
    if limit := entry.get("masked_household_limit"):
        masked = [row for row in details if not row[4] or not row[5]]
        if masked and all(not row[4] and not row[5] for row in masked) and len(totals) == 1:
            people, households = (int(v) - n for v, n in zip(totals[0], sums))
            if len(masked) <= households <= limit * len(masked) and people >= households:
                return [header, *details]
    # A file split into pages repeats the same total on several pages.
    if {tuple(total) for total in totals} != {tuple(str(value) for value in sums)}:
        raise ValueError(f"District counts do not reconcile to the published total: {snapshot.source.url}")
    return [header, *details]


def join_companion(entry: dict, selected: Snapshot, data: bytes, today: date) -> bytes:
    """The file with the columns of a second file of the same date, for populations and households kept apart."""
    second = latest(entry | {"date_pattern": entry["companion"]["date_pattern"]}, today)
    if second.reference_date != selected.reference_date:
        raise ValueError(f"The files of {entry['lg_code']} have different dates")
    keys = entry["companion"]["keys"]
    joined = {tuple(row[:keys]): row[keys:]
              for row in read_rows(entry, release_bytes(second.source.url, same_origin=not entry.get("redirects")))}
    rows = read_rows(entry, data)
    head = entry["header_rows"]
    if {tuple(row[:keys]) for row in rows[head:]} != {key for key in joined if key[0] in {r[0] for r in rows[head:]}}:
        raise ValueError(f"The files of {entry['lg_code']} list different areas")
    out = io.StringIO()
    csv.writer(out).writerows([*rows[:head], *([*row, *joined[tuple(row[:keys])]] for row in rows[head:])])
    return out.getvalue().encode()


def history(entry: dict, item: dict, today: date) -> tuple[catalog.Source, judge.Result]:
    """Keep one version per date and retain the source URL on each row."""
    candidates = catalog_snapshots(entry) if "portal" in entry else website_snapshots(entry)
    by_date = defaultdict(list)
    for snapshot in candidates:
        if entry.get("history_start", date.min) <= snapshot.reference_date <= today:
            by_date[snapshot.reference_date].append(snapshot)
    rows = []
    issues = []
    seen = set()
    annual = {}
    newest = None
    if entry.get("cumulative_file") and by_date:
        by_date = {max(by_date): by_date[max(by_date)]}
    # A release month can contain multiple survey dates. Check each distinct
    # file before grouping by the dates actually written in its rows.
    all_files = entry.get("all_release_files")
    if all_files and not entry.get("latest_period"):
        raise ValueError("Reading all release files requires dates in the rows")
    digests = set()
    batches = ([snapshot] for day in sorted(by_date) for snapshot in by_date[day]) if all_files else (
        by_date[day] for day in sorted(by_date))
    for versions in batches:
        selected = select_snapshot(entry, versions, today)
        source = selected.source
        observations.stage("download", source.url)
        data = release_bytes(source.url, same_origin=True)
        observations.stage("parse")
        if all_files:
            digest = hashlib.sha256(data).digest()
            if digest in digests:
                continue
            digests.add(digest)
        parsed = read_rows(entry, data) if entry.get("district_archive") else None
        days = file_periods(entry, data, parsed=parsed) if entry.get("latest_period") else {selected.reference_date}
        for period in sorted(days):
            if period > today or period < entry.get("history_start", date.min):
                continue
            if "annual_prefixes" in entry or entry.get("fiscal_counts"):
                # A year can be reprinted in the next edition. Only identical rows may be skipped.
                values = sorted(r for r in read_rows(entry, data) if r[0] == period.isoformat())
                if period in annual and annual[period] == values:
                    continue
                annual[period] = values
            if period in seen:
                raise ValueError(f"Overlapping population releases on {period}: {source.url}")
            seen.add(period)
            result = normalize_snapshot(entry, item, replace(selected, reference_date=period), data, today, parsed=parsed)
            rows.extend(row | {"_source_url": source.url} for row in result.rows)
            issues.extend(result.issues)
            if newest is None or period > newest.reference_date:
                newest = Snapshot(period, source)
    if newest is None:
        raise ValueError(f"No dated population files for {entry['lg_code']}")
    return newest.source, judge.Result(issues, result.header, rows)


def book_history(entry: dict, item: dict, today: date) -> tuple[catalog.Source, judge.Result]:
    """Keep one register release per date and the original district URL per row."""
    from municipalities.kakogawa_population import releases

    rows = []
    issues = []
    sources = {}
    for day, records in releases(entry["book_portal"]):
        if day > today:
            continue
        if day in sources or not records:
            raise ValueError(f"Repeated or empty register for {day}")
        source = catalog.Source(entry["title"], str(day), records[0][0], "CSV", "",
                                entry["page_url"], entry["license"])
        sources[day] = source
        data = io.StringIO()
        writer = csv.writer(data)
        writer.writerow(["町名", "世帯数", "人口", "男", "女"])
        writer.writerows(r for url, r in records)
        result = normalize_snapshot(entry, item, Snapshot(day, source), data.getvalue().encode(), today)
        by_name = {town[0]: url for url, town in records}
        rows.extend(row | {"_source_url": by_name[row["area_name"]]} for row in result.rows)
        issues.extend(result.issues)
    if not sources:
        raise ValueError("No dated register files")
    return sources[max(sources)], judge.Result(issues, result.header, rows)


def register_history(entry: dict, item: dict, today: date) -> tuple[catalog.Source, judge.Result]:
    """Reuse the register written by this project's fetch.py before build_city.py."""
    path = Path("data/town_population/town_population.ndjson")
    if Path.cwd().name != entry["register_project"]:
        raise ValueError("Register must be read from its own city project")
    level = entry.get("register_level", "row_type")
    kind = entry["register_type"]
    wards = entry.get("register_wards", [])
    prefix = entry["lg_code"][:5]
    header = ["local_government_code", "reference_date", "area_name", "source_area_code",
              "population", "households", "source_license"]

    def count(value):
        text = "" if value is None else judge.normalize(str(value))
        if text in ("", "-", "X", "x", "…", "秘匿"):
            return ""
        if not re.fullmatch(r"[0-9]+", text):
            raise ValueError(f"Unexpected register count: {text}")
        return text

    def records():
        with path.open(encoding="utf-8") as stream:
            for line in stream:
                row = json.loads(line)
                if str(row[level]) != kind:
                    continue
                if row["city_code"] not in (wards or [prefix]):
                    raise ValueError(f"Unexpected register municipality: {row['city_code']}")
                day = date.fromisoformat(row["as_of_date"])
                if day > today:
                    continue
                area = (row["city_and_county"] if wards else "") + row["street_address"]
                if not row["street_address"].strip() or not row["source_url"]:
                    raise ValueError("Missing town name or source URL")
                yield day, area, row

    output, issues, seen = [], [], set()
    newest = None
    for day, group in groupby(records(), key=lambda r: r[0]):
        if day in seen:
            raise ValueError(f"Register date split across blocks: {day}")
        seen.add(day)
        block = list(group)
        names = Counter(judge.normalize(name) for _, name, _ in block)
        body, urls = [], {}
        for _, name, record in block:
            if names[judge.normalize(name)] > 1:
                name += f"〔行順{record['row_order']}〕"
            if name in urls:
                raise ValueError(f"Repeated register row: {day} {name}")
            urls[name] = record["source_url"]
            body.append([entry["lg_code"], day.isoformat(), name, "", count(record["population_total"]),
                         count(record["household_total"]), entry["license"]])
        result = judge.judge(item, item["columns"], {}, [header, *body], entry["lg_code"], "", today)
        if len(result.rows) != len(body):
            raise ValueError(f"Register row count changed: {day}")
        for row in result.rows:
            row["_source_url"] = urls[row["area_name"]]
            for field in ("population", "households"):
                if row[field] == "":
                    row[field] = None
        output.extend(result.rows)
        issues.extend(result.issues)
        if newest is None or day > newest:
            newest = day
            source = catalog.Source(entry["title"], day.isoformat(), next(iter(urls.values())),
                                    "NDJSON", "", entry["page_url"], entry["license"])
    if newest is None:
        raise ValueError(f"No matching town rows for {entry['lg_code']}")
    return source, judge.Result(issues, result.header, output)


def build(entry: dict, item: dict, today: date) -> tuple[catalog.Source, judge.Result]:
    if entry.get("register_project"):
        return register_history(entry, item, today)
    if entry.get("book_portal"):
        return book_history(entry, item, today)
    if entry.get("history"):
        return history(entry, item, today)
    selected = latest(entry, today)
    observations.stage("download", selected.source.url)
    data = release_bytes(selected.source.url, same_origin=not entry.get("redirects"))
    if entry.get("dated_sha256") and hashlib.sha256(data).hexdigest() != entry["dated_sha256"]:
        raise ValueError("Undated population file changed; verify the reference date")
    if "companion" in entry:
        data = join_companion(entry, selected, data, today)
    observations.stage("parse")
    if entry.get("all_periods"):
        return selected.source, all_periods(entry, item, selected, data, today)
    if entry.get("latest_period"):
        selected = replace(selected, reference_date=file_period(entry, data))
    if entry.get("date_from_body"):
        selected = replace(selected, reference_date=body_date(entry, data))
    return selected.source, normalize_snapshot(entry, item, selected, data, today)


def annual_district_rows(entry: dict, tables: list[list[list[str]]]) -> list[list[str]]:
    """Align annual population, household and mean household size by district and year."""
    population, households, averages = tables
    if len(population) < 4 or any(t[:3] != population[:3] for t in tables[1:]):
        raise ValueError("District workbook headers differ")
    header = population[0]
    years = header[5:]
    if (not years or not all(re.fullmatch(r"\d{4}", y) for y in years)
            or years != sorted(set(years)) or header[0] != "#property"):
        raise ValueError("Invalid year columns")
    output = [["基準日", "地区", "人口", "世帯数"]]
    seen = set()
    for people, homes, means in zip(population[3:], households[3:], averages[3:], strict=True):
        if (not all(len(r) == len(header) for r in (people, homes, means))
                or people[:5] != homes[:5] or people[:5] != means[:5]
                or people[1] != entry["lg_code"] or not people[2] or people[2] in seen):
            raise ValueError("Missing, repeated or mismatched district")
        name = people[2]
        seen.add(name)
        for i, year in enumerate(years, 5):
            day = date(int(year), entry["month"], 1)
            if not re.fullmatch(r"\d+(?:\.\d{1,2})?", means[i]):
                raise ValueError("Invalid household average")
            if not people[i].isdigit() or not homes[i].isdigit():
                raise ValueError("Invalid annual district count")
            n, h = int(people[i]), int(homes[i])
            # Compare in hundredths, allowing rounding by half a unit in the last place.
            whole, _, fraction = means[i].partition(".")
            average = int(whole) * 100 + int(fraction.ljust(2, "0"))
            valid = abs(n * 100 - h * average) * 2 <= h if h else n == average == 0
            if not valid and entry.get("average_exceptions", {}).get(day, {}).get(name) != [n, h, means[i]]:
                raise ValueError(f"Household average differs for {name} on {day}")
            output.append([day.isoformat(), name, people[i], homes[i]])
    return output


def all_periods(entry: dict, item: dict, selected: Snapshot, data: bytes, today: date) -> judge.Result:
    """Partition one cumulative release once, then validate each date independently."""
    rows = read_rows(entry, data, selected.source.format)
    if patterns := entry.get("annual_district_files"):
        tables = [rows]
        for pattern in patterns:
            companion = latest(entry | {"file_link": pattern}, today)
            raw = release_bytes(companion.source.url, same_origin=True)
            tables.append(read_rows(entry, raw, companion.source.format))
        rows = annual_district_rows(entry, tables)
    head, columns = locate(entry, rows, selected.source.url)
    keys = [column(k, columns) for k in cells(entry["row_date"])]
    groups = defaultdict(list)
    for row in rows[head+1:]:
        if not any(v.strip() for v in row):
            continue
        if entry.get("skip_short_rows") and len(row) < len(rows[head]) and len(row) == 2 and row[1].startswith("Ver"):
            continue
        day = period_of(entry, row, keys) if len(row) > max(keys) else None
        if day is None:
            raise ValueError(f"Missing reference date in {selected.source.url}")
        if day <= today:
            groups[day].append(row)
    for day in entry.get("conflicting_dates", []):
        # Do not choose between two incompatible totals for a known mislabelled date.
        names = column(entry["fields"]["area_name"], columns)
        totals = {tuple(row) for row in groups.get(day, []) if row[names] == entry["total_row"]}
        if len(totals) > 1:
            del groups[day]
    if not groups:
        raise ValueError(f"No dated population records for {entry['lg_code']}")
    issues, output = [], []
    for day, group in sorted(groups.items()):
        snapshot = replace(selected, reference_date=day)
        result = normalize_snapshot(entry, item, snapshot, data, today, parsed=rows[:head+1] + group)
        output.extend(result.rows)
        issues.extend(result.issues)
    return judge.Result(issues, result.header, output)


def normalize_snapshot(entry: dict, item: dict, selected: Snapshot, data: bytes, today: date, *,
                       parsed: list[list[str]] | None = None) -> judge.Result:
    rows = snapshot_rows(entry, selected, data, parsed=parsed)
    observations.stage("normalize")
    result = judge.judge(item, item["columns"], {}, rows, entry["lg_code"], selected.source.modified, today)
    if len(result.rows) != len(rows) - 1:
        raise ValueError(f"Population validation did not retain every row: {selected.source.url}")
    if entry.get("masked_counts") or entry.get("empty_households_at_zero"):
        for row in result.rows:
            for key in ("population", "households"):
                if row[key] == "":
                    row[key] = None
    return result
