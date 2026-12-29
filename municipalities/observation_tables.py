"""The archived observations (runs/*.jsonl.gz on the municipal-observations branch) as tables.

One check of an item is written as several records with the same check_id: its start, failed
requests, its result, and the comparisons with the last build. Here it becomes one row, with a
column for each step, so that a file that was not found, a search that failed, and a file that was
downloaded but not shaped are told apart.
"""

import functools
import gzip
import json
import re
import tarfile
import urllib.error
import urllib.request
from collections.abc import Iterable, Iterator
from pathlib import Path

import yaml

from municipalities import operation_signals, private_home

ROOT = Path(__file__).resolve().parent.parent
ARCHIVE = "https://codeload.github.com/queria-io/dataset-municipalities/tar.gz/refs/heads/municipal-observations"
RUN = re.compile(r"(?:^|/)runs/[0-9]+-[0-9]+\.jsonl\.gz$")

STEPS = ("discovery", "download", "shaping")
# The stage a check was in, as the step it belongs to
STEP_OF = {"discovery": 0, "download": 1, "parse": 2, "normalize": 2}
# Labels that end a check before the file is read as a table
SKIPS = ("document_only", "not_vector", "license_restricted", "license_unknown")
# Labels of a file whose columns are not enough to make a table
UNSHAPED = ("other_format", "missing_column")
COMPARISONS = {"id_comparison", "operations_comparison"}
IDS = {"idCompared": "ids_compared", "idChanged": "ids_changed", "idFormatOnly": "ids_format_only",
       "idRenumbered": "ids_renumbered", "idUnresolved": "ids_unresolved"}
# Whether personal names were replaced. It is preprocessing, recorded without the number of rows.
PRIVACY = "OP-04"

SCHEMAS = {
    "observations": {
        "check_id": "VARCHAR", "run_id": "BIGINT", "attempt": "INTEGER", "revision": "VARCHAR",
        "local_government_code": "VARCHAR", "item": "VARCHAR", "observed_at": "TIMESTAMPTZ", "elapsed_ms": "BIGINT",
        "discovery": "VARCHAR", "download": "VARCHAR", "shaping": "VARCHAR", "quality": "VARCHAR",
        "reason": "VARCHAR", "cause": "VARCHAR", "failed_requests": "INTEGER", "url_sha256": "VARCHAR",
        "rows": "BIGINT", "license": "VARCHAR", "license_source": "VARCHAR", "license_link": "VARCHAR",
        **{name: "BIGINT" for name in IDS.values()},
    },
    "preprocessing": {"check_id": "VARCHAR", "local_government_code": "VARCHAR", "item": "VARCHAR",
                      "kind": "VARCHAR", "code": "VARCHAR", "cause": "VARCHAR", "rows": "BIGINT"},
    "findings": {"check_id": "VARCHAR", "local_government_code": "VARCHAR", "item": "VARCHAR",
                 "kind": "VARCHAR", "code": "VARCHAR", "cause": "VARCHAR", "count": "BIGINT", "corrected": "BIGINT"},
}


@functools.cache
def codes() -> list[dict]:
    return yaml.safe_load((ROOT / "observation_codes.yml").read_text(encoding="utf-8"))


@functools.cache
def _causes() -> dict[tuple[str, str], str]:
    return {(c["kind"], c["code"]): c["cause"] for c in codes()}


def cause(kind: str, code: str) -> str:
    return _causes().get((kind, code), "source_file")


def fetch(url: str, target: Path) -> list[Path]:
    """The archived runs, downloaded in one request. Empty until the first run is archived."""
    try:
        with urllib.request.urlopen(url, timeout=300) as response, tarfile.open(fileobj=response, mode="r|gz") as tar:
            target.mkdir(parents=True, exist_ok=True)
            paths = []
            for member in tar:
                if member.isfile() and RUN.search(member.name):
                    path = target / Path(member.name).name
                    path.write_bytes(tar.extractfile(member).read())
                    paths.append(path)
            return sorted(paths)
    except urllib.error.HTTPError as error:
        if error.code == 404:
            return []
        raise


def records(path: Path) -> Iterator[dict]:
    with gzip.open(path, "rt", encoding="utf-8") as lines:
        yield from map(json.loads, lines)


def checks(rows: Iterable[dict]) -> Iterator[list[dict]]:
    """The records of each check, in the order they were written."""
    groups: dict[tuple, list[dict]] = {}
    for row in rows:
        groups.setdefault((row["run_id"], row["attempt"], row["check_id"]), []).append(row)
    return iter(groups.values())


