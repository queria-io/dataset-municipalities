"""Collect every municipality's checks and fixed rows into out/coverage/coverage.duckdb.

    uv run python scripts/collect.py

Tables:
  main.item      the items and their definition
  main.label     the issue labels and their fixed wording
  main.coverage  municipality x item: the stage (0-3) of the published file
  main.issue     the issues of each file
  main.<item>    the fixed rows of every municipality
A municipality with no file for an item has a coverage row at stage 0.
"""

import csv
from pathlib import Path

import duckdb
import yaml

ROOT = Path(__file__).resolve().parent.parent


def main() -> None:
    items = yaml.safe_load((ROOT / "items/items.yml").read_text())
    labels = yaml.safe_load((ROOT / "labels.yml").read_text())
    municipalities = list(csv.DictReader(open(ROOT / "municipalities.csv")))
    built = [m for m in municipalities if (ROOT / f"out/{m['dataset']}/{m['dataset']}.duckdb").exists()]

    path = ROOT / "out/coverage/coverage.duckdb"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.unlink(missing_ok=True)
    con = duckdb.connect(str(path))
    for m in built:
        con.execute(f"ATTACH '{ROOT}/out/{m['dataset']}/{m['dataset']}.duckdb' AS {m['dataset']} (READ_ONLY)")

    con.execute("CREATE TABLE item (item VARCHAR, ods_no INTEGER, name VARCHAR)")
    con.executemany("INSERT INTO item VALUES (?, ?, ?)", [[i["id"], i["ods_no"], i["name"]] for i in items])
    con.execute("CREATE TABLE label (label VARCHAR, text VARCHAR, fixable BOOLEAN, requirement VARCHAR)")
    con.executemany("INSERT INTO label VALUES (?, ?, ?, ?)",
                    [[x["code"], x["text"], x["fixable"], x["requirement"]] for x in labels])
    con.execute("CREATE TABLE municipality (lg_code VARCHAR, name VARCHAR, prefecture VARCHAR, dataset VARCHAR)")
    con.executemany("INSERT INTO municipality VALUES (?, ?, ?, ?)",
                    [[m["lg_code"], m["name"], m["prefecture"], m["dataset"]] for m in municipalities])

    def union(table: str) -> str:
        return " UNION ALL BY NAME ".join(f"SELECT * FROM {m['dataset']}.{table}" for m in built)

    con.execute(f"""
        CREATE TABLE coverage AS
        SELECT m.lg_code, m.name, m.prefecture, i.item, coalesce(c.stage, 0) AS stage,
               coalesce(c.stale, false) AS stale, c.url, c.modified, coalesce(c.rows, 0) AS rows
        FROM municipality m CROSS JOIN item i
        LEFT JOIN ({union('checks.coverage')}) c USING (lg_code, item)
        ORDER BY m.lg_code, i.ods_no""")
    con.execute(f"CREATE TABLE issue AS {union('checks.issue')} ORDER BY lg_code, item")
    for i in items:
        con.execute(f"CREATE TABLE {i['id']} AS {union('ods.' + i['id'])}")
    con.close()


if __name__ == "__main__":
    main()
