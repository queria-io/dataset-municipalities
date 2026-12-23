"""Build the national report from the last completed check per municipality and item."""
import csv
from datetime import datetime, timezone
from pathlib import Path

from municipalities.observations import digest
from municipalities.rejected_sources import rejected

LABELS = {
    "renamed_column": "rename", "date_format": "date", "missing_column": "required",
    "number_format": "number", "rows_before_header": "head", "duplicate_row": "dup",
    "total_row": "sum", "latlng_swapped": "geo",
    "national_key_missing_id": "idMissing", "national_key_duplicate_id": "idDuplicate",
}
TERMINAL = {"ready", "empty", "failed", "skipped"}


def municipality_codes():
    with (Path(__file__).resolve().parents[1] / "names.csv").open(encoding="utf-8") as source:
        return {r["lg_code"] for r in csv.DictReader(source) if not r["dataset"].startswith("pref_")}


def categories(labels, breakdown, prefix=""):
    found = {key for label, key in LABELS.items() if labels.get(label)}
    return found | {key for key in ("code", "geo") if breakdown.get(prefix + key)}


def wrong_source(row):
    sources = rejected().get((row["lg_code"], row["item"]), {})
    return any(row["url_sha256"] == digest(url) and (not count or row["rows"] == count)
               for url, count in sources.items())


def update(previous, observations):
    # Keep an ordering key even for excluded sources. An older workflow may finish later.
    codes = municipality_codes()
    # The old cursor has no URL. Invalidate only affected pairs once, then
    # retain checks made with publisher validation, including their ordering.
    state = {k: v if tuple(k.split("/")) not in rejected() or v.get("publisherChecked")
             else {"order": v["order"], "publisherChecked": True}
             for k, v in previous.items() if k[:6] in codes}
    for row in observations:
        code = row["lg_code"]
        disappeared = row["state"] == "not_found" and row.get("operations", {}).get("OP-08")
        if code not in codes or (row["state"] not in TERMINAL and not disappeared):
            continue
        key = code + "/" + row["item"]
        at = datetime.fromisoformat(row["at"]).astimezone(timezone.utc).isoformat(timespec="microseconds")
        order = [at, row["run_id"], row["attempt"], row["check_id"]]
        prior = state.get(key, {})
        breakdown = row.get("breakdown", {})
        # The digest also identifies the canonical GSI files in older logs.
        gsi = digest(f"https://hinanmap.gsi.go.jp/hinanjocp/defaultFtpData/csv/{code[:5]}_2.csv")
        excluded = breakdown.get("gsi") or row["url_sha256"] == gsi or wrong_source(row)
        excluded = excluded or row.get("error") == "publisher_mismatch"
        # Count distinct comparison bases, not retries. A late job can change the
        # history without replacing the latest result. No row or source ID is kept.
        # Legacy "comparisons" recorded any raw difference, including date corrections.
        history = prior.get("renumberings", {})
        base = row.get("idBase")
        if base and not excluded and (base not in history or order > history[base][0]):
            history = {**history, base: [order, bool(row.get("idRenumbered"))]}
        if prior and order <= prior["order"]:
            if history:
                state[key] = prior | {"renumberings": history}
            continue
        current = {"order": order}
        if (code, row["item"]) in rejected():
            current["publisherChecked"] = True
        if history:
            current["renumberings"] = history
        if excluded or disappeared:
            current["licensing"] = dict(origin="excluded", license="", terms=[], link="unchecked",
                                        url_sha256=row["url_sha256"])
        elif "licensing" in row:
            current["licensing"] = row["licensing"] | {"url_sha256": row["url_sha256"]}
        if excluded:
            state[key] = current
            continue

        targets = categories(row["issues"], breakdown)
        fixed = categories(row["fixed"], breakdown, "fixed_") & targets
        if row["state"] == "failed" and row["stage"] == "download" and row["error"] == "HTTP_404":
            targets.add("link")
        if row.get("idRenumbered"):
            targets.add("idRenumbered")
        state[key] = current | dict(targets=sorted(targets), fixed=sorted(fixed),
                                    operations=row.get("operations", {}),
                                    idCompared=row.get("idCompared"), idChanged=row.get("idChanged"),
                                    idFormatOnly=row.get("idFormatOnly"), idBase=base,
                                    idRenumbered=row.get("idRenumbered"), idUnresolved=row.get("idUnresolved"))
    return state


def streak(value):
    if value.get("idRenumbered") is None or not value.get("idCompared") or not value.get("idBase"):
        return None
    count = 0
    for _, changed in sorted(value["renumberings"].values(), reverse=True):
        if not changed:
            break
        count += 1
    return count


def report(state):
    rows = []
    for key, value in sorted(state.items()):
        if "targets" not in value:
            continue
        code, item = key.split("/")
        targets = [key for key in value["targets"] if key != "idChanged"]
        rows.append(dict(code=code, item=item, at=value["order"][0], targets=targets,
                         fixed=value["fixed"], failed404="link" in value["targets"],
                         operations=value.get("operations", {}),
                         idCompared=value.get("idCompared"), idChanged=value.get("idChanged"),
                         idFormatOnly=value.get("idFormatOnly"), idStreak=streak(value),
                         idRenumbered=value.get("idRenumbered"), idUnresolved=value.get("idUnresolved")))
    return dict(version=1, updatedAt=max(v["order"][0] for v in state.values()), rows=rows)


def license_report(state):
    # Reuse the report cursor so that late jobs, removals and corrections have identical ordering.
    rows = []
    for key, value in sorted(state.items()):
        if "licensing" in value:
            code, item = key.split("/")
            rows.append(dict(code=code, item=item, at=value["order"][0], **value["licensing"]))
    return dict(version=1, updatedAt=max(v["order"][0] for v in state.values()), rows=rows)
