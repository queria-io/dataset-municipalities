"""Build one municipality's or prefecture's dataset. Run in cities/<dataset>/ or
prefectures/<dataset>/ (its main.py runs this).

1. Find each item's file in the municipality's catalog and download it
2. Judge it against the definition (municipalities/judge.py) and fix what can be fixed
3. Write build/ods_<item>.parquet and build/checks_<table>.parquet
4. Copy the municipality's rows of municipal_notices (tenders, proposals, subsidies) to
   build/notices_notice.parquet (NOTICES_CATALOG changes where it is read, for a local trial)
5. Build the tables with dbt (models/ods, models/checks, models/notices)
"""

import csv
import hashlib
import json
import logging
import os
import re
import subprocess
import time
import tempfile
from collections import Counter
from collections.abc import Iterable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, replace
from datetime import date
from pathlib import Path

import duckdb
import yaml
from dbt.cli.main import dbtRunner

from municipalities import (
    catalog,
    dms,
    file_dates,
    gsi_evacuation,
    hokkaido_hospital,
    hokkaido_tables,
    html_inventory,
    id_history,
    judge,
    land_number_crosswalk,
    license_lookup,
    monthly,
    national_keys,
    notices,
    observations,
    operation_changes,
    operation_signals,
    owner_checks,
    ownership,
    rejected_sources,
    roadside_land_value,
    parcel,
    polling_place,
    prefecture_layouts,
    private_home,
    private_owner,
    published,
    read,
    readability,
    registry,
    tky2jgd,
    town_population,
    versions,
)

logging.basicConfig(level=logging.INFO, format="%(message)s", force=True)
log = logging.getLogger(__name__)

ROOT = Path(__file__).resolve().parent.parent
BUILD = Path("build")
NOTICES_CATALOG = os.environ.get(
    "NOTICES_CATALOG", "ducklake:https://data.queria.io/datasets/queria/municipal_notices/metadata.db"
)
# The rows of a table file kept as they were read, for a preview beside the aligned table
ORIGINAL_ROWS = 50
# The formats whose rows are the file's own. The rows of a GeoJSON file are a table built from it
ORIGINAL_FORMATS = {"CSV", "XLSX", "XLS"}


@dataclass(frozen=True)
class ReadFile:
    """A table file read for an item: its format, its bytes and its rows as read."""
    format: str
    data: bytes
    rows: list[list[str]]


def load_items() -> list[dict]:
    return [
        item | {"columns": list(csv.DictReader(open(ROOT / f"items/{item['id']}.columns.csv")))}
        for item in registry.items(catalog_only=True)
    ]


def load_labels() -> dict[str, dict]:
    return {label["code"]: label for label in yaml.safe_load((ROOT / "labels.yml").read_text())}


def load_aliases() -> dict[str, str]:
    return yaml.safe_load((ROOT / "items/aliases.yml").read_text())


def municipality(dataset: str) -> dict:
    return next(m for m in registry.targets() if m["dataset"] == dataset)


def message(label: dict, issue: judge.Issue) -> str:
    return label["text"].format(column=issue.column, original=issue.original, count=issue.count,
                                date=issue.original, present=issue.original)


def listed_source(entry: dict) -> catalog.Source:
    """A file the item names in items.yml (sources, exclude) instead of finding it in the catalog."""
    return catalog.Source(package_title=entry.get("title", ""), resource_name=entry.get("title", ""),
                          url=entry.get("url") or entry["page_url"], format=entry.get("format", ""),
                          modified=entry.get("modified", ""), page_url=entry["page_url"],
                          license=entry.get("license", ""))


@contextmanager
def previous_build() -> Iterator[duckdb.DuckDBPyConnection]:
    """A connection with the last published version attached as previous."""
    work, data_path = (os.environ[name].replace("'", "''") for name in ("FDL_WORKING", "FDL_DATA_PATH"))
    with duckdb.connect() as con:
        con.execute("LOAD ducklake; LOAD sqlite; INSTALL httpfs; LOAD httpfs")
        con.execute(f"ATTACH 'ducklake:{work}' AS previous (DATA_PATH '{data_path}', "
                    "OVERRIDE_DATA_PATH true, META_TYPE 'sqlite', READ_ONLY)")
        yield con


@dataclass(frozen=True)
class Carried(judge.Result):
    """The rows of the last published version, used because the file could not be downloaded this time."""


def published_item_rows(item: dict, url: str) -> list[dict]:
    """The rows published from url, for a source marked keep_published because its publisher withdrew the file
    and for one whose server does not answer.
    Fails when there are none, so the published table is never replaced with an empty one."""
    with previous_build() as con:
        available = published.columns(con, "ods", id_history.table_names(item))
        rows = [row for row in id_history.published_rows(con, "previous", item, available) or []
                if row["source_url"] == url]
    if not rows:
        raise ValueError(f"No published {item['id']} rows to keep from {url}")
    return [{column["name"]: row[column["name"]] for column in item["columns"]}
            | ({"national_key": row["national_key"]} if "national_key" in row else {})
            | {"_source_url": url, "_fixes": row["corrections"]} for row in rows]


def carry_checks(items: list[str]) -> None:
    """Replace the checks of the items with those of the last published version, which judged the same rows."""
    if not items:
        return
    with previous_build() as con:
        for check in ("source", "issue", "coverage", "readability", "readability_rule", "readability_violation",
                      "original_rows"):
            file = BUILD / f"checks_{check}.parquet"
            con.execute("CREATE OR REPLACE TEMP TABLE merged AS SELECT * FROM read_parquet(?) "
                        "WHERE NOT list_contains(?, item)", [str(file), items])
            columns = [name for name, *_ in con.execute("DESCRIBE merged").fetchall()]
            selection = ", ".join("local_government_code" if name == "lg_code" else f'"{name}"' for name in columns)
            con.execute(f"INSERT INTO merged SELECT {selection} FROM previous.checks.{check} "
                        "WHERE list_contains(?, item)", [items])
            con.execute(f"COPY merged TO '{file}' (FORMAT parquet)")


