"""Update only affected city summaries in the archive's temporary Git index."""
import json
import re
import subprocess
import sys
from collections import defaultdict
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from municipalities.operation_signals import merge  # noqa: E402
from scripts import observation_report  # noqa: E402
from scripts.archive_observations import ID_FIELDS, valid  # noqa: E402

LIMIT = 200
EXCLUDED = {"started", "unchecked", "operations_comparison", "id_comparison"}
METADATA = {"run_id", "attempt", "revision", "at", "elapsed_ms", "check_id"}


def validate(row):
    fields = {k: v for k, v in row.items() if k not in {"run_id", "attempt", "revision"}}
    if (not valid(fields) or not re.fullmatch("[a-f0-9]{40}", row["revision"])
            or any(type(row[k]) is not int or row[k] < 1 for k in ("run_id", "attempt"))
            or datetime.fromisoformat(row["at"]).tzinfo is None):
        raise ValueError("Invalid archived observation")


def visible(row):
    return row["state"] not in EXCLUDED and (
        row["state"] != "not_found" or row.get("operations", {}).get("OP-08")
    )


def recent(rows):
    # Workflows can finish in a different order than their checks. Within one
    # millisecond the final item result takes precedence over a failed request.
    def order(row):
        return (datetime.fromisoformat(row["at"]), row["run_id"], row["attempt"],
                row["state"] != "request_failed")

    last = {}
    result = []
    for row in sorted(rows, key=order, reverse=True):
        if not visible(row) or observation_report.wrong_source(row):
            continue
        content = {k: v for k, v in row.items() if k not in METADATA}
        if last.get(row["item"]) == content:
            continue
        last[row["item"]] = content
        result.append(row)
        if len(result) == LIMIT:
            break
    return result


def blob_entry(path, value):
    data = json.dumps(value, sort_keys=True, separators=(",", ":"))
    blob = subprocess.check_output(["git", "hash-object", "-w", "--stdin"], input=data, text=True).strip()
    return f"100644 {blob}\t{path}\n"


def checked_cities(lines):
    # Comparisons run after all downloads. Keep early terminal records even on interruption.
    cities = defaultdict(list)
    comparisons = {}
    operations = {}
    def identity(row):
        return row["lg_code"], row["item"], row["check_id"]

    for line in lines:
        row = json.loads(line)
        validate(row)
        if row["state"] in ("id_comparison", "operations_comparison"):
            if row["state"] == "id_comparison":
                comparisons[identity(row)] = {key: row.get(key) for key in ID_FIELDS}
            operations[identity(row)] = row.get("operations", {})
        elif row["state"] not in EXCLUDED:
            cities[row["lg_code"]].append(row)

    for group in cities.values():
        for row in group:
            if row["state"] == "ready" and (comparison := comparisons.get(identity(row))):
                if comparison["idCompared"] > row["rows"]:
                    raise ValueError("More ID comparisons than current rows")
                row.update(comparison)
            if row["state"] in ("ready", "empty", "not_found") and (extra := operations.get(identity(row))):
                row["operations"] = merge(row.get("operations", {}), extra)
                validate(row)
    return {code: rows for code, group in cities.items() if (rows := list(filter(visible, group)))}


def stage_cities(lines):
    cities = checked_cities(lines)
    cursor = "report-index.json"
    existing = set(subprocess.check_output(["git", "ls-files", "cities/", cursor], text=True).splitlines())
    previous = json.loads(subprocess.check_output(["git", "show", f":{cursor}"])) if cursor in existing else {}
    current = observation_report.update(previous, (r for group in cities.values() for r in group))
    updates = []
    if current:
        updates.extend([blob_entry(cursor, current), blob_entry("report.json", observation_report.report(current))])
        updates.append(blob_entry("license.json", observation_report.license_report(current)))
    for code, _ in observation_report.rejected():
        if f"cities/{code}.json" in existing:
            cities.setdefault(code, [])
    for code, rows in cities.items():
        path = f"cities/{code}.json"
        if path in existing:
            previous = json.loads(subprocess.check_output(["git", "show", f":{path}"]))
            for row in previous:
                validate(row)
                if row["lg_code"] != code:
                    raise ValueError("Mismatched city in archived observations")
            rows.extend(previous)
        updates.append(blob_entry(path, recent(rows)))
    if updates:
        subprocess.run(["git", "update-index", "--index-info"], input="".join(updates), text=True, check=True)


if __name__ == "__main__":
    with open(sys.argv[1], encoding="utf-8") as source:
        stage_cities(source)
