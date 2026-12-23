"""Extract only typed municipal observations from an Apply attempt's log ZIP."""
import argparse
import json
import re
import sys
from datetime import datetime
from pathlib import Path
from zipfile import ZipFile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from municipalities.observations import PREFIX  # noqa: E402

FIELDS = {
    "check_id": "[a-f0-9]{32}", "lg_code": "[0-9]{6}", "item": "[a-z_]{1,64}",
    "url_sha256": "(?:[a-f0-9]{64})?", "error": "[a-zA-Z0-9_]{0,64}",
    "state": "started|ready|failed|request_failed|empty|incomplete|skipped|not_found|unchecked",
    "stage": "discovery|download|parse|normalize",
}
COUNTS = ("issues", "fixed", "corrections", "counts", "configured")


def valid(row):
    if not isinstance(row, dict) or set(row) - {"breakdown"} != {*FIELDS, *COUNTS, "at", "elapsed_ms", "rows"}:
        return False
    if not all(isinstance(row[k], str) and re.fullmatch(pattern, row[k]) for k, pattern in FIELDS.items()):
        return False
    try:
        datetime.fromisoformat(row["at"])
    except (TypeError, ValueError):
        return False
    categories = row.get("breakdown", {})
    if (not isinstance(categories, dict)
            or categories.keys() - {"gsi", "code", "geo", "fixed_code", "fixed_geo"}
            or any(type(n) is not int or n < 0 for n in categories.values())):
        return False
    for key in COUNTS:
        if not isinstance(row[key], dict) or any(
            not re.fullmatch("[a-z0-9_]{1,64}", label) or type(n) is not int or n < 0
            for label, n in row[key].items()
        ):
            return False
    return all(type(row[k]) is int and row[k] >= 0 for k in ("elapsed_ms", "rows"))


def extract(path, run, attempt, sha):
    marker = PREFIX.encode()
    with ZipFile(path) as logs:
        # GitHub also provides a second copy split by step in subdirectories.
        for entry in logs.infolist():
            if "/" in entry.filename or not entry.filename.endswith(".txt"):
                continue
            with logs.open(entry) as stream:
                for line in stream:
                    if marker not in line:
                        continue
                    payload = line.split(marker, 1)[1].strip()
                    if not payload.startswith(b"{"):
                        continue
                    try:
                        row = json.loads(payload)
                    except (ValueError, RecursionError):
                        row = None
                    if not valid(row):
                        print("::warning::Skipped invalid municipal observation", file=sys.stderr)
                        continue
                    yield dict(run_id=run, attempt=attempt, revision=sha, **row)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("archive")
    parser.add_argument("run", type=int)
    parser.add_argument("attempt", type=int)
    parser.add_argument("sha")
    args = parser.parse_args()
    for record in extract(args.archive, args.run, args.attempt, args.sha):
        print(json.dumps(record, separators=(",", ":"), sort_keys=True))