def download_parcel_input(entry: dict, format: str) -> bytes:
    data = read.download(entry["url"], format)
    if "sha256" in entry and hashlib.sha256(data).hexdigest() != entry["sha256"]:
        raise ValueError(f"Parcel file checksum changed: {entry['url']}")
    return data


def load_parcel_towns(layout: dict, data: bytes = b"") -> None:
    if "towns" not in layout:
        return
    t = layout["towns"]
    if "names" in t:
        layout["towns"] = t["names"]
        return
    if "file" in t:
        towns_data = (ROOT / "items" / t["file"]).read_bytes()
    elif "url" in t:
        towns_data = download_parcel_input(t, t["format"])
    else:
        towns_data = data
    layout["towns"] = parcel.town_names(towns_data, t["format"], t["code"], t["name"],
                                        member=t.get("member", ""), layer=t.get("layer", ""),
                                        code_width=layout.get("town_code_width", 0),
                                        sheet=t.get("sheet", ""), repeated_columns=t.get("repeated_columns", False),
                                        quoted_lines=t.get("quoted_lines", False), field_names=t.get("field_names"),
                                        strict_codes=bool(layout.get("town_chiban_separator")
                                                          or layout.get("compound_town_code_widths")))
    if suffix_sheet := t.get("suffix_sheet"):
        suffixes = parcel.town_names(towns_data, t["format"], t["code"], t["name"], sheet=suffix_sheet,
                                     code_width=layout.get("town_code_width", 0))
        suffixes[""] = ""
        layout["towns"] = {(code, suffix_code): name + suffix
                           for code, name in layout["towns"].items() for suffix_code, suffix in suffixes.items()}



def judge_parcel_parts(item: dict, source: catalog.Source, publisher: str, layout: dict,
                       parts: list[dict], crs: str = "") -> judge.Result:
    """Build a complete parcel map from its required ZIPs, preserving each row's source."""
    layout = dict(layout)
    shared_towns = "url" in layout.get("towns", {})
    if shared_towns:
        load_parcel_towns(layout)
    if parameter_file := layout.get("patchjgd_parameters"):
        layout["patchjgd_parameters"] = (ROOT / "items" / parameter_file).read_bytes()
    rows, issues = [], []
    for part in parts:
        url = part["url"]
        prefixes = tuple(part.get("town_prefixes", ()))
        if not prefixes and (prefix := part.get("town_prefix")):
            prefixes = (prefix,)
        if (not prefixes or "invalid_parcels" in part) and not part.get("sha256"):
            raise ValueError(f"Parcel parts without town prefixes or with invalid parcels require a checksum: {url}")
        data = download_parcel_input(part, source.format)
        if member := part.get("archive_member"):
            data = parcel.zip_member(data, member)
        overrides = part.get("layout", {})
        part_layout = layout | overrides
        if not shared_towns or "towns" in overrides:
            load_parcel_towns(part_layout, data)
        result = parcel.judge(item, data, source.format, publisher, crs, part_layout)
        if (not result.rows
                or any(not row["町字"] for row in result.rows)
                or (prefixes and any(row["町字"] in prefixes or not row["町字"].startswith(prefixes)
                                    for row in result.rows))
                or any(not any(row["町字"].startswith(prefix) for row in result.rows) for prefix in prefixes)):
            raise ValueError(f"Missing parcel rows or town/shape values for {', '.join(prefixes) or publisher}: {url}")
        part_rows = result.rows
        if "invalid_parcels" in part:
            import numpy as np
            import shapely

            valid_rows, invalid = [], []
            batch_size = part_layout.get("shapefile_batch_size", len(part_rows))
            for start in range(0, len(part_rows), batch_size):
                batch = part_rows[start:start + batch_size]
                wkt = np.asarray([row["形状"] or None for row in batch], dtype=object)
                shapes = shapely.from_wkt(wkt)
                types = shapely.get_type_id(shapes)
                polygons = (types == shapely.GeometryType.POLYGON) | (types == shapely.GeometryType.MULTIPOLYGON)
                validity = polygons & shapely.is_valid(shapes) & ~shapely.is_empty(shapes)
                for row, valid in zip(batch, validity, strict=True):
                    if valid:
                        valid_rows.append(row)
                    else:
                        invalid.append([row["町字"], row["地番"]])
            if sorted(invalid) != sorted(part["invalid_parcels"]):
                raise ValueError(f"Unexpected invalid parcel keys: {url}")
            part_rows = valid_rows
            if invalid:
                issues.append(judge.Issue("parcel_invalid_shape_excluded", column="形状", original=url,
                                          count=len(invalid)))
        if any(not (row["形状"] or "").startswith(("POLYGON (", "MULTIPOLYGON (")) for row in part_rows):
            raise ValueError(f"Missing parcel rows or town/shape values for {', '.join(prefixes) or publisher}: {url}")
        if part.get("deduplicate_rows"):
            unique_rows = {}
            for row in part_rows:
                key = (row["町字"], row["地番"], row["形状"])
                unique_rows.setdefault(key, row)
            if duplicates := len(part_rows) - len(unique_rows):
                issues.append(judge.Issue("duplicate_row", count=duplicates, fixed=True))
            part_rows = list(unique_rows.values())
        for row in part_rows:
            row["_source_url"] = url
        rows.extend(part_rows)
        issues.extend(result.issues)
        log.info("%s: %d parcels from %s", ", ".join(prefixes) or publisher, len(part_rows), url)
    if not rows:
        raise ValueError(f"No parcel rows after combining the files for {publisher}")
    return judge.Result(issues, [c["name"] for c in item["columns"]], rows)


