import gzip
import io
import json
import tarfile
import urllib.error

import duckdb
import pytest

from municipalities import observation_tables as ot
from municipalities.operation_signals import CODES

BASE = {
    "check_id": "a" * 32, "lg_code": "112011", "item": "aed", "at": "2026-12-24T00:00:00+00:00", "elapsed_ms": 5,
    "stage": "normalize", "state": "ready", "error": "", "url_sha256": "", "rows": 3, "configured": {}, "issues": {},
    "fixed": {}, "corrections": {}, "counts": {}, "run_id": 1, "attempt": 1, "revision": "b" * 40,
}


def record(**changes):
    return BASE | changes


def observe(*records):
    return ot.tables(list(records))["observations"][0]


@pytest.mark.parametrize(("final", "steps", "reason", "cause"), [
    ({"state": "ready"}, "succeeded succeeded succeeded", None, None),
    ({"state": "empty"}, "succeeded succeeded failed", "no_rows", "undetermined"),
    ({"state": "empty", "issues": {"missing_column": 2}}, "succeeded succeeded failed", "missing_column",
     "source_file"),
    ({"state": "not_found", "stage": "discovery"}, "none not_run not_run", None, None),
    ({"state": "unchecked", "stage": "discovery"}, "not_run not_run not_run", None, None),
    ({"state": "incomplete", "stage": "discovery"}, "failed not_run not_run", "incomplete_search", "undetermined"),
    ({"state": "failed", "stage": "download", "error": "HTTP_404"}, "succeeded failed not_run", "HTTP_404",
     "undetermined"),
    ({"state": "failed", "stage": "parse", "error": "BadZipFile"}, "succeeded succeeded failed", "BadZipFile",
     "undetermined"),
    ({"state": "failed", "error": "ValueError"}, "succeeded succeeded failed", "ValueError", "queria"),
    ({"state": "failed", "stage": "parse", "error": "publisher_mismatch"}, "succeeded succeeded failed",
     "publisher_mismatch", "undetermined"),
    ({"state": "skipped", "stage": "download", "issues": {"document_only": 1}}, "succeeded none none",
     "document_only", "source_file"),
])
def test_each_step_has_its_own_result(final, steps, reason, cause):
    row = observe(record(state="started", stage="discovery", rows=0), record(**final))
    assert " ".join(row[step] for step in ot.STEPS) == steps
    assert (row["reason"], row["cause"]) == (reason, cause)


def test_a_check_without_a_result_is_not_a_failure():
    row = observe(record(state="started", stage="discovery"),
                  record(state="request_failed", stage="discovery", error="HTTP_503"))
    assert (row["discovery"], row["reason"], row["failed_requests"]) == ("not_run", "interrupted", 1)


def test_the_reason_of_an_incomplete_search_is_its_failed_request():
    row = observe(record(state="request_failed", stage="discovery", error="TimeoutError"),
                  record(state="incomplete", stage="discovery"))
    assert row["reason"] == "TimeoutError"


def test_comparisons_and_preprocessing_join_the_check():
    result = ot.tables([
        record(configured={"sheet": 1}, issues={"date_format": 2, "missing_column": 1},
               fixed={"date_format": 2}, corrections={"date_format": 9},
               operations={"OP-04": 1, "OP-10": 1, "OP-12": 0}),
        record(state="id_comparison", idCompared=3, idChanged=1),
        record(state="operations_comparison", operations={"OP-10": 4}),
    ])
    (row,) = result["observations"]
    assert (row["ids_compared"], row["ids_changed"], row["quality"]) == (3, 1, "failed")
    assert [(r["kind"], r["code"], r["rows"]) for r in result["preprocessing"]] == [
        ("setting", "sheet", None), ("correction", "date_format", 9), ("correction", "private_home", None)]
    assert [(r["code"], r["count"], r["corrected"]) for r in result["findings"]] == [
        ("date_format", 2, 2), ("missing_column", 1, 0), ("OP-10", 4, None), ("OP-12", 0, None)]


def test_owner_correction_is_not_a_home_or_a_finding():
    result = ot.tables([record(item="cultural_property", operations={"OP-04": 1})])
    correction, = result["preprocessing"]
    assert correction["code"] == "private_owner"
    assert correction["rows"] is None
    assert not result["findings"]


def test_every_operation_has_a_definition():
    assert {c["code"] for c in ot.codes() if c["kind"] == "operation"} == set(CODES) - {ot.PRIVACY}


def test_archive_becomes_parquet(tmp_path):
    archive = tmp_path / "archive.tar.gz"
    lines = "".join(json.dumps(record(check_id=c * 32)) + "\n" for c in "cd").encode()
    with tarfile.open(archive, "w:gz") as tar:
        for name, data in (("repo-x/runs/12-1.jsonl.gz", gzip.compress(lines)), ("repo-x/report.json", b"{}")):
            info = tarfile.TarInfo(name)
            info.size = len(data)
            tar.addfile(info, io.BytesIO(data))
    runs = ot.fetch(archive.as_uri(), tmp_path / "runs")
    assert [run.name for run in runs] == ["12-1.jsonl.gz"]
    with duckdb.connect() as con:
        ot.write(con, runs, tmp_path)
        count = "SELECT count(*) FROM read_parquet(?)"
        assert con.execute(count, [str(tmp_path / "observations.parquet")]).fetchall() == [(2,)]
        ot.write(con, [], tmp_path)
        for name, schema in ot.SCHEMAS.items():
            result = con.execute("SELECT * FROM read_parquet(?)", [str(tmp_path / f"{name}.parquet")])
            assert [c[0] for c in result.description] == list(schema)
            assert result.fetchall() == []


@pytest.mark.parametrize("code", [404, 503])
def test_only_a_missing_archive_is_empty(tmp_path, monkeypatch, code):
    def refuse(url, timeout):
        raise urllib.error.HTTPError(url, code, "", {}, None)

    monkeypatch.setattr(ot.urllib.request, "urlopen", refuse)
    if code == 404:
        assert ot.fetch("https://example.com", tmp_path) == []
    else:
        with pytest.raises(urllib.error.HTTPError):
            ot.fetch("https://example.com", tmp_path)