def steps(final: dict | None, requests: list[dict]) -> tuple[tuple[str, str, str], str | None, str | None]:
    """How each step ended, why the check ended before a table was made, and what the reason comes from."""
    if final is None:
        return ("not_run",) * 3, "interrupted", cause("reason", "interrupted")
    state, at = final["state"], STEP_OF[final["stage"]]
    if state == "ready":
        return ("succeeded",) * 3, None, None
    if state == "empty":
        code = next((label for label in UNSHAPED if final["issues"].get(label)), None)
        return ("succeeded", "succeeded", "failed"), code or "no_rows", cause("label" if code else "reason",
                                                                              code or "no_rows")
    if state == "not_found":
        return ("none", "not_run", "not_run"), None, None
    if state == "unchecked":
        return ("not_run",) * 3, None, None
    if state == "incomplete":
        code = next((r["error"] for r in reversed(requests) if r["error"]), "incomplete_search")
        return ("failed", "not_run", "not_run"), code, "undetermined"
    if state == "skipped":
        code = next((label for label in SKIPS if final["issues"].get(label)), None)
        return ("succeeded", "succeeded" if at == 2 else "none", "none"), code, code and cause("label", code)
    ended = tuple("succeeded" if n < at else "failed" if n == at else "not_run" for n in range(3))
    code = final["error"] or "unknown"
    known = _causes().get(("reason", code))
    return ended, code, known or ("queria" if final["stage"] == "normalize" else "undetermined")


def tables(group: list[dict]) -> dict[str, list[dict]]:
    """The rows of one check for each table."""
    requests = [r for r in group if r["state"] == "request_failed"]
    final = next((r for r in reversed(group)
                  if r["state"] not in {"started", "request_failed", *COMPARISONS}), None)
    base = final or group[0]
    compared = next((r for r in group if r["state"] == "id_comparison"), {})
    ended, reason, reason_cause = steps(final, requests)
    issues, fixed = base["issues"], base["fixed"]
    key = {"check_id": base["check_id"], "local_government_code": base["lg_code"], "item": base["item"]}
    judged = ended[2] == "succeeded"
    licensing = base.get("licensing", {})
    operations: dict[str, int] = {}
    for row in group:
        if row is final or row["state"] in COMPARISONS:
            for code, count in row.get("operations", {}).items():
                operations[code] = max(operations.get(code, 0), count)
    privacy = operation_signals.PRIVACY_LABELS.get(base["item"], private_home.LABEL)
    observation = key | {
        "run_id": base["run_id"], "attempt": base["attempt"], "revision": base["revision"],
        "observed_at": base["at"], "elapsed_ms": base["elapsed_ms"], **dict(zip(STEPS, ended, strict=True)),
        "quality": "not_run" if not judged else
                   "failed" if any(n > fixed.get(label, 0) for label, n in issues.items()) else "succeeded",
        "reason": reason, "cause": reason_cause, "failed_requests": len(requests),
        "url_sha256": base["url_sha256"] or None, "rows": base["rows"] if ended[1] == "succeeded" else None,
        "license": licensing.get("license") or None, "license_source": licensing.get("origin"),
        "license_link": licensing.get("link"), **{name: compared.get(field) for field, name in IDS.items()},
    }
    return {
        "observations": [observation],
        "preprocessing": [
            *(key | {"kind": "setting", "code": code, "cause": cause("setting", code), "rows": None}
              for code in base["configured"]),
            *(key | {"kind": "correction", "code": label, "cause": cause("label", label),
                     "rows": base["corrections"].get(label)} for label in fixed),
            *(key | {"kind": "correction", "code": privacy, "cause": "source_file", "rows": None}
              for _ in range(operations.get(PRIVACY, 0))),
        ],
        "findings": [
            *(key | {"kind": "label", "code": label, "cause": cause("label", label), "count": n,
                     "corrected": fixed.get(label, 0)} for label, n in issues.items()),
            *(key | {"kind": "operation", "code": code, "cause": cause("operation", code), "count": n,
                     "corrected": None} for code, n in sorted(operations.items()) if code != PRIVACY),
        ],
    }


def write(con, runs: Iterable[Path], build: Path) -> None:
    """observations, preprocessing, findings and observation_code as Parquet files."""
    lines = {name: build / f"{name}.jsonl" for name in SCHEMAS}
    streams = {name: path.open("w", encoding="utf-8") for name, path in lines.items()}
    try:
        for run in runs:
            for group in checks(records(run)):
                for name, rows in tables(group).items():
                    streams[name].writelines(json.dumps(row, ensure_ascii=False) + "\n" for row in rows)
    finally:
        for stream in streams.values():
            stream.close()
    for name, schema in SCHEMAS.items():
        columns = ", ".join(f"'{column}': '{type_}'" for column, type_ in schema.items())
        con.execute(f"COPY (SELECT * FROM read_json(?, format = 'newline_delimited', columns = {{{columns}}}))"
                    " TO ? (FORMAT parquet)", [str(lines[name]), str(build / f"{name}.parquet")])
    con.execute("CREATE OR REPLACE TABLE observation_code (kind VARCHAR, code VARCHAR, cause VARCHAR, text VARCHAR,"
                " text_en VARCHAR)")
    con.executemany("INSERT INTO observation_code VALUES (?, ?, ?, ?, ?)",
                    [[c["kind"], c["code"], c["cause"], c["text"], c["text_en"]] for c in codes() if "text" in c])
    con.execute("COPY observation_code TO ? (FORMAT parquet)", [str(build / "observation_code.parquet")])