def filter_source_rows(rows: list[list[str]], rule: dict) -> list[list[str]]:
    """Select one municipality from a shared file before assigning municipal keys."""
    column, value = rule["column"], rule["value"]
    if not column or not value or not rows or rows[0].count(column) != 1:
        raise ValueError("Expected one municipality column in the shared file header")
    index = rows[0].index(column)
    selected = [row for row in rows[1:] if len(row) > index and row[index] == value]
    if not selected:
        raise ValueError("No matching municipality in the shared file")
    return [rows[0], *selected]


def combine_files(parts: list[tuple[str, judge.Result]]) -> judge.Result:
    """One result for an item its publisher splits into several files. The same issue is counted once,
    over all of them. A file without rows would silently drop part of the item, so it fails."""
    if empty := [url for url, result in parts if not result.rows]:
        raise ValueError(f"No standard rows in part of the item: {', '.join(empty)}")
    counts = Counter()
    for _, result in parts:
        for issue in result.issues:
            counts[replace(issue, count=0)] += issue.count
    return judge.Result([replace(issue, count=count) for issue, count in counts.items()], parts[0][1].header,
                        [row | {"_source_url": url} for url, result in parts for row in result.rows])


def judge_rows(item: dict, aliases: dict[str, str], rows: list[list[str]], publisher: str,
               modified: str, today: date, *, layout: str = "", **options) -> judge.Result:
    """Judge a table as published. A reviewed layout supplies the corrected rows separately."""
    result = judge.judge(item, item["columns"], aliases, rows, publisher, modified, today, **options)
    if layout not in polling_place.LAYOUTS:
        return result
    arranged = judge.judge(item, item["columns"], aliases, polling_place.LAYOUTS[layout](rows),
                           publisher, modified, today).rows
    if not arranged:
        raise ValueError(f"No standard rows after rearranging {layout}")
    # Rows of another unit can differ only in the columns that the layout reads
    issues = [i for i in result.issues if i.label != "duplicate_row"]
    return judge.Result(issues + [judge.Issue("rearranged_layout", count=len(arranged), fixed=True)],
                        result.header, [r | {"_fixes": [*r["_fixes"], "rearranged_layout"]} for r in arranged])


