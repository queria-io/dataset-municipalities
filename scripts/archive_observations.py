"""Extract only typed municipal observations from an Apply attempt's log ZIP."""
import argparse
import json
import re
import sys
from datetime import datetime
from pathlib import Path
from zipfile import ZipFile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from municipalities import license_observation  # noqa: E402
from municipalities.operation_signals import CODES  # noqa: E402
from municipalities.observations import PREFIX  # noqa: E402

FIELDS = {
    "check_id": "[a-f0-9]{32}", "lg_code": "[0-9]{6}", "item": "[a-z_]{1,64}",
    "url_sha256": "(?:[a-f0-9]{64})?", "error": "[a-zA-Z0-9_]{0,64}",
    "state": "started|ready|id_comparison|operations_comparison|failed|request_failed|empty|incomplete|skipped|not_found|unchecked",
    "stage": "discovery|download|parse|normalize",
}
ID_FIELDS = {"idCompared", "idChanged", "idFormatOnly", "idRenumbered", "idUnresolved", "idBase"}
COUNTS = ("issues", "fixed", "corrections", "counts", "configured")


def valid(row):
    if not isinstance(row, dict) or set(row) - {"breakdown", "operations", "licensing"} - ID_FIELDS != {*FIELDS, *COUNTS, "at", "elapsed_ms", "rows"}:
        return False
    if not all(isinstance(row[k], str) and re.fullmatch(pattern, row[k]) for k, pattern in FIELDS.items()):
        return False
    try:
        datetime.fromisoformat(row["at"])
    except (TypeError, ValueError):
        return False
    if not all(type(row[k]) is int and row[k] >= 0 for k in ("elapsed_ms", "rows")):
        return False
    if "licensing" in row and (row["state"] not in ("ready", "failed", "empty", "skipped")
                               or not license_observation.valid(row["licensing"])):
        return False
    if "list" in row.get("licensing", {}):
        if row["item"] != "open_data_list" or row["state"] not in ("ready", "empty"):
            return False
        if row["state"] == "ready" and row["licensing"]["list"]["files"] > row["rows"]:
            return False
    compared, changed, base = row.get("idCompared"), row.get("idChanged"), row.get("idBase")
    formatted = row.get("idFormatOnly")
    renumbered, unresolved = row.get("idRenumbered"), row.get("idUnresolved")
    if row["state"] == "id_comparison" or any(row.get(key) is not None for key in ID_FIELDS):
        if (row["state"] not in ("id_comparison", "ready")
                or type(compared) is not int or type(changed) is not int or not 0 <= changed <= compared):
            return False
        if formatted is not None and (type(formatted) is not int or not 0 <= formatted <= changed):
            return False
        if renumbered is not None or unresolved is not None:
            if (not all(type(n) is int and n >= 0 for n in (renumbered, unresolved, formatted))
                    or renumbered + unresolved + formatted > changed):
                return False
        if base is not None and not (isinstance(base, str) and re.fullmatch(
                "[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}", base)):
            return False
    operations = row.get("operations", {})
    if (not isinstance(operations, dict) or operations.keys() - CODES
            or any(type(n) is not int or not 0 <= n <= 2**53 - 1 for n in operations.values())
            or operations.get("OP-04", 0) > 1
            or ("OP-18" in operations and operations["OP-18"] != renumbered)
            or (row["state"] == "operations_comparison" and not operations)):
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
    return True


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
