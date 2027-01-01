"""Compare published identifiers for municipal records that can be matched one-to-one."""

import re
import unicodedata
from collections import Counter, defaultdict
from datetime import datetime
from urllib.parse import unquote, urlsplit

from municipalities import judge, national_keys, private_home, private_owner, registry


def value(row, field):
    item = row.get(field)
    return "" if item is None else str(item).strip()


def index_rows(item, fields, rows):
    ids = national_keys.id_fields(item)
    identifiers = Counter()
    by_identity = defaultdict(list)
    unidentified = 0
    for row in rows:
        identifier = national_keys.source_identifier(row, ids)
        if all(identifier):
            identifiers[identifier] += 1
        identity = national_keys.row_identity(item, row)
        if any(private_home.HOME in part for part in identity):
            unidentified += 1
            continue
        if len(identity) >= 2 and all(identity[:2]):
            key = ("identity", identity)
        else:
            # Without a complete name and address, require the same record
            # content and enough published values to support a comparison.
            record = tuple(value(row, field) for field in fields)
            if not value(row, item["row_name"]) or sum(map(bool, record)) < 2:
                unidentified += 1
                continue
            key = ("record", record)
        by_identity[key].append(identifier)
    return identifiers, by_identity, unidentified


def normalized_id(columns, parts):
    # Compare without rewriting the published identifiers or their national keys.
    result = []
    for column, part in zip(columns, parts, strict=True):
        text = unicodedata.normalize("NFKC", part).strip()
        if column == "調査年月日":
            text = judge._fix_date(text)
        elif re.fullmatch(r"[0-9]+(?:,[0-9]{3})*(?:\.0+)?", text):
            text = text.partition(".")[0].replace(",", "").lstrip("0") or "0"
        result.append(text)
    return tuple(result)


def serials(identifiers):
    """Read a single sequence only when each number identifies a unique row."""
    numbers = {}
    prefixes = set()
    for identifier, count in identifiers.items():
        text, = normalized_id(("ID",), identifier)
        prefix = text.rstrip("0123456789")
        suffix = text[len(prefix):]
        if not suffix or len(suffix) > 18 or count != 1:
            return {}
        prefixes.add(prefix)
        numbers[identifier] = int(suffix)
    if len(prefixes) != 1 or len(set(numbers.values())) != len(numbers):
        return {}

    # A fixed numeric prefix can be joined to a zero-padded sequence, e.g.
    # 0010000001..0010000273. Require a shared prefix separated from the
    # sequence by padding. Deleted numbers, including 1, leave gaps.
    first, last = str(min(numbers.values())), str(max(numbers.values()))
    prefix = re.fullmatch(r"([0-9]*?[1-9])00+[1-9][0-9]*", first)
    if prefix and len(first) == len(last) and last.startswith(prefix[1]):
        offset = int(prefix[1].ljust(len(first), "0"))
        return {key: number - offset for key, number in numbers.items()}
    return numbers


def contiguous(numbers):
    # Each number in the mapping is unique.
    return bool(numbers) and min(numbers.values()) == 1 and max(numbers.values()) == len(numbers)


def source_edition(url):
    """Recognize dated filenames within one directory or CKAN package."""
    try:
        parsed = urlsplit(url)
    except ValueError:
        return None
    if parsed.scheme not in {"https", "http"} or not parsed.hostname or parsed.hostname == "hinanmap.gsi.go.jp":
        return None
    folder, _, name = unquote(parsed.path).rpartition("/")
    folder = re.sub(r"(/dataset/[^/]+)/resource/[^/]+/download$", r"\1", folder)
    match = re.fullmatch(r"(.+?)((?:19|20)[0-9]{4}(?:[0-9]{2})?)(\.[a-zA-Z0-9]+)", name)
    if not match:
        return None
    stem, date, extension = match.groups()
    try:
        datetime.strptime(date, "%Y%m" if len(date) == 6 else "%Y%m%d")
    except ValueError:
        return None
    return (parsed.netloc, folder, re.sub(r"[-_ ]", "", stem).lower(), extension.lower(), parsed.query), date