def judge_item(m: dict, item: dict, today: date, files: dict[str, ReadFile] | None = None,
               ) -> tuple[catalog.Source | None, judge.Result | None]:
    """The item's file and the result of judging it. files gets a table file read here, by item,
    for scoring its machine readability and keeping its first rows as they were read."""
    names = [c["name"] for c in item["columns"]]
    excluded = {e["lg_code"]: e for e in item.get("exclude", [])}
    if m["lg_code"] in excluded:
        e = excluded[m["lg_code"]]
        return listed_source(e), judge.Result([judge.Issue("license_restricted", original=e["reason"])], names, [])
    if item.get("kind") == "land_number_crosswalk":
        entries = [entry for entry in item["sources"] if entry["lg_code"] == m["lg_code"]]
        rows = []
        for entry in entries:
            observations.stage("download", entry["url"])
            data = read.download(entry.get("download_url", entry["url"]), entry["format"])
            observations.stage("normalize")
            result = land_number_crosswalk.records(entry, data, names)
            rows.extend(row | {"_source_url": entry["url"]} for row in result.rows)
        return listed_source(entries[0]), judge.Result([], names, rows)
    if item.get("kind") == "roadside_land_value":
        entries = [entry for entry in item["sources"] if entry["lg_code"] == m["lg_code"]]
        rows = []
        for index, entry in enumerate(entries):
            if index:
                time.sleep(2)
            observations.stage("download", entry["url"])
            data = read.download(entry["url"], entry["format"])
            observations.stage("normalize")
            result = roadside_land_value.records(entry, data, names)
            rows.extend(row | {"_source_url": entry["url"]} for row in result.rows)
        return listed_source(entries[0]), judge.Result([], names, rows)
    listed = {s["lg_code"]: s for s in item.get("sources", [])}
    if item.get("kind") == "town_population":
        return town_population.build(listed[m["lg_code"]], item, today)
    entry = listed.get(m["lg_code"], {})
    if entry.get("keep_published"):
        observations.stage("normalize")
        return listed_source(entry), judge.Result([], names, published_item_rows(item, entry["url"]))
    if "care_addresses" in entry:
        source = hokkaido_tables.care_source(entry["page_url"])
    else:
        source = file_dates.enrich(m["lg_code"], listed_source(entry)) if entry else find(m, item)
    if (item["id"] == "hospital" and m["lg_code"] in item.get("hokkaido_directory", ())
            and (source is None or source.page_url == hokkaido_hospital.PAGE)):
        return hokkaido_hospital.build(m, item, load_aliases() | item.get("aliases", {}), today)
    if source is None:
        return None, None
    mismatched_file = not (ownership.matches_file(m["lg_code"], source.url)
                           and ownership.matches_file(m["lg_code"], source.resource_name))
    if (rejected_sources.misassigned(m["lg_code"], item["id"], source.url, 0)
            or not ownership.matches_file(m["lg_code"], source.page_url)
            or not ownership.matches_label(m["lg_code"], source.package_title)
            or (mismatched_file and ("ods_no" not in item or source.format not in catalog.READABLE))):
        log.warning("%s %s: skipped a source belonging to another publisher", m["lg_code"], item["id"])
        observations.reject_publisher()
        return None, None
    observations.stage("download", source.url)
    if item.get("kind") == "parcel_map":
        if (issue := parcel.license_issue(source.license)) is not None:
            return source, judge.Result([issue], names, [])
        if source.format not in parcel.VECTOR:
            return source, parcel.judge(item, b"", source.format, m["lg_code"])
        layout = next((dict(x) for x in item.get("layouts", []) if x["lg_code"] == m["lg_code"]), {})
        entry = listed.get(m["lg_code"], {})
        if parts := entry.get("parts"):
            # Let the build fail before overwriting a complete table if any part is missing.
            return source, judge_parcel_parts(item, source, m["lg_code"], layout, parts, entry.get("crs", ""))
        if annotation_sources := entry.get("parcel_annotation_sources"):
            inputs = []
            for index, part in enumerate((entry, annotation_sources["points"], annotation_sources["leaders"])):
                if not part.get("sha256"):
                    raise ValueError(f"Parcel annotation archives require a checksum: {part['url']}")
                if index:
                    time.sleep(1)
                inputs.append(download_parcel_input(part, source.format))
            load_parcel_towns(layout)
            result = parcel.judge_parcel_annotation_archives(
                item, *inputs, m["lg_code"], entry["crs"], layout,
            )
            if not result.rows:
                raise ValueError(f"No numbered parcels in the configured annotation archives: {source.url}")
            return source, result
        if sidecars := entry.get("shapefile_sidecars"):
            # A missing component must not overwrite a published parcel table with empty rows.
            crs = entry.get("crs", "")
            data = read.download_shapefile(source.url, sidecars, entry["shapefile_checksums"],
                                           allow_without_prj=bool(crs))
            load_parcel_towns(layout, data)
            observations.stage("normalize")
            result = parcel.judge(item, data, source.format, m["lg_code"], crs, layout)
            if not result.rows or any(not row["町字"] or not row["形状"] for row in result.rows):
                raise ValueError(f"Missing parcel rows or town/shape values in the Shapefile at {source.url}")
            return source, result
        archive_member = entry.get("archive_member")
        try:
            data = read.download(source.url, source.format)
            observations.stage("parse")
            if archive_member:
                data = parcel.zip_member(data, archive_member)
            load_parcel_towns(layout, data)
            observations.stage("normalize")
            result = parcel.judge(item, data, source.format, m["lg_code"], entry.get("crs", ""), layout)
            if archive_member and not result.rows:
                raise ValueError(f"No parcel rows in {archive_member}: {source.url}")
            if layout.get("town_chiban_separator") and not result.rows:
                raise ValueError("No numbered parcels in the configured combined town and lot layer")
            if entry and not result.rows:
                raise ValueError("No parcel rows in the configured file")
            return source, result
        except Exception as e:
            if (entry or layout.get("point_layer") or layout.get("town_chiban_separator")
                    or catalog.refuses(m.get("portal", ""), e)):
                # A broken configured source must not replace the published parcel table.
                log.error("%s: %s not read (%s)", item["id"], source.url, e)
                raise
            log.warning("%s: %s not read (%s)", item["id"], source.url, e)
            return source, judge.Result([judge.Issue("unreachable", original=_reason(e))], names, [])
    if item["id"] == "open_data_list" and entry.get("harp_inventory"):
        return source, html_inventory.harp_inventory(item, entry)
    if item["id"] == "open_data_list" and entry.get("inventory_heading"):
        return source, html_inventory.records(item, listed[m["lg_code"]], source)
    if source.format in catalog.DOCUMENT:
        # Read by people, not judged against the columns
        return source, judge.Result([judge.Issue("document_only", original=source.format)], names, [])
    gsi_source = gsi_evacuation.municipality_prefix(source.url)
    try:
        data = read.download(source.url, source.format)
        if member := entry.get("archive_member"):
            data = parcel.zip_member(data, member)
        if "care_addresses" in entry:
            table = hokkaido_tables.care_table(data, tuple(entry["care_addresses"]))
        elif source.format == "HTML":
            table = read.read(data, source.format, html_header=entry["html_header"])
        elif "delimiter" in entry:
            table = read.read(data, source.format, delimiter=entry["delimiter"])
        elif sheet := entry.get("sheet"):
            table = read.read(data, source.format, sheet=sheet)
        else:
            table = read.read(data, source.format)
        if "layout" in entry and entry["layout"] not in polling_place.LAYOUTS:
            table = read.Table(hokkaido_tables.select(table.rows, entry["layout"]), table.encoding)
    except Exception as e:  # a broken link or a file no reader understands is judged, not fatal
        if catalog.refuses(m.get("portal", ""), e):
            raise  # Every other file would be refused too. The published version is kept
        if mismatched_file:
            observations.reject_publisher()
            return None, None
        if isinstance(e, read.GsiUnavailable):
            # One server holds these files for every municipality, so its outage must not stop their other items.
            kept = Carried([], names, published_item_rows(item, source.url))
            log.warning("%s: %s not read (%s). The published rows are kept", item["id"], source.url, e)
            return source, kept
        if (entry.keys() & {"archive_member", "row_filter", "delimiter", "care_addresses", "layout", "additional_urls", "previous_months",
                            "empty_row_metadata", "wrong_codes"}
                or entry.get("prefecture_layout")
                or (entry and isinstance(e, read.EmptyResponse))
                or ((gsi_source or source.format == "HTML") and m["lg_code"] in listed)):
            raise  # A broken configured source must not replace the published data.
        log.warning("%s: %s not read (%s)", item["id"], source.url, e)
        return source, judge.Result([judge.Issue("unreachable", original=_reason(e))],
                                    [c["name"] for c in item["columns"]], [])
    rows = filter_source_rows(table.rows, entry["row_filter"]) if "row_filter" in entry else table.rows
    # A configured source can refine its own columns without affecting other sources.
    observations.stage("normalize")
    aliases = load_aliases() | item.get("aliases", {}) | listed.get(m["lg_code"], {}).get("aliases", {})
    if gsi_source:
        # The GSI common ID identifies the facility. NO is just the row number.
        aliases = gsi_evacuation.ALIASES | aliases
    header_at = judge.find_header(rows, item["columns"], aliases, item=item)
    selected = ownership.select_rows(m["lg_code"], rows, header_at, aliases | item.get("alternate_headers", {}),
                                     require_match=mismatched_file)
    if selected is not rows:
        log.info("%s %s: selected %d of %d lines by publisher", m["lg_code"], item["id"], len(selected), len(rows))
        if not selected:
            observations.reject_publisher()
            return None, None
    elif files is not None:
        # A preview or readability report on the entire regional file would
        # attribute other publishers' records to this municipality.
        files[item["id"]] = ReadFile(source.format, data, rows)
    if pair := entry.get("coordinate_headers"):
        if len(pair) != 2 or [aliases.get(h) for h in pair] != ["緯度", "経度"]:
            raise ValueError("Expected explicit latitude and longitude aliases")
        item = item | {"coordinate_headers": pair}
    if summaries := entry.get("summary_rows"):
        item = item | {"summary_rows": summaries}
    if entry.get("polling_coordinates"):
        item = item | {"polling_coordinates": True}
    if entry.get("continued_names"):
        item = item | {"continued_names": True}
    item = item | {key: entry[key] for key in ("empty_row_metadata", "wrong_codes") if key in entry}
    layout = entry.get("layout", "")
    result = judge_rows(item, aliases, selected, m["lg_code"], source.modified, today, layout=layout,
                        inspect_inventory=observations.record_file_list)

    def rearranged(data, original, measured):
        arranged = prefecture_layouts.arrange(m["lg_code"], item["id"], data, original)
        fixed = judge_rows(item, aliases, arranged, m["lg_code"], source.modified, today)
        if not fixed.rows:
            raise ValueError("No rows after rearranging the prefecture file")
        issues = measured.issues + [judge.Issue("rearranged_layout", count=len(fixed.rows), fixed=True)]
        return judge.Result(issues, fixed.header,
                            [r | {"_fixes": [*r["_fixes"], "rearranged_layout"]} for r in fixed.rows])

    if entry.get("prefecture_layout"):
        result = rearranged(data, selected, result)
    if "previous_months" in entry:
        if (entry.keys() & {"additional_urls", "row_filter", "layout", "delimiter", "sheet", "prefecture_layout"}
                or source.format != "CSV"):
            raise ValueError("Expected monthly CSV files with a common header")
        parts = [(source.url, result)]
        for url in monthly.previous_urls(entry):
            if not ownership.matches_file(m["lg_code"], url):
                raise ValueError("Unexpected publisher in monthly URL")
            time.sleep(1)
            observations.stage("download", url)
            data = read.download(url, source.format)
            observations.stage("normalize")
            previous = read.read(data, source.format).rows
            if not rows:
                raise ValueError("Missing monthly header")
            ignored = set(entry.get("monthly_extra_columns", []))
            if ignored.intersection(rows[0]) or any(h in aliases or h in names for h in ignored):
                raise ValueError("Monthly extra columns must be unmapped and absent from the latest file")
            if (not previous or [h for h in previous[0] if h not in ignored] != rows[0] or header_at != 0):
                raise ValueError(f"Unexpected monthly header: {url}")
            selected = ownership.select_rows(m["lg_code"], previous, 0, aliases | item.get("alternate_headers", {}))
            parts.append((url, judge.judge(item, item["columns"], aliases, selected, m["lg_code"], "", today)))
        combined = combine_files(parts)
        result = replace(combined, rows=monthly.distinct_rows(combined.rows, combined.header))
    elif urls := entry.get("additional_urls"):
        parts = [(source.url, result)]
        for url in urls:
            time.sleep(1)
            observations.stage("download", url)
            data = read.download(url, source.format)
            observations.stage("normalize")
            original = read.read(data, source.format).rows
            part = judge_rows(item, aliases, original, m["lg_code"], source.modified, today, layout=layout)
            if entry.get("prefecture_layout"):
                part = rearranged(data, original, part)
            parts.append((url, part))
        result = combine_files(parts)
    if "row_filter" in entry and not result.rows:
        raise ValueError("No standard rows after filtering the shared file")
    if "empty_row_metadata" in entry and not result.rows:
        raise ValueError(f"No data rows in the configured file: {source.url}")
    if "delimiter" in entry and not result.rows:
        raise ValueError(f"No standard rows in the configured delimited file: {source.url}")
    if source.format == "HTML" and not result.rows:
        raise ValueError(f"No standard rows in the configured HTML table: {source.url}")
    if gsi_source and m["lg_code"] in listed and not result.rows:
        raise ValueError(f"No standard evacuation site rows in the configured GSI CSV: {source.url}")
    # Derive identifiers from the source coordinates before changing their notation or datum.
    key_issues = national_keys.assign(item, m["lg_code"], result.rows)
    in_degrees, issues = dms.convert_rows(result.rows, m["lg_code"])
    result = judge.Result(result.issues + issues, result.header, in_degrees)
    if parameters := entry.get("tky2jgd_parameters"):
        converted, issues = tky2jgd.convert_rows(result.rows, (ROOT / "items" / parameters).read_bytes(),
                                                 item["row_name"], entry.get("tky2jgd_unconverted", ()),
                                                 entry.get("tky2jgd_only", ()), entry.get("tky2jgd_codes", ()),
                                                 entry.get("tky2jgd_dms_only", False))
        result = judge.Result(result.issues + issues, result.header, converted)
    return source, judge.Result(result.issues + key_issues, result.header, result.rows)


