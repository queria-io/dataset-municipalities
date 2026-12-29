"""Compare IDs in two immutable ODS snapshots for one publisher and item.

By default, compare the latest version with its parent. Pass version
IDs with --before and --after to reproduce a comparison later. Rows whose
identity cannot be matched one-to-one are counted separately.
"""

import argparse
import csv
import json
import sys
from pathlib import Path

import duckdb

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from municipalities import id_history, national_keys, published, registry, versions  # noqa: E402
from scripts.build_theme import attach_version  # noqa: E402


def snapshot_rows(con, version, alias, item):
    attach_version(con, alias, f"ducklake:{version.catalog}", version.data_path)
    available = published.columns(con, "ods", id_history.table_names(item))
    return id_history.published_rows(con, alias, item, available)


def audit(dataset, item, before_id, after_id):
    after = versions.version(dataset, after_id)
    report = {"dataset": dataset, "item": item["id"], "after_version": after.id}
    if not before_id and not after.parent:
        return report | {"status": "no_previous_version"}
    before = versions.version(dataset, before_id or after.parent)
    report["before_version"] = before.id
    if before.id == after.id:
        raise ValueError("before and after must be different versions")
    if not national_keys.id_fields(item):
        return report | {"status": "no_defined_id"}
    with duckdb.connect() as con:
        con.execute("INSTALL ducklake; LOAD ducklake; INSTALL httpfs; LOAD httpfs; INSTALL sqlite; LOAD sqlite")
        old = snapshot_rows(con, before, "before_snapshot", item)
        new = snapshot_rows(con, after, "after_snapshot", item)
    if old is None or new is None:
        return report | {"status": "table_missing", "before_has_table": old is not None, "after_has_table": new is not None}
    with (ROOT / "items" / f"{item['id']}.columns.csv").open(encoding="utf-8", newline="") as schema:
        columns = [column["name"] for column in csv.DictReader(schema)]
    return report | id_history.compare(item, columns, old, new)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("dataset", help="published municipality dataset name")
    items = {item["id"]: item for item in registry.items() if "ods_no" in item}
    parser.add_argument("item", choices=items)
    parser.add_argument("--before", type=versions.check_id)
    parser.add_argument("--after", type=versions.check_id)
    args = parser.parse_args()
    if not any(row["dataset"] == args.dataset for row in registry.names()):
        parser.error(f"unknown municipality dataset: {args.dataset}")
    try:
        result = audit(args.dataset, items[args.item], args.before, args.after)
    except (duckdb.Error, OSError, ValueError) as exc:
        parser.exit(2, f"{args.dataset}/{args.item}: {exc}\n")
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
