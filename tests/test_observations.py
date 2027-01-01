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
    assert failed["operations"] == {"OP-07": 1}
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
    assert result["operations"] == {"OP-19": 1}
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
        2: [archived(2, licensing=dict(origin="catalog", license="CC-BY", terms=["CC-BY"], link="unchecked"))],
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
    licensing = json.loads(git("--git-dir=history.git", "show", "municipal-observations:license.json"))
    row, = licensing["rows"]
    assert row["license"] == "CC-BY" and row["code"] == "012041"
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
    assert result["idCompared"] is result["idChanged"] is result["idStreak"] is None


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


@pytest.mark.parametrize("same_source", [True, False])
def test_id_comparison_attaches_only_to_its_check(records, monkeypatch, tmp_path, same_source):
    from contextlib import nullcontext
    base = "01a2a013-1d86-7b8e-acda-c2c2377d723b"
    work = tmp_path / "working.sqlite"
    work.touch()
    monkeypatch.setenv("FDL_WORKING", str(work))
    monkeypatch.setenv("FDL_DATA_PATH", str(tmp_path))
    monkeypatch.chdir(tmp_path)
    Path(".fdl").mkdir()
    Path(".fdl/parent.json").write_text(json.dumps({"fdl:commit": base, "name": "private"}))
    monkeypatch.setattr(build_city.duckdb, "connect", lambda: nullcontext(SimpleNamespace(execute=lambda *_: None)))
    monkeypatch.setattr(build_city.published, "columns", lambda *_: {})
    source = SimpleNamespace(url="https://example.org/private-aed.csv")
    before_url = source.url if same_source else "https://other.example.org/private-aed.csv"
    previous = [{"ID": f"00{i}", "名称": f"施設{i}", "所在地_連結表記": "町A", "出典URL": before_url}
                for i in (1, 2)]
    monkeypatch.setattr(build_city.id_history, "published_rows", lambda *_: previous)
    columns = ["ID", "名称", "所在地_連結表記"]
    item = {"id": "aed", "ods_no": 8, "row_name": "名称", "columns": [{"name": c} for c in columns]}
    result = judge.Result([], columns, [{"ID": f"00{i}", "名称": f"施設{3 - i}", "所在地_連結表記": "町A"}
                                        for i in (1, 2)])
    with observations.observe("012041", "aed") as check:
        check.finish(source, result, searched=True)
    build_city.audit_previous_ids("asahikawa", [(item, source, result)], checks={"aed": check})
    start, ready, comparison = records()
    assert "private" not in str(records())
    assert comparison["state"] == "id_comparison"
    assert comparison["idBase"] == base
    assert comparison["idRenumbered"] == (2 if same_source else 0)
    assert comparison["idUnresolved"] == (0 if same_source else 2)
    assert all(archive.valid(r) for r in records())
    for extra in ({"idCompared": True}, {"idChanged": -1}, {"idChanged": 3}, {"idFormatOnly": 3},
                  {"idRenumbered": True}, {"idUnresolved": -1}, {"idUnresolved": None},
                  {"idRenumbered": 3}, {"idFormatOnly": 1}, {"idBase": "raw"}):
        assert not archive.valid(comparison | extra)
    merged = index.checked_cities(map(json.dumps, [archived(1) | r for r in (comparison, ready, start)]))
    matched, = merged["012041"]
    assert matched["idCompared"] == matched["idChanged"] == 2
    assert matched["idFormatOnly"] == 0
    published, = observation_report.report(observation_report.update({}, [matched]))["rows"]
    assert published["operations"]["OP-18"] == matched["operations"]["OP-18"] == comparison["idRenumbered"]
    assert published["idRenumbered"] == comparison["idRenumbered"]
    assert published["idUnresolved"] == comparison["idUnresolved"]
    assert published["targets"] == (["idRenumbered"] if same_source else [])
    assert published["idStreak"] == int(same_source)
    assert matched["idBase"] == base and matched["check_id"] == check.id
    unmatched = index.checked_cities(map(json.dumps, [archived(1) | comparison, archived(2)]))
    assert "idChanged" not in unmatched["012041"][0]