def stage(source: catalog.Source | None, issues: list[judge.Issue], labels: dict[str, dict]) -> int:
    """The stage of the item. A document taken when there was no table leaves it at 0."""
    judged = source is not None and not any(i.label == "document_only" for i in issues)
    return judge.stage(judged, issues, labels)


def write_readability(lg_code: str, urls: dict[str, str], files: dict[str, ReadFile]) -> None:
    """checks.readability (a file and a level), checks.readability_rule (a file and a rule) and
    checks.readability_violation (a place in a file where a rule is broken)."""
    levels, rules, violations = [], [], []
    for item, file in files.items():
        score = readability.score(file.data, file.format)
        if score is None:
            continue
        levels += [[lg_code, item, urls[item], text(x.level), text(x.score), text(x.passed), text(x.total),
                    text(x.not_run), text(x.forced_zero).lower()] for x in score.levels]
        rules += [[lg_code, item, urls[item], r.rule_id, text(r.level), text(r.run).lower(),
                   text(r.passed).lower(), r.severity, text(r.violations)] for r in score.rules]
        owners = owner_checks.columns(file.rows) if item == private_owner.ITEM else None
        by_sheet = {}
        if owners is not None and file.format == "XLSX":
            sheets = {v.sheet for v in score.violations if v.sheet and ("'" in v.description or '"' in v.description)}
            by_sheet = owner_checks.sheet_columns(file.data, sheets)
        violations += [[lg_code, item, urls[item], v.rule_id, v.sheet, v.cell_range,
                        owner_checks.hide_quoted(by_sheet.get(v.sheet, owners), v.cell_range, v.description)
                        if owners is not None
                        else private_home.hide_quoted(item, v.description)]
                       for v in score.violations]
    write_parquet("checks_readability", ["lg_code", "item", "url", "level", "score", "passed", "total",
                                         "not_run", "forced_zero"], levels)
    write_parquet("checks_readability_rule", ["lg_code", "item", "url", "rule_id", "level", "run", "passed",
                                              "severity", "violations"], rules)
    write_parquet("checks_readability_violation", ["lg_code", "item", "url", "rule_id", "sheet", "cell_range",
                                                   "description"], violations)


