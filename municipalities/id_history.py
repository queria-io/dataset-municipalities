"""Compare published identifiers for municipal records that can be matched one-to-one."""

import unicodedata
from collections import Counter, defaultdict

from municipalities import national_keys, private_home, registry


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


def normalized_id(parts):
    return tuple(unicodedata.normalize("NFKC", part).strip().lstrip("0") for part in parts)


def compare(item, columns, before, after):
    ids = national_keys.id_fields(item)
    if not ids:
        return {"status": "no_defined_id"}
    fields = tuple(field for field in columns if field not in ids)
    before_ids, old, old_unidentified = index_rows(item, fields, before)
    after_ids, new, new_unidentified = index_rows(item, fields, after)
    totals = dict.fromkeys(("matched", "unchanged", "missing_id", "duplicate_id", "ambiguous_matches", "format_only"), 0)
    changes = []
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
            if normalized_id(previous) == normalized_id(current):
                totals["format_only"] += 1
            changes.append({"before_id": previous, "after_id": current})
    totals["compared"] = totals["unchanged"] + len(changes)
    return {
        "status": "compared" if totals["compared"] else "no_comparable_ids",
        "id_fields": ids,
        "before_rows": len(before),
        "after_rows": len(after),
        "before_without_identity": old_unidentified,
        "after_without_identity": new_unidentified,
        "before_sources": source_urls(before),
        "after_sources": source_urls(after),
        "before_unmatched_rows": sum(len(old[key]) for key in old.keys() - new.keys()),
        "after_unmatched_rows": sum(len(new[key]) for key in new.keys() - old.keys()),
        **totals,
        "reassigned": len(changes),
        "changes": changes,
    }


def source_urls(rows):
    urls = {value(row, "source_url") or value(row, "出典URL") for row in rows}
    return sorted(urls - {""})


def table_names(item):
    return tuple(dict.fromkeys((registry.table(item), item["id"])))


def published_rows(con, alias, item, available):
    for table in table_names(item):
        if (alias, table) in available:
            result = con.execute(f"SELECT * FROM {alias}.ods.{table}")
            names = [description[0] for description in result.description]
            return [dict(zip(names, row, strict=True)) for row in result.fetchall()]
    return None