def test_id_changes_once_per_base_even_when_runs_complete_out_of_order():
    def check(n, base, changed):
        return archived(n, idBase=f"00000000-0000-0000-0000-{base:012d}", idCompared=1, idChanged=changed,
                        idRenumbered=changed, idUnresolved=0, idFormatOnly=0)
    def result(state):
        return observation_report.report(state)["rows"][0]
    first = check(1, 1, 1)
    second = check(2, 2, 1)
    retried = check(3, 2, 1)
    third = check(4, 3, 1)
    state = observation_report.update({}, [second, first])
    later = observation_report.update(state, [third, retried, second])
    assert result(state)["idStreak"] == 2
    assert result(later)["idStreak"] == 3
    assert result(later)["targets"] == ["idRenumbered"] and not result(later)["fixed"]
    assert later == observation_report.update({}, [third, retried, first, second])
    corrected = observation_report.update(later, [check(5, 3, 0)])
    assert result(corrected)["idStreak"] == 0 and not result(corrected)["targets"]
    assert result(observation_report.update(corrected, [check(6, 4, 1)]))["idStreak"] == 1
    absent = observation_report.update(corrected, [archived(7)])
    assert result(absent)["idStreak"] is None and result(absent)["idCompared"] is None
    unknown = observation_report.update(corrected, [check(8, 5, 1) | {"idBase": None}])
    assert result(unknown)["idChanged"] == 1 and result(unknown)["idStreak"] is None
    initial = observation_report.update({}, [check(1, 1, 0) | {"idCompared": 0}])
    assert result(initial)["idCompared"] == 0 and result(initial)["idStreak"] is None


def test_missing_and_duplicate_source_ids_are_distinct_from_reassignment():
    labels = {"national_key_missing_id": 1, "national_key_duplicate_id": 1, "national_key_derived": 1}
    row = archived(1, issues=labels, fixed=labels)
    result, = observation_report.report(observation_report.update({}, [row]))["rows"]
    assert result["targets"] == result["fixed"] == ["idDuplicate", "idMissing"]
    assert result["idChanged"] is None


@pytest.mark.parametrize("formatted, unresolved", [(1, 0), (0, 1), (0, 0)])
def test_format_source_or_scheme_differences_interrupt_renumbering_streak(formatted, unresolved):
    def row(n):
        return archived(n, idCompared=1, idChanged=1, idFormatOnly=0, idUnresolved=0, idRenumbered=1,
                        idBase=f"00000000-0000-0000-0000-{n:012d}")
    middle = row(2) | {"idRenumbered": 0, "idFormatOnly": formatted, "idUnresolved": unresolved}
    state = observation_report.update({}, [row(1), middle])
    result, = observation_report.report(state)["rows"]
    assert not result["targets"] and result["idStreak"] == 0
    assert result["idChanged"] == 1 and result["idRenumbered"] == 0
    latest, = observation_report.report(observation_report.update(state, [row(3)]))["rows"]
    assert latest["idStreak"] == 1


def test_legacy_differences_do_not_count_as_renumbering():
    legacy = archived(1, idCompared=1, idChanged=1, idFormatOnly=0,
                      idBase="00000000-0000-0000-0000-000000000001")
    row, = index.checked_cities([json.dumps(legacy)])["012041"]
    state = observation_report.update({}, [row])
    old, = observation_report.report(state)["rows"]
    assert old["idRenumbered"] is old["idUnresolved"] is old["idStreak"] is None
    assert old["idChanged"] == 1 and not old["targets"]

    # The previous index used raw differences both for targets and for streaks.
    value = state["012041/aed"]
    value.pop("renumberings")
    value.pop("idRenumbered")
    value.pop("idUnresolved")
    value.update(targets=["idChanged", "rename"], fixed=["rename"],
                 comparisons={legacy["idBase"]: [value["order"], True]})
    migrated, = observation_report.report(state)["rows"]
    assert migrated["targets"] == ["rename"] and migrated["idStreak"] is None
    next_row = archived(2, idCompared=1, idChanged=1, idFormatOnly=0, idRenumbered=1, idUnresolved=0,
                        idBase="00000000-0000-0000-0000-000000000002")
    latest, = observation_report.report(observation_report.update(state, [next_row]))["rows"]
    assert latest["idStreak"] == 1 and latest["targets"] == ["idRenumbered"]


