"""Compare IDs in two immutable ODS snapshots for one publisher and item.

By default, compare the current public main with its first parent. Pass version
IDs with --before and --after to reproduce a comparison later. Rows whose
identity cannot be matched one-to-one are counted separately.
"""

import argparse
import csv
import json
import sys
from pathlib import Path

import duckdb
from fdl import layout, repo
from fdl.stores import open_store

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from municipalities import id_history, national_keys, published, registry  # noqa: E402
from scripts.build_theme import PUBLIC_DATASETS, attach_version  # noqa: E402


def snapshot_rows(con, store, version, alias, item):
    metadata = f"{store.url.rstrip('/')}/{layout.version_metadata(version)}"
    attach_version(con, alias, f"ducklake:{metadata}", repo.data_url(store))
    available = published.columns(con, "ods", id_history.table_names(item))
    return id_history.published_rows(con, alias, item, available)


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
    return report | id_history.compare(item, columns, old, new)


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