def write_original_rows(lg_code: str, urls: dict[str, str], files: dict[str, ReadFile]) -> None:
    """checks.original_rows: the first rows of each table file as they were read, before the header
    was looked for or the columns were aligned, so that a reader can compare them with the aligned table.
    Names in private homes and cultural property owner columns are left out."""
    rows = []
    for item, file in files.items():
        if file.format not in ORIGINAL_FORMATS:
            continue
        preview = file.rows[:ORIGINAL_ROWS]
        owners = owner_checks.columns(preview) if item == private_owner.ITEM else None
        for n, cells in enumerate(preview, 1):
            masked = (owner_checks.hide_cells(owners, n, cells) if owners is not None
                      else private_home.hide_cells(item, cells))
            rows.append([lg_code, item, urls[item], text(n), masked])
    write_parquet("checks_original_rows", ["lg_code", "item", "url", "row_number", "cells"], rows,
                  lists=("cells",))


def find(m: dict, item: dict) -> catalog.Source | None:
    """The item's file in the catalog, among the packages of the organizations (a prefecture has several)."""
    if not m["portal"]:
        return None
    orgs = m["portal_organization"].split("|")
    # Several organizations: CKAN lists them together; the others are searched once and the packages kept by publisher
    together = len(orgs) == 1 or catalog.kind(m["portal"]) == "ckan"
    packages = (catalog.packages(m["portal"], m["portal_organization"], item) if together else
                [p for p in catalog.packages(m["portal"], "", item) if p.organization in orgs])
    offered = [p for p in packages if p.resources]
    # DataEye's search takes the organization with its departments, which have their own ids
    departments = len(orgs) == 1 and catalog.kind(m["portal"]) == "dataeye"
    scoped = [p for p in offered if departments or not orgs[0] or not p.organization or p.organization in orgs]
    packages = catalog.owned_by(m["lg_code"], scoped)
    if not packages and "ods_no" in item and catalog.kind(m["portal"]) not in ("site", "harp"):
        # Some publishers reuse a template file name. The rows must independently
        # identify the issuer before accepting a file named with a different code.
        packages = catalog.owned_by(m["lg_code"], scoped, verify_rows=True)
    if offered and not packages:
        observations.reject_publisher()
    if registry.is_prefecture(m["lg_code"]):
        # A prefecture's files split by municipality (items.yml sources) are in the municipalities' datasets
        theirs = {s.get("page_url") for s in item.get("sources", [])}
        packages = [p for p in packages if p.page_url not in theirs]
    return catalog.choose(item, packages)


def _reason(e: Exception) -> str:
    code = getattr(e, "code", None)
    return f"HTTP {code}" if isinstance(code, int) else type(e).__name__


def write_parquet(name: str, columns: list[str], rows: Iterable[list],
                  lists: tuple[str, ...] = ("直した箇所",)) -> None:
    """Write rows of strings (lists for the columns in lists) with every column named.
    The rows go through a JSON lines file: inserting them one by one is slow for large items."""
    types = {c: "VARCHAR[]" if c in lists else "VARCHAR" for c in columns}
    spec = "{" + ", ".join(f"'{c}': '{t}'" for c, t in types.items()) + "}"
    with tempfile.NamedTemporaryFile("w", suffix=".jsonl", encoding="utf-8") as f:
        for row in rows:
            f.write(json.dumps(dict(zip(columns, row)), ensure_ascii=False) + "\n")
        f.flush()
        duckdb.connect().execute(
            f"COPY (SELECT * FROM read_json('{f.name}', format='newline_delimited', columns={spec})) "
            f"TO '{BUILD / name}.parquet' (FORMAT parquet)"
        )