def same_series(before, after):
    if len(before) != 1 or len(after) != 1 or "" in before or "" in after:
        return False
    old_url, = before
    new_url, = after
    if old_url == new_url:
        try:
            source = urlsplit(old_url)
        except ValueError:
            return False
        return source.scheme in {"https", "http"} and bool(source.hostname) and source.hostname != "hinanmap.gsi.go.jp"
    old, new = source_edition(old_url), source_edition(new_url)
    return bool(old and new and old[0] == new[0] and len(old[1]) == len(new[1]) and old[1] < new[1])


def compare(item, columns, before, after, *, after_url=None):
    ids = national_keys.id_fields(item)
    if not ids:
        return {"status": "no_defined_id"}
    # Do not use a personal name to match records without an address.
    fields = tuple(field for field in columns if field not in ids
                   and not (item["id"] == private_owner.ITEM and field == "所有者等"))
    before_ids, old, old_unidentified = index_rows(item, fields, before)
    after_ids, new, new_unidentified = index_rows(item, fields, after)
    totals = dict.fromkeys(("matched", "unchanged", "missing_id", "duplicate_id", "ambiguous_matches", "format_only"), 0)
    before_sources = {source_url(row) for row in before}
    after_sources = {source_url(row, after_url) for row in after}
    old_serials, new_serials = (serials(before_ids), serials(after_ids)) if ids == ("ID",) else ({}, {})
    changes = []
    serial_changes = []
    scheme_only = 0
    for key in sorted(old.keys() & new.keys()):
        if len(old[key]) != 1 or len(new[key]) != 1:
            totals["ambiguous_matches"] += 1
            continue
        totals["matched"] += 1
        previous, current = old[key][0], new[key][0]
        if not all(previous) or not all(current):
            totals["missing_id"] += 1
        elif before_ids[previous] != 1 or after_ids[current] != 1:
            totals["duplicate_id"] += 1
        elif previous == current:
            totals["unchanged"] += 1
        else:
            if normalized_id(ids, previous) == normalized_id(ids, current):
                totals["format_only"] += 1
            elif old_serials and new_serials:
                a, b = old_serials[previous], new_serials[current]
                if a == b:
                    scheme_only += 1
                elif key[0] == "identity":
                    serial_changes.append((a, b))
            changes.append({"before_id": previous, "after_id": current})
    # Require a number reused across distinct matches, or two complete 1..N
    # sequences (the matching rows alone may have no serial numbers in common).
    # A lone edit, a move to another portal or loading an older file is inconclusive.
    renumbered = 0
    if len(serial_changes) >= 2 and same_series(before_sources, after_sources):
        reused = {a for a, _ in serial_changes} & {b for _, b in serial_changes}
        if reused or (contiguous(old_serials) and contiguous(new_serials)):
            renumbered = len(serial_changes)
    totals["compared"] = totals["unchanged"] + len(changes)
    return {
        "status": "compared" if totals["compared"] else "no_comparable_ids",
        "id_fields": ids,
        "before_rows": len(before),
        "after_rows": len(after),
        "before_without_identity": old_unidentified,
        "after_without_identity": new_unidentified,
        "before_sources": sorted(before_sources - {""}),
        "after_sources": sorted(after_sources - {""}),
        "before_unmatched_rows": sum(len(old[key]) for key in old.keys() - new.keys()),
        "after_unmatched_rows": sum(len(new[key]) for key in new.keys() - old.keys()),
        **totals,
        "reassigned": len(changes),
        "renumbered": renumbered,
        "unresolved": len(changes) - totals["format_only"] - scheme_only - renumbered,
        "changes": changes,
    }


def source_url(row, fallback=None):
    return value(row, "_source_url") or value(row, "source_url") or value(row, "出典URL") or fallback or ""


def source_urls(rows):
    return sorted({source_url(row) for row in rows} - {""})


def table_names(item):
    return tuple(dict.fromkeys((registry.table(item), item["id"])))


def published_rows(con, alias, item, available):
    for table in table_names(item):
        if (alias, table) in available:
            result = con.execute(f"SELECT * FROM {alias}.ods.{table}")
            names = [description[0] for description in result.description]
            return [dict(zip(names, row, strict=True)) for row in result.fetchall()]
    return None
