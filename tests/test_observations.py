import gzip
import json
import os
import subprocess
from pathlib import Path
import urllib.error
from types import SimpleNamespace
from zipfile import ZipFile

import pytest

from municipalities import judge, observations, site
from scripts import archive_observations as archive, build_city, index_observations as index, observation_report


@pytest.fixture
def records(tmp_path, monkeypatch):
    path = tmp_path / "observations.jsonl"
    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)
    monkeypatch.setenv("MUNICIPAL_OBSERVATIONS", str(path))
    return lambda: [json.loads(line) for line in path.read_text().splitlines()]


def test_denied_request_and_failed_check_both_survive(records, monkeypatch):
    url = "https://example.test/private?secret=hidden"
    monkeypatch.setattr(site._Host, "allows", lambda self, url: False)
    with pytest.raises(OSError):
        with observations.observe("012041", "aed"):
            observations.stage("download", url)
            assert site.get_bytes(url) == b""
            raise OSError("hidden")
    start, failed, final = records()
    assert start["state"] == "started"
    assert failed["check_id"] == final["check_id"]
    assert (failed["error"], final["state"], final["error"]) == ("robots_denied", "failed", "OSError")
    assert failed["url_sha256"] == observations.digest(url)
    assert "hidden" not in str(records())
    assert all(archive.valid(r) for r in records())


def test_collect_keeps_http_failure_even_when_the_item_is_nonfatal(records, monkeypatch, tmp_path):
    url = "https://example.test/old.csv"
    item = {"id": "aed", "columns": [{"name": "名称"}],
            "sources": [{"lg_code": "012041", "url": url, "page_url": url, "format": "CSV"}]}
    def gone(*args, **kwargs):
        raise urllib.error.HTTPError(url, 404, "Not found", {}, None)
    monkeypatch.setattr(site, "open_url", gone)
    monkeypatch.setattr(build_city, "load_items", lambda: [item])
    monkeypatch.setattr(build_city, "BUILD", tmp_path)
    build_city.collect("asahikawa", {"lg_code": "012041", "portal": ""})
    _, request, result = records()
    assert request["error"] == result["error"] == "HTTP_404"
    assert result["stage"] == "download" and result["issues"] == {"unreachable": 1}


def test_unknown_and_not_found_are_different(records):
    with observations.observe("012041", "aed") as check:
        check.finish(None, None, searched=False)
    with observations.observe("012041", "aed") as check:
        check.finish(None, None, searched=True)
    with observations.observe("012041", "aed") as check:
        observations.request_failure("https://example.test/", TimeoutError())
        check.finish(None, None, searched=True)
    assert [r["state"] for r in records() if r["state"] != "started"] == ["unchecked", "not_found", "request_failed", "incomplete"]


def test_apply_archive_excludes_source_values_and_duplicate_step_logs(monkeypatch, capsys, tmp_path):
    monkeypatch.setenv("GITHUB_ACTIONS", "true")
    with observations.observe("012041", "aed") as check:
        check.finish(SimpleNamespace(url="https://example.test/a.csv"),
                     judge.Result([judge.Issue("renamed_column", original="private", fixed=True)], [],
                                  [{"名称": "private", "_fixes": ["missing_code", "missing_code"]}]), searched=True)
    line = "2026-12-23T00:00:00Z " + capsys.readouterr().err
    assert "private" not in line and "example.test" not in line
    path = tmp_path / "job.zip"
    with ZipFile(path, "w") as z:
        z.writestr("1_city.txt", observations.PREFIX + "{bad\n" + line)
        z.writestr("city/1_apply.txt", line)
    start, result = archive.extract(path, 101, 2, "a" * 40)
    assert result["fixed"] == {"renamed_column": 1}
    assert result["corrections"] == {"missing_code": 1}
    assert result["rows"] == 1 and result["attempt"] == 2
    assert not archive.valid(result | {"unknown": "value"})


def archived(attempt, **changes):
    return dict(run_id=1, attempt=attempt, revision="a" * 40, check_id=f"{attempt:032x}",
                at="2026-12-23T01:00:00.000+00:00", elapsed_ms=attempt, lg_code="012041",
                item="aed", url_sha256="b" * 64, error="", state="ready", stage="normalize",
                rows=1, configured={}, counts={}, corrections={}, fixed={}, issues={}) | changes


def test_city_history_keeps_latest_repeat_and_changes_in_order():
    rows = [archived(1), archived(2, item="school"), archived(3),
            archived(4, state="request_failed", error="HTTP_404"), archived(4),
            archived(5, configured={"sheet": 1}), archived(6, state="skipped"),
            archived(7, state="started"), archived(8, state="not_found"), archived(9, state="unchecked")]
    assert index.recent(rows[::-1]) == [rows[i] for i in [6, 5, 4, 3, 2, 1]]
    capped = index.recent([archived(i, rows=i) for i in range(1, 222)])
    assert len(capped) == 200 and capped[-1]["rows"] == 22


def test_city_history_rejects_untrusted_fields():
    for row in [archived(1, lg_code="../bad"), archived(1, raw="private")]:
        with pytest.raises(ValueError):
            index.stage_cities([json.dumps(row)])


