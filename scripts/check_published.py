"""List what is registered or published by municipality but missing from the published tables.

    uv run python scripts/check_published.py

- files registered in items/ that the municipality's published dataset does not use: the dataset was not
  built after the registration
- files a municipality's published table is made of that are not in the national table of the item:
  the national table was not built after the municipality's

Reads only the published datasets. Exits with 1 when something is missing.
"""

import sys
from collections.abc import Iterable
from pathlib import Path

import duckdb

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from municipalities import registry  # noqa: E402

DATASETS = "https://data.queria.io/datasets/queria"
SHOWN = 20

Used = dict[tuple[str, str], str]


def attach(con: duckdb.DuckDBPyConnection, dataset: str) -> None:
    root = f"{DATASETS}/{dataset}"
    con.execute(f"ATTACH 'ducklake:{root}/metadata.db' AS {dataset} "
                f"(READ_ONLY, DATA_PATH '{root}/tables/', OVERRIDE_DATA_PATH true)")


def registered(items: Iterable[dict], built: set[str]) -> Used:
    """The file registered for each municipality and item. The last one is used when there are several."""
    return {(s["lg_code"], item["id"]): s["url"] for item in items for s in item.get("sources", [])
            if s.get("url") and s["lg_code"] in built}


def not_built(expected: Used, used: Used) -> list[tuple[str, str]]:
    return sorted(key for key, url in expected.items() if used.get(key) != url)


def not_collected(tables: Used, item: str, collected: set[str]) -> list[str]:
    return sorted(code for (code, id), url in tables.items() if id == item and url not in collected)


def report(title: str, missing: list[str]) -> None:
    print(f"{title}: {len(missing)}")
    if missing:
        print("  " + " ".join(missing[:SHOWN]) + (" ..." if len(missing) > SHOWN else ""))


def main() -> None:
    items = registry.items(catalog_only=True)
    names = {t["lg_code"]: t["dataset"] for t in registry.targets()}
    con = duckdb.connect()
    con.execute("INSTALL ducklake; LOAD ducklake; INSTALL httpfs; LOAD httpfs")
    attach(con, "open_data_coverage")
    used = {(code, item): url for code, item, url in con.execute(
        "SELECT local_government_code, item, url FROM open_data_coverage.coverage.sources").fetchall()}
    tables = {(code, item): used[code, item] for code, item in con.execute(
        "SELECT local_government_code, item FROM open_data_coverage.coverage.coverages WHERE status = 'table'"
    ).fetchall() if (code, item) in used}

    late = not_built(registered(items, set(names)), used)
    report("registered files not in the municipality's dataset", [f"{names[code]}:{item}" for code, item in late])
    total = len(late)
    for item in items:
        if "dataset" not in item:
            continue
        dataset = item["dataset"]
        attach(con, dataset)
        collected = {url for url, in con.execute(
            f"SELECT DISTINCT source_url FROM {dataset}.ods.{registry.table(item)}").fetchall()}
        con.execute(f"DETACH {dataset}")
        missing = not_collected(tables, item["id"], collected)
        report(f"municipalities not in {dataset}", [names.get(code, code) for code in missing])
        total += len(missing)
    if total:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
