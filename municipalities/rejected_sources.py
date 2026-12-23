"""Known misassignments from pre-validation builds. Keep each publisher's own copy."""
import csv
from functools import cache
from pathlib import Path


@cache
def rejected():
    records = {}
    with (Path(__file__).parents[1] / "rejected_sources.csv").open(encoding="utf-8") as source:
        for row in csv.DictReader(source):
            key = row["lg_code"], row["item"]
            records.setdefault(key, {})[row["url"]] = int(row["mixed_rows"] or 0)
    return records


def misassigned(code, item, url, rows):
    mixed_rows = rejected().get((code, item), {}).get(url)
    return mixed_rows is not None and (not mixed_rows or rows == mixed_rows)


def exclude_legacy(query, code, item):
    """A city rebuild can lag behind the national one. Mixed tables are rebuilt in place."""
    sources = rejected().get((code, item), {})
    if not sources:
        return query
    conditions = []
    for url, count in sources.items():
        value = "'" + url.replace("'", "''") + "'"
        condition = f"source_url IS NOT DISTINCT FROM {value}"
        if count:
            condition += f" AND count(*) OVER (PARTITION BY source_url) = {count}"
        conditions.append(f"({condition})")
    clause = "QUALIFY" if any(sources.values()) else "WHERE"
    return f"SELECT * FROM ({query}) {clause} NOT ({' OR '.join(conditions)})"


def exclude_checks(con, folder, files):
    """Filter a whole check including its issues and samples before dbt reads it."""
    coverage = folder / "checks_coverage.parquet"
    keys = {(c, i) for c, i, u, n in con.execute(
        'SELECT local_government_code, item, url, "rows" FROM read_parquet(?) WHERE url IS NOT NULL',
        [str(coverage)]).fetchall() if misassigned(c, i, u, int(n or 0))}
    if not keys:
        return
    con.execute("CREATE OR REPLACE TEMP TABLE rejected_checks (local_government_code VARCHAR, item VARCHAR)")
    con.executemany("INSERT INTO rejected_checks VALUES (?, ?)", sorted(keys))
    for name in ("checks_coverage", "checks_issue", "checks_source", *files):
        path = folder / f"{name}.parquet"
        dest = path.with_suffix(".clean.parquet")
        con.execute("COPY (SELECT * FROM read_parquet(?) ANTI JOIN rejected_checks "
                    "USING (local_government_code, item)) TO ? (FORMAT parquet)", [str(path), str(dest)])
        dest.replace(path)
