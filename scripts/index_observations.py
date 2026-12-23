"""Update only affected city summaries in the archive's temporary Git index."""
import json
import re
import subprocess
import sys
from collections import defaultdict
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from scripts.archive_observations import valid  # noqa: E402

LIMIT = 200
EXCLUDED = {"started", "unchecked", "not_found"}
METADATA = {"run_id", "attempt", "revision", "at", "elapsed_ms", "check_id"}


def validate(row):
    fields = {k: v for k, v in row.items() if k not in {"run_id", "attempt", "revision"}}
    if (not valid(fields) or not re.fullmatch("[a-f0-9]{40}", row["revision"])
            or any(type(row[k]) is not int or row[k] < 1 for k in ("run_id", "attempt"))
            or datetime.fromisoformat(row["at"]).tzinfo is None):
        raise ValueError("Invalid archived observation")


def recent(rows):
    # Workflows can finish in a different order than their checks. Within one
    # millisecond the final item result takes precedence over a failed request.
    def order(row):
        return (datetime.fromisoformat(row["at"]), row["run_id"], row["attempt"],
                row["state"] != "request_failed")

    last = {}
    result = []
    for row in sorted(rows, key=order, reverse=True):
        if row["state"] in EXCLUDED:
            continue
        content = {k: v for k, v in row.items() if k not in METADATA}
        if last.get(row["item"]) == content:
            continue
        last[row["item"]] = content
        result.append(row)
        if len(result) == LIMIT:
            break
    return result


def stage_cities(lines):
    cities = defaultdict(list)
    for line in lines:
        row = json.loads(line)
        validate(row)
        if row["state"] not in EXCLUDED:
            cities[row["lg_code"]].append(row)

    existing = set(subprocess.check_output(["git", "ls-files", "cities/"], text=True).splitlines())
    updates = []
    for code, rows in cities.items():
        path = f"cities/{code}.json"
        if path in existing:
            previous = json.loads(subprocess.check_output(["git", "show", f":{path}"]))
            for row in previous:
                validate(row)
                if row["lg_code"] != code:
                    raise ValueError("Mismatched city in archived observations")
            rows.extend(previous)
        data = json.dumps(recent(rows), sort_keys=True, separators=(",", ":"))
        blob = subprocess.check_output(["git", "hash-object", "-w", "--stdin"], input=data, text=True).strip()
        updates.append(f"100644 {blob}\t{path}\n")
    if updates:
        subprocess.run(["git", "update-index", "--index-info"], input="".join(updates), text=True, check=True)


if __name__ == "__main__":
    with open(sys.argv[1], encoding="utf-8") as source:
        stage_cities(source)