def test_history_branch_preserves_earlier_attempts_without_touching_checkout(tmp_path):
    script = Path(archive.__file__).with_name("store_observations.sh")
    def git(*args):
        return subprocess.check_output(["git", *args], cwd=tmp_path)
    git("init", "--bare", "history.git")
    git("init", "-b", "test")
    git("remote", "add", "origin", str(tmp_path / "history.git"))
    attempts = {
        1: [archived(1, state="failed", error="HTTP_404"), archived(1, lg_code="012068")],
        2: [archived(2)],
    }
    payloads = {n: "".join(json.dumps(row) + "\n" for row in rows) for n, rows in attempts.items()}
    for number in (1, 1, 2):
        path = tmp_path / "observations"
        path.write_text(payloads[number])
        subprocess.run(["bash", str(script), str(path)], check=True, cwd=tmp_path,
                       env=os.environ | dict(RUNNER_TEMP=str(tmp_path), RUN_ID="1", ATTEMPT=str(number)))
    assert git("branch", "--show-current").strip() == b"test"
    assert git("ls-files") == b""
    for number in (1, 2):
        data = git("--git-dir=history.git", "show", f"municipal-observations:runs/1-{number}.jsonl.gz")
        assert gzip.decompress(data) == payloads[number].encode()
    def city(code):
        return json.loads(git("--git-dir=history.git", "show", f"municipal-observations:cities/{code}.json"))
    assert city("012041") == [attempts[2][0], attempts[1][0]]
    assert city("012068") == [attempts[1][1]]
    report = json.loads(git("--git-dir=history.git", "show", "municipal-observations:report.json"))
    assert report["version"] == 1
    assert [r["code"] for r in report["rows"]] == ["012041", "012068"]
    assert all(not r["targets"] for r in report["rows"])
    assert git("--git-dir=history.git", "rev-list", "--count", "municipal-observations").strip() == b"2"


def test_cached_unavailable_page_is_never_evidence_of_absence(records, monkeypatch):
    from municipalities import catalog
    requests = []
    url = "https://example.test/unavailable"
    def empty(url):
        requests.append(url)
        return "", ""
    monkeypatch.setattr(site, "get", empty)
    catalog._cached_page.cache_clear()
    for item in ("aed", "hospital"):
        with observations.observe("012041", item) as check:
            catalog._page(url)
            check.finish(None, None, searched=True)
    assert requests == [url]
    assert [r["state"] for r in records()] == ["started", "incomplete"] * 2
    catalog._cached_page.cache_clear()


def test_report_keeps_latest_terminal_result_per_item():
    gone = archived(1, state="failed", stage="download", error="HTTP_404")
    recovered = archived(2, at="2026-12-23T12:00:00+09:00")
    other = archived(1, item="hospital", issues={"date_format": 2}, fixed={"date_format": 1})
    first = observation_report.update({}, [gone, other])
    assert observation_report.report(first)["rows"][0]["failed404"]
    later = observation_report.update(first, [recovered])
    for state in ("started", "unchecked", "not_found", "incomplete", "request_failed"):
        assert observation_report.update(later, [archived(3, state=state, at="2026-12-25T00:00:00Z")]) == later
    assert later == observation_report.update(later, [gone, recovered])
    assert later == observation_report.update({}, [recovered, other, gone])
    report = observation_report.report(later)
    assert report["updatedAt"] == "2026-12-23T03:00:00.000000+00:00"
    assert not report["rows"][0]["targets"] and not report["rows"][0]["failed404"]
    assert report["rows"][1]["fixed"] == ["date"]
    assert not observation_report.report(observation_report.update({}, [gone | {"stage": "discovery"}]))["rows"][0]["failed404"]


def test_report_classifies_code_and_coordinates_at_collection(records):
    url = "https://example.test/source"
    issues = [judge.Issue("empty_code", column="所在地_全国地方公共団体コード", fixed=True),
              judge.Issue("missing_code", column="緯度"),
              judge.Issue("empty_code", column="経度"), judge.Issue("missing_column"),
              judge.Issue("renamed_column", fixed=True)]
    with observations.observe("012041", "aed") as check:
        check.finish(SimpleNamespace(url=url), judge.Result(issues, [], []), searched=True)
    row = records()[-1]
    assert archive.valid(row) and not archive.valid(row | {"breakdown": {"private": 1}})
    assert row["breakdown"] == {"code": 1, "fixed_code": 1, "geo": 2}
    state = observation_report.update({}, [archived(1) | row, archived(1, lg_code="010006")])
    result, = observation_report.report(state)["rows"]
    assert result["code"] == "012041"
    assert result["targets"] == ["code", "geo", "rename", "required"]
    assert result["fixed"] == ["code", "rename"]
    assert set(result) == {"code", "item", "at", "targets", "fixed", "failed404"}


def test_gsi_replacement_excludes_item_even_if_prior_run_arrives_later(records):
    with observations.observe("012041", "aed") as check:
        check.finish(SimpleNamespace(url="https://hinanmap.gsi.go.jp/other"),
                     judge.Result([], [], []), searched=True)
    assert records()[-1]["breakdown"] == {"gsi": 1}
    old = archived(1, issues={"renamed_column": 1})
    canonical = "https://hinanmap.gsi.go.jp/hinanjocp/defaultFtpData/csv/01204_2.csv"
    for gsi in (archived(2, breakdown={"gsi": 1}), archived(2, url_sha256=observations.digest(canonical))):
        state = observation_report.update(observation_report.update({}, [old]), [gsi])
        assert not observation_report.report(observation_report.update(state, [old]))["rows"]