def copy_notices(lg_code: str, *, required: bool = False) -> None:
    """The municipality's rows of municipal_notices; no rows when it is not built yet."""
    con = duckdb.connect()
    try:
        con.execute("INSTALL ducklake; LOAD ducklake; INSTALL httpfs; LOAD httpfs; INSTALL sqlite; LOAD sqlite")
        con.execute(f"ATTACH '{NOTICES_CATALOG}' AS municipal_notices (READ_ONLY)")
        if ("municipal_notices", "notices") in published.columns(con, "notices", ("notices",)):
            selection = "SELECT * RENAME (local_government_code AS lg_code) FROM municipal_notices.notices.notices WHERE local_government_code = ?"
        else:
            selection = "SELECT * FROM municipal_notices.main.notice WHERE lg_code = ?"
        con.execute(f"COPY ({selection}) TO '{BUILD}/notices_notice.parquet' (FORMAT parquet)", [lg_code])
    except duckdb.Error as e:
        if required:
            raise
        log.warning("municipal_notices not read (%s)", e)
        notices.write_parquet(BUILD / "notices_notice.parquet", notices.NOTICE_COLUMNS, [])


def text(value) -> str | None:
    return None if value is None else str(value)


def check_disappeared(con, checks):
    """Use the last nonempty coverage, not a catalog miss on an unchecked item."""
    if not any(check.outcome in ("empty", "not_found") for check in checks.values()):
        return
    for item, url, count in con.execute('SELECT item, url, "rows" FROM previous.checks.coverage WHERE "rows" > 0').fetchall():
        check = checks.get(item)
        if check is None or check.outcome not in ("empty", "not_found"):
            continue
        if rejected_sources.misassigned(check.code, item, url, count):
            continue
        if (url or "").startswith("https://hinanmap.gsi.go.jp/"):
            continue
        operations = operation_signals.check(item, check.outcome, {}, previous=True)
        check.emit("operations_comparison", operations=operations)


def previous_sources(con, checks) -> set[str]:
    """The items whose file the last build had. A file since known to be another publisher's is left out:
    keeping the last build for it would keep the wrong rows."""
    return {item for item, url, count in con.execute(
                'SELECT s.item, s.url, c."rows" FROM previous.checks.source AS s '
                "LEFT JOIN previous.checks.coverage AS c USING (item)").fetchall()
            if item not in checks
            or not rejected_sources.misassigned(checks[item].code, item, url, int(count or 0))}


def audit_previous_ids(dataset: str, results: list, *, read_sources: bool = False,
                       checks: dict[str, observations.Check] | None = None) -> set[str] | None:
    """Compare IDs and operational signals before dbt replaces the ODS tables."""
    work, data_path = os.environ.get("FDL_WORKING"), os.environ.get("FDL_DATA_PATH")
    if not work or not data_path or not Path(work).is_file():
        return
    candidates = [(item, source, result) for item, source, result in results
                  if result is not None and result.rows
                  and ("ods_no" in item or item["id"] == "town_population")]
    if not candidates and not read_sources and not checks:
        return
    base = versions.building() if candidates and checks else None
    metadata = ("ducklake:" + work).replace("'", "''")
    data_path = data_path.replace("'", "''")
    tables = tuple(dict.fromkeys(table for item, _, _ in candidates for table in id_history.table_names(item)))
    with duckdb.connect() as con:
        try:
            con.execute("LOAD ducklake; LOAD sqlite; INSTALL httpfs; LOAD httpfs")
            con.execute(
                f"ATTACH '{metadata}' AS previous (DATA_PATH '{data_path}', "
                "OVERRIDE_DATA_PATH true, META_TYPE 'sqlite', READ_ONLY)"
            )
            available = published.columns(con, "ods", tables) if candidates else {}
        except duckdb.Error as error:
            log.warning("%s: could not compare IDs to the previous build (%s)", dataset, error)
            return
        for item, source, result in candidates:
            try:
                if not (previous := id_history.published_rows(con, "previous", item, available)):
                    continue
                check = checks.get(item["id"]) if checks else None
                if check and any(rejected_sources.misassigned(check.code, item["id"], url, len(previous))
                                 for url in id_history.source_urls(previous)):
                    continue
                if check:
                    operations = operation_changes.check(item, previous, result.rows,
                                                         after_url=source.url if source else None)
                if not national_keys.id_fields(item):
                    if check and operations:
                        check.emit("operations_comparison", operations=operations)
                    continue
                report = id_history.compare(item, (column["name"] for column in item["columns"]),
                                            previous, result.rows, after_url=source.url if source else None)
                if check:
                    if report["compared"]:
                        operations["OP-18"] = report["renumbered"]
                    check.emit("id_comparison", operations=operations, id_compared=report["compared"],
                               id_changed=report["reassigned"], id_format_only=report["format_only"],
                               id_renumbered=report["renumbered"], id_unresolved=report["unresolved"], id_base=base)
                level = logging.WARNING if report["renumbered"] else logging.INFO
                log.log(level, "%s %s: source IDs compared=%d changed=%d renumbered=%d format_only=%d "
                        "unresolved=%d missing=%d duplicate=%d ambiguous=%d",
                        dataset, item["id"], report["compared"], report["reassigned"], report["renumbered"],
                        report["format_only"], report["unresolved"], report["missing_id"], report["duplicate_id"],
                        report["ambiguous_matches"])
            except duckdb.Error as error:
                log.warning("%s %s: could not compare IDs to the previous build (%s)", dataset, item["id"], error)

        if checks:
            try:
                check_disappeared(con, checks)
            except duckdb.Error as error:
                log.warning("%s: previous coverage unknown (%s)", dataset, error)

        if read_sources:
            try:
                return previous_sources(con, checks or {})
            except duckdb.Error as error:
                log.warning("%s: previous sources unknown (%s)", dataset, error)
        return None