def test_previous_coverage_required_for_disappearance(records):
    checks = {}
    for item in ("aed", "school", "population", "evacuation_space", "library", "museum"):
        with observations.observe("012041", item) as check:
            if item == "population":
                observations.page_unavailable()
            if item == "school":
                check.finish(SimpleNamespace(url="https://example.org"), judge.Result([], [], []), searched=True)
            else:
                check.finish(None, None, searched=item != "museum")
            checks[item] = check
    with build_city.duckdb.connect() as con:
        con.execute("""
            ATTACH ':memory:' AS previous;
            CREATE SCHEMA previous.checks;
            CREATE TABLE previous.checks.coverage(item VARCHAR, url VARCHAR, "rows" INTEGER);
            INSERT INTO previous.checks.coverage VALUES
                ('aed', 'https://example.org', 4), ('school', 'https://example.org', 2),
                ('population', 'https://example.org', 4), ('library', '', 0),
                ('museum', 'https://example.org', 5), ('evacuation_space', 'https://hinanmap.gsi.go.jp/file.csv', 8)
        """)
        build_city.check_disappeared(con, checks)
    logs = [archived(1) | r | {"at": f"2026-12-31T00:00:{i:02d}Z"} for i, r in enumerate(records())]
    cities = index.checked_cities(map(json.dumps, reversed(logs)))
    history = {r["item"]: r for r in index.recent(cities["012041"])}
    assert history.keys() == {"population", "aed", "school"}
    assert history["aed"]["operations"] == {"OP-08": 1}
    assert history["school"]["operations"]["OP-22"] == 1
    latest = observation_report.update({}, cities["012041"])
    assert latest.keys() == {"012041/aed", "012041/school"}
    assert latest["012041/aed"]["operations"] == {"OP-08": 1}
    assert observation_report.update(latest, [archived(2, at="2027-01-01T00:00:00Z")])["012041/aed"]["operations"] == {}


def test_record_public_counts_without_exposing_home_data(records):
    rows = [{"名称": name, "緯度": "", "経度": ""} for name in ("見本宅", "見本宅前")]
    result = judge.Result([judge.Issue("rows_before_header", count=3, fixed=True)], [], rows)
    with observations.observe("012041", "aed") as check:
        check.finish(SimpleNamespace(url="https://example.org"), result, searched=True, item={"id": "aed"})
    ready = records()[-1]
    assert "見本" not in str(ready) and "private_home" not in str(ready)
    assert ready["operations"]["OP-04"] == 1
    assert ready["operations"]["OP-09"] == 3
    assert ready["operations"]["OP-14"] == 2
    assert archive.valid(ready)
    for invalid in ({"OP-24": 1}, {"OP-07": -1}, {"OP-14": True}, {"OP-04": 2}, {"OP-18": 1}, ["OP-03"]):
        assert not archive.valid(ready | {"operations": invalid})


def test_owner_correction_records_presence_only(records):
    rows = [{"所有者等": "見本太郎"}, {"所有者等": "見本氏"}]
    with observations.observe("012041", "cultural_property") as check:
        check.finish(SimpleNamespace(url="https://example.org"), judge.Result([], [], rows), searched=True)
    ready = records()[-1]
    assert ready["operations"]["OP-04"] == 1
    assert "見本" not in str(ready) and "private_owner" not in str(ready)
    assert archive.valid(ready)


def test_operational_labels_are_interpreted_only_where_applicable():
    from municipalities.operation_signals import check
    assert check("chiban", "skipped", {"license_unknown": 1})["OP-03"] == 1
    assert check("chiban", "ready", {"no_crs": 1})["OP-15"] == 1
    assert check("aed", "skipped", {"document_only": 1}) == {"OP-01": 1}
    assert check("aed", "failed", {}, stage="download", error="TimeoutError") == {"OP-07": 1}
    assert check("aed", "failed", {}, stage="discovery", error="HTTP_404") == {}
    assert check("aed", "failed", {}, stage="parse", error="HTTP_410") == {}


def test_wrong_publisher_is_removed_from_city_history_and_national_cursor():
    (code, item), sources = next(iter(observation_report.rejected().items()))
    url, count = next(iter(sources.items()))
    bad = archived(1, lg_code=code, item=item, url_sha256=observation_report.digest(url), rows=count or 1)
    fresh = archived(2, lg_code=code, item=item)
    assert index.recent([bad, fresh]) == [fresh]
    state = observation_report.update({}, [bad])
    assert not observation_report.report(state)["rows"]
    new = observation_report.update(state, [fresh])
    assert observation_report.report(new)["rows"]
    assert observation_report.update(new, []) == new
    legacy = {k: {f: v for f, v in row.items() if f != "publisherChecked"} for k, row in new.items()}
    assert not observation_report.report(observation_report.update(legacy, []))["rows"]
