"""One terminal observation per checked item, plus individual failed requests.

Never put source records, raw exception messages, credentials or URLs into the archive.
The URL digest can be matched against checks.source and the registration files.
"""
import functools
import hashlib
import json
import os
import sys
import time
import uuid
from collections import Counter
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlsplit

from municipalities import license_observation, operation_signals, private_home, private_owner

PREFIX = "municipal-observation-v1 "
_current = ContextVar("municipal_check", default=None)


def digest(url):
    return hashlib.sha256(url.encode()).hexdigest() if url else ""


def reason(error):
    code = getattr(error, "code", None)
    if isinstance(code, int):
        return f"HTTP_{code}"
    cause = getattr(error, "reason", None)
    return type(cause if isinstance(cause, Exception) else error).__name__


def request_failure(url, error):
    if check := _current.get():
        check.failures += 1
        check.emit("request_failed", url=url, error=error if isinstance(error, str) else reason(error))


def reject_publisher():
    if check := _current.get():
        check.publisher_mismatch = True


def page_unavailable():
    # Cached website misses must also make later items inconclusive.
    if check := _current.get():
        check.failures += 1


def stage(name, url=""):
    if check := _current.get():
        check.stage = name
        if url:
            check.url = url


def track_download(download):
    @functools.wraps(download)
    def tracked(url, format=""):
        stage("download", url)
        data = download(url, format)
        stage("parse")
        return data
    return tracked


def record_file_list(columns, rows):
    if check := _current.get():
        from municipalities import site
        check.file_list = license_observation.summarize(columns, rows, probe=site.license_status)


def column_counts(issues):
    # Keep the column category without recording source headings or values.
    counts = Counter()
    for issue in issues:
        if issue.label not in ("empty_code", "missing_code"):
            continue
        if issue.column in ("緯度", "経度"):
            key = "geo"
        elif "団体コード" in issue.column:
            key = "code"
        else:
            continue
        counts[key] += 1
        if issue.fixed:
            counts["fixed_" + key] += 1
    return counts


class Check:
    def __init__(self, code, item):
        self.code = code
        self.item = item
        self.started = time.monotonic()
        self.id = uuid.uuid4().hex
        self.stage = "discovery"
        self.url = ""
        self.failures = 0
        self.publisher_mismatch = False
        self.outcome = None
        self.configured = {}
        self.file_list = None

    def configure(self, entry):
        if entry.get("care_addresses") or entry.get("layout") in ("sorachi_aed", "eniwa_bicycles", "nemuro_evacuation"):
            self.configured["row_filter"] = 1
        for key in ("row_filter", "delimiter", "html_header", "sheet", "aliases", "additional_urls"):
            if key in entry:
                self.configured[key] = 1

    def emit(self, state, *, url="", error="", rows=0, issues=None, fixed=None, corrections=None, counts=None, breakdown=None,
             licensing=None, operations=None, id_compared=None, id_changed=None, id_format_only=None, id_renumbered=None, id_unresolved=None, id_base=None):
        record = dict(configured=self.configured, check_id=self.id, lg_code=self.code, item=self.item,
                      at=datetime.now(timezone.utc).isoformat(timespec="milliseconds"),
                      elapsed_ms=int((time.monotonic() - self.started) * 1000),
                      stage=self.stage, state=state, error=error, url_sha256=digest(url or self.url),
                      rows=rows, idCompared=id_compared, idChanged=id_changed,
                      idFormatOnly=id_format_only, idRenumbered=id_renumbered,
                      idUnresolved=id_unresolved, idBase=id_base,
                      issues=issues or {}, fixed=fixed or {}, corrections=corrections or {}, counts=counts or {})
        if state in ("failed", "request_failed") and operations is None:
            operations = operation_signals.check(self.item, state, {}, error=error, stage=self.stage)
        if licensing:
            record["licensing"] = licensing
        if operations:
            record["operations"] = operations
        categories = dict(breakdown or {})
        try:
            if urlsplit(url or self.url).hostname == "hinanmap.gsi.go.jp":
                categories["gsi"] = 1
        except ValueError:
            pass  # An invalid URL must not mask the original exception.
        if categories:
            record["breakdown"] = categories
        line = json.dumps(record, separators=(",", ":"), sort_keys=True)
        if os.getenv("GITHUB_ACTIONS") == "true":
            print(PREFIX + line, file=sys.stderr, flush=True)
        else:
            path = Path(os.getenv("MUNICIPAL_OBSERVATIONS", "logs/municipal-observations.jsonl"))
            path.parent.mkdir(parents=True, exist_ok=True)
            with path.open("a", encoding="utf-8") as stream:
                stream.write(line + "\n")

    def finish(self, source, result, *, searched, item=None):
        if not source and self.publisher_mismatch:
            self.outcome = "failed"
            self.emit("failed", error="publisher_mismatch")
            return
        if not source:
            state = "incomplete" if self.failures else "not_found" if searched else "unchecked"
            self.outcome = state
            self.emit(state)
            return
        labels = Counter(i.label for i in result.issues)
        counts = Counter()
        for issue in result.issues:
            if issue.count:
                counts[issue.label] += issue.count
        fixed = Counter(i.label for i in result.issues if i.fixed)
        hide = private_owner.hide if self.item == private_owner.ITEM else private_home.hide
        corrections = Counter(label for row in result.rows
                              for label in set(hide(self.item, row).get("_fixes", [])))
        failure = next((i for i in result.issues if i.label == "unreachable"), None)
        if failure:
            state = "failed"
        elif labels.keys() & {"document_only", "license_unknown", "license_restricted", "not_vector"}:
            state = "skipped"
        else:
            state = "ready" if result.rows else "empty"
        self.outcome = state
        error = failure.original.replace(" ", "_") if failure else ""
        operations = operation_signals.check(self.item, state, labels, counts=counts, corrections=corrections,
                                             error=error, stage=self.stage)
        if state == "ready" and item is not None:
            from municipalities import operation_checks
            operations = operation_signals.merge(operations, operation_checks.check(
                item, self.code, result.rows, modified=getattr(source, "modified", None)))
        # The presence of a privacy correction is sufficient. Do not publish affected row counts.
        for values in (labels, counts, fixed, corrections):
            values.pop(private_home.LABEL, None)
            values.pop(private_owner.LABEL, None)
        licensing = license_observation.inspect(source)
        if self.file_list is not None:
            licensing["list"] = self.file_list
            # Normalized tables fill missing columns with blanks and can include dataset-only rows.
            operations["OP-03"] = self.file_list["missing"]
        self.emit(state, licensing=licensing, url=source.url, rows=len(result.rows), issues=labels, fixed=fixed,
                  corrections=corrections, counts=counts, breakdown=column_counts(result.issues),
                  operations=operations, error=error)


@contextmanager
def observe(code, item):
    check = Check(code, item)
    token = _current.set(check)
    try:
        check.emit("started")
        yield check
    except Exception as error:
        check.emit("failed", error=reason(error))
        raise
    finally:
        _current.reset(token)