def source_state(results: list, previous: set[str] | None) -> str | None:
    """Cover files found or configured here, including any that disappeared since the last build."""
    skipped = {"document_only", "not_vector", "license_unknown", "license_restricted"}
    found = set()
    attempted = set()
    complete = True
    for item, source, result in results:
        if source is None:
            continue  # An item in the search vocabulary need not have a file for this city.
        found.add(item["id"])
        labels = {issue.label for issue in result.issues} if result else set()
        if labels & skipped:
            complete = False
            continue
        attempted.add(item["id"])
        if isinstance(result, Carried) or not result or not result.rows or labels & {"unreachable", "other_format", "missing_column",
                                                    "parcel_invalid_shape_excluded", "parcel_dbf_undecodable"}:
            complete = False
    if not attempted:
        return "partial" if not found and previous else None
    if previous is None or not previous.issubset(attempted):
        return "partial"
    return "checked" if complete else "partial"


def require_sources(dataset: str, results: list, previous: set[str] | None) -> None:
    """Stop when no file is found for a city whose last build had some. A catalog that does not answer
    looks the same as one without files, and building would replace the published rows with nothing."""
    if previous and all(source is None for _, source, _ in results):
        raise SystemExit(f"{dataset}: no file found, but the last build had {len(previous)}. "
                         "The published version is kept")


def report_sources(helper: Path, state: str | None) -> None:
    if state is None:
        return
    try:
        path = Path.cwd().relative_to(ROOT).as_posix()
        subprocess.run(["python3", str(helper), state, path], check=True, timeout=6)
    except (OSError, subprocess.SubprocessError, ValueError) as error:
        log.warning("Could not report source check (%s)", error)


def collect(dataset: str, m: dict, *, checks: dict[str, observations.Check] | None = None) -> list:
    today = date.today()
    BUILD.mkdir(exist_ok=True)
    results = []
    files: dict[str, ReadFile] = {}
    for item in load_items():
        if registry.applies(item, m["lg_code"]):
            log.info("%s: checking source for %s", dataset, item["id"])
            with observations.observe(m["lg_code"], item["id"]) as check:
                for entry in item.get("sources", []):
                    if entry["lg_code"] == m["lg_code"]:
                        check.configure(entry)
                source, result = judge_item(m, item, today, files)
                # Resolve metadata after all admission and publisher checks.
                if not check.publisher_mismatch and item.get("kind") not in ("land_number_crosswalk", "town_population", "roadside_land_value"):
                    source = license_lookup.enrich(source)
                check.finish(source, result, searched=bool(m.get("portal")), item=item)
                if checks is not None:
                    checks[item["id"]] = check
                results.append((item, source, result))

    log.info("%s: scoring machine readability", dataset)
    urls = {item["id"]: source.url for item, source, _ in results if source}
    write_readability(m["lg_code"], urls, files)
    write_original_rows(m["lg_code"], urls, files)

    return results


def write_tables(m: dict, results: list) -> None:
    labels = load_labels()
    sources, issues, coverage = [], [], []
    for item, source, result in results:
        found = result.issues if result else []
        if source:
            sources.append([m["lg_code"], item["id"], source.package_title, source.resource_name,
                            source.url, source.page_url, source.format, source.license, source.modified or None])
        issues += [[m["lg_code"], item["id"], i.label, i.column, text(i.count or None),
                    message(labels[i.label], i), text(i.fixed).lower()] for i in found]
        coverage.append([m["lg_code"], item["id"], text(stage(source, found, labels)),
                         text(any(i.label == "stale" for i in found)).lower(),
                         source and source.url, (source and source.modified) or None,
                         text(len(result.rows) if result else 0)])
        names = [c["name"] for c in item["columns"]]
        if "ods_no" in item:
            names.append("national_key")
        hide = private_owner.hide if item["id"] == private_owner.ITEM else private_home.hide
        write_parquet(f"ods_{item['id']}", names + ["出典URL", "直した箇所"],
                      ([r[n] for n in names] + [r.get("_source_url", source.url), r["_fixes"]]
                       for r in (hide(item["id"], r) for r in (result.rows if result else []))))
        log.info(json.dumps({"item": item["id"], "file": source and source.resource_name,
                             "issues": [i.label for i in found],
                             "rows": len(result.rows) if result else 0}, ensure_ascii=False))

    write_parquet("checks_source", ["lg_code", "item", "title", "file_name", "url", "page_url",
                                    "format", "license", "modified"], sources)
    write_parquet("checks_issue", ["lg_code", "item", "label", "column_name", "count", "message",
                                   "fixed"], issues)
    write_parquet("checks_coverage", ["lg_code", "item", "stage", "stale", "url", "modified", "rows"],
                  coverage)
    carry_checks([item["id"] for item, _, result in results if isinstance(result, Carried)])


def main() -> None:
    dataset = Path.cwd().name
    m = municipality(dataset)
    checks = {}
    results = collect(dataset, m, checks=checks)
    log.info("%s: comparing source IDs with the previous build", dataset)
    helper = ROOT / "shared/scripts/dataset_event.py"
    observe = os.environ.get("GITHUB_ACTIONS") == "true" and helper.is_file()
    previous = audit_previous_ids(dataset, results, read_sources=True, checks=checks)
    if observe:
        report_sources(helper, source_state(results, previous))
    require_sources(dataset, results, previous)
    write_tables(m, results)
    log.info("%s: copying municipal notices", dataset)
    copy_notices(m["lg_code"])

    build_models()


def build_models() -> None:
    result = dbtRunner().invoke(["build", "--profiles-dir", "."])
    if not result.success:
        raise SystemExit("dbt build failed")


if __name__ == "__main__":
    main()
