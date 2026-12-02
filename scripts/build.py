"""Build one municipality's dataset into out/<dataset>/<dataset>.duckdb.

    uv run python scripts/build.py kurume

Tables:
  ods.<item>     the fixed rows of each item, in the definition's columns, with the
                 source file and the labels fixed in each row
  check.source   the file each item was judged on
  check.issue    the issues found in each file, as label codes
  check.coverage the stage of each item (0-3)
"""

import csv
import json
import sys
from datetime import date
from pathlib import Path

import duckdb
import yaml

from municipalities import catalog, judge, read

ROOT = Path(__file__).resolve().parent.parent


def load_items() -> list[dict]:
    items = yaml.safe_load((ROOT / "items/items.yml").read_text())
    return [
        item | {"columns": list(csv.DictReader(open(ROOT / f"items/{item['id']}.columns.csv")))}
        for item in items
    ]


def load_labels() -> dict[str, dict]:
    return {label["code"]: label for label in yaml.safe_load((ROOT / "labels.yml").read_text())}


def load_aliases() -> dict[str, str]:
    return yaml.safe_load((ROOT / "items/aliases.yml").read_text())


def municipality(dataset: str) -> dict:
    return next(m for m in csv.DictReader(open(ROOT / "municipalities.csv")) if m["dataset"] == dataset)


def message(label: dict, issue: judge.Issue) -> str:
    return label["text"].format(
        column=issue.column, original=issue.original, count=issue.count, date=issue.original,
        present=issue.original,
    )


def judge_item(m: dict, item: dict, today: date) -> tuple[catalog.Source | None, judge.Result | None]:
    source = catalog.find(m["portal"], m["portal_organization"], item)
    if source is None:
        return None, None
    table = read.read(read.download(source.url), source.format)
    return source, judge.judge(item, item["columns"], load_aliases(), table.rows, m["lg_code"], source.modified, today)


def insert_many(con: duckdb.DuckDBPyConnection, sql: str, rows: list[list]) -> None:
    if rows:
        con.executemany(sql, rows)


def write(path: Path, m: dict, results: list[tuple[dict, catalog.Source | None, judge.Result | None]],
          labels: dict[str, dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.unlink(missing_ok=True)
    con = duckdb.connect(str(path))
    con.execute("CREATE SCHEMA ods; CREATE SCHEMA checks")
    con.execute("""CREATE TABLE checks.source (lg_code VARCHAR, item VARCHAR, title VARCHAR,
        file_name VARCHAR, url VARCHAR, page_url VARCHAR, format VARCHAR, modified DATE)""")
    con.execute("""CREATE TABLE checks.issue (lg_code VARCHAR, item VARCHAR, label VARCHAR,
        column_name VARCHAR, count INTEGER, message VARCHAR, fixed BOOLEAN)""")
    con.execute("""CREATE TABLE checks.coverage (lg_code VARCHAR, item VARCHAR, stage INTEGER,
        stale BOOLEAN, url VARCHAR, modified DATE, rows INTEGER)""")
    for item, source, result in results:
        issues = result.issues if result else []
        if source:
            con.execute("INSERT INTO checks.source VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                        [m["lg_code"], item["id"], source.package_title, source.resource_name,
                         source.url, source.page_url, source.format, source.modified])
        insert_many(con, "INSERT INTO checks.issue VALUES (?, ?, ?, ?, ?, ?, ?)", [
            [m["lg_code"], item["id"], i.label, i.column or None, i.count or None,
             message(labels[i.label], i), i.fixed] for i in issues])
        con.execute("INSERT INTO checks.coverage VALUES (?, ?, ?, ?, ?, ?, ?)", [
            m["lg_code"], item["id"], judge.stage(source is not None, issues, labels),
            any(i.label == "stale" for i in issues), source and source.url,
            source and source.modified, len(result.rows) if result else 0])
        names = [c["name"] for c in item["columns"]]
        cols = ", ".join(f'"{n}" VARCHAR' for n in names)
        con.execute(f'CREATE TABLE ods.{item["id"]} ({cols}, "出典URL" VARCHAR, "直した不備" VARCHAR[])')
        rows = result.rows if result else []
        insert_many(
            con,
            f'INSERT INTO ods.{item["id"]} VALUES ({", ".join("?" for _ in names)}, ?, ?)',
            [[r[n] for n in names] + [source.url, r["_fixes"]] for r in rows])

    con.close()


def main(dataset: str) -> None:
    m = municipality(dataset)
    labels = load_labels()
    today = date.today()
    results = [(item, *judge_item(m, item, today)) for item in load_items()]
    write(ROOT / f"out/{dataset}/{dataset}.duckdb", m, results, labels)
    for item, source, result in results:
        print(json.dumps({
            "item": item["id"],
            "file": source and source.resource_name,
            "stage": judge.stage(source is not None, result.issues if result else [], labels),
            "issues": [message(labels[i.label], i) + (" [直した]" if i.fixed else "")
                       for i in (result.issues if result else [])],
            "rows": len(result.rows) if result else 0,
        }, ensure_ascii=False))


if __name__ == "__main__":
    main(sys.argv[1])
