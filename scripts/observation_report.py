"""Build the national report from the last completed check per municipality and item."""
import csv
from datetime import datetime, timezone
from pathlib import Path

from municipalities.observations import digest

LABELS = {
    "renamed_column": "rename", "date_format": "date", "missing_column": "required",
    "number_format": "number", "rows_before_header": "head", "duplicate_row": "dup",
    "total_row": "sum", "latlng_swapped": "geo",
}
TERMINAL = {"ready", "empty", "failed", "skipped"}


def municipality_codes():
    with (Path(__file__).resolve().parents[1] / "names.csv").open(encoding="utf-8") as source:
        return {r["lg_code"] for r in csv.DictReader(source) if not r["dataset"].startswith("pref_")}


def categories(labels, breakdown, prefix=""):
    found = {key for label, key in LABELS.items() if labels.get(label)}
    return found | {key for key in ("code", "geo") if breakdown.get(prefix + key)}


def update(previous, observations):
    # Keep an ordering key even for excluded sources. An older workflow may finish later.
    codes = municipality_codes()
    state = {k: v for k, v in previous.items() if k[:6] in codes}
    for row in observations:
        code = row["lg_code"]
        if code not in codes or row["state"] not in TERMINAL:
            continue
        key = code + "/" + row["item"]
        at = datetime.fromisoformat(row["at"]).astimezone(timezone.utc).isoformat(timespec="microseconds")
        order = [at, row["run_id"], row["attempt"], row["check_id"]]
        if key in state and order <= state[key]["order"]:
            continue
        breakdown = row.get("breakdown", {})
        # The digest also identifies the canonical GSI files in older logs.
        gsi = digest(f"https://hinanmap.gsi.go.jp/hinanjocp/defaultFtpData/csv/{code[:5]}_2.csv")
        if breakdown.get("gsi") or row["url_sha256"] == gsi:
            state[key] = {"order": order}
            continue

        targets = categories(row["issues"], breakdown)
        fixed = categories(row["fixed"], breakdown, "fixed_") & targets
        if row["state"] == "failed" and row["stage"] == "download" and row["error"] == "HTTP_404":
            targets.add("link")
        state[key] = {"order": order, "targets": sorted(targets), "fixed": sorted(fixed)}
    return state


def report(state):
    rows = []
    for key, value in sorted(state.items()):
        if "targets" not in value:
            continue
        code, item = key.split("/")
        rows.append(dict(code=code, item=item, at=value["order"][0], targets=value["targets"],
                         fixed=value["fixed"], failed404="link" in value["targets"]))
    return dict(version=1, updatedAt=max(v["order"][0] for v in state.values()), rows=rows)
