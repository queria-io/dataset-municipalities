"""Compare IDs in two immutable ODS snapshots for one publisher and item.

By default, compare the current public main with its first parent. Pass version
IDs with --before and --after to reproduce a comparison later. Rows whose
identity cannot be matched one-to-one are counted separately.
"""

import argparse
import csv
import json
import sys
from collections import Counter, defaultdict
from pathlib import Path

import duckdb
from fdl import layout, repo
from fdl.stores import open_store

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from municipalities import national_keys, published, registry  # noqa: E402
from scripts.build_theme import PUBLIC_DATASETS, attach_version  # noqa: E402


def value(row, field):
    item = row.get(field)
    return "" if item is None else str(item).strip()


def index_rows(item, fields, rows):
    ids = national_keys.id_fields(item)
    identifiers = Counter()
    by_identity = defaultdict(list)
    unidentified = 0
    for row in rows:
        identifier = tuple(value(row, field) for field in ids)
        if all(identifier):
            identifiers[identifier] += 1
        identity = national_keys.row_identity(item, row)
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


def compare(item, columns, before, after):
    ids = national_keys.id_fields(item)
    if not ids:
        return {"status": "no_defined_id"}
    fields = tuple(field for field in columns if field not in ids)
    before_ids, old, old_unidentified = index_rows(item, fields, before)
    after_ids, new, new_unidentified = index_rows(item, fields, after)
    totals = dict.fromkeys(("matched", "unchanged", "missing_id", "duplicate_id", "ambiguous_matches"), 0)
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


def snapshot_rows(con, store, version, alias, item):
    metadata = f"{store.url.rstrip('/')}/{layout.version_metadata(version)}"
    attach_version(con, alias, f"ducklake:{metadata}", repo.data_url(store))
    tables = tuple(dict.fromkeys((registry.table(item), item["id"])))
    columns = published.columns(con, "ods", tables)
    for table in tables:
        if (alias, table) in columns:
            result = con.execute(f"SELECT * FROM {alias}.ods.{table}")
            names = [description[0] for description in result.description]
            return [dict(zip(names, row)) for row in result.fetchall()]
    return None


def audit(dataset, item, before_id, after_id):
    store = open_store(f"{PUBLIC_DATASETS}/{dataset}/")
    after = repo.read_version(store, after_id) if after_id else repo.head(store, layout.DEFAULT_BRANCH)
    report = {"dataset": dataset, "item": item["id"], "after_version": after.id if after else None}
    if after is None:
        return report | {"status": "no_published_version"}
    if not before_id and not after.parents:
        return report | {"status": "no_previous_version"}
    before = repo.read_version(store, before_id or after.parents[0])
    report["before_version"] = before.id
    if before.id == after.id:
        raise ValueError("before and after must be different versions")
    if not national_keys.id_fields(item):
        return report | {"status": "no_defined_id"}
    with duckdb.connect() as con:
        con.execute("INSTALL ducklake; LOAD ducklake; INSTALL httpfs; LOAD httpfs; INSTALL sqlite; LOAD sqlite")
        old = snapshot_rows(con, store, before, "before_snapshot", item)
        new = snapshot_rows(con, store, after, "after_snapshot", item)
    if old is None or new is None:
        return report | {"status": "table_missing", "before_has_table": old is not None, "after_has_table": new is not None}
    with (ROOT / "items" / f"{item['id']}.columns.csv").open(encoding="utf-8", newline="") as schema:
        columns = [column["name"] for column in csv.DictReader(schema)]
    return report | compare(item, columns, old, new)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("dataset", help="published municipality dataset name")
    items = {item["id"]: item for item in registry.items() if "ods_no" in item}
    parser.add_argument("item", choices=items)
    parser.add_argument("--before", type=layout.check_version_id)
    parser.add_argument("--after", type=layout.check_version_id)
    args = parser.parse_args()
    if not any(row["dataset"] == args.dataset for row in registry.names()):
        parser.error(f"unknown municipality dataset: {args.dataset}")
    try:
        result = audit(args.dataset, items[args.item], args.before, args.after)
    except (duckdb.Error, OSError, ValueError, repo.RepoError) as exc:
        parser.exit(2, f"{args.dataset}/{args.item}: {exc}\n")
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
