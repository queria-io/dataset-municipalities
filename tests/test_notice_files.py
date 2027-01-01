import http.server
import importlib.util
import threading
from pathlib import Path

import duckdb
import pytest
import yaml

from municipalities import notice_files, site
from municipalities.notice_files import is_file, latest, retrieve, version

FILE = {"local_government_code": "011002", "kind": "tender_result", "url": "https://example.jp/a.pdf",
        "title": "入札結果", "page_url": "https://example.jp/results.html"}


def got(sha256: str, status: str = "open") -> dict:
    return {"status": status, "sha256": sha256, "bytes": 3, "media_type": "application/pdf",
            "etag": '"1"', "last_modified": ""}


def saver(*answers: dict):
    queue, asked = list(answers), []

    def save(url, folder, *, etag="", last_modified=""):
        asked.append((url, etag, last_modified))
        return queue.pop(0)

    return save, asked


def test_only_files_are_kept():
    assert is_file("https://example.jp/r6/kekka.PDF")
    assert is_file("https://example.jp/a.xlsx?x=1")
    assert not is_file("https://example.jp/results.html")
    assert not is_file("https://example.jp/results/")


def test_the_version_changes_with_the_urls_and_the_month():
    assert version(["b", "a"], "2026-12") == version(["a", "b"], "2026-12")
    assert version(["a"], "2026-12") != version(["a", "b"], "2026-12")
    assert version(["a"], "2026-12") != version(["a"], "2027-01")


def test_a_new_file_adds_a_row(tmp_path):
    save, asked = saver(got("s1"))
    rows = retrieve([FILE], [], tmp_path, save=save, now=lambda: "2026-12-25T00:00:00+00:00")
    assert rows == [{**FILE, "sha256": "s1", "bytes": 3, "media_type": "application/pdf", "etag": '"1"',
                     "last_modified": "", "retrieved_at": "2026-12-25T00:00:00+00:00"}]
    assert asked == [(FILE["url"], "", "")]


def test_the_same_content_adds_nothing_and_a_changed_content_keeps_both(tmp_path):
    first = retrieve([FILE], [], tmp_path, save=saver(got("s1"))[0], now=lambda: "2026-12-25T00:00:00+00:00")
    save, asked = saver(got("", "not_modified"))
    assert retrieve([FILE], first, tmp_path, save=save) == first
    assert asked == [(FILE["url"], '"1"', "")]
    assert retrieve([FILE], first, tmp_path, save=saver(got("s1"))[0]) == first
    changed = retrieve([FILE], first, tmp_path, save=saver(got("s2"))[0], now=lambda: "2027-01-25T00:00:00+00:00")
    assert [r["sha256"] for r in changed] == ["s1", "s2"]
    assert latest(changed)[FILE["url"]]["sha256"] == "s2"


def test_rows_of_files_no_longer_listed_or_no_longer_there_stay(tmp_path):
    first = retrieve([FILE], [], tmp_path, save=saver(got("s1"))[0])
    assert retrieve([], first, tmp_path, save=saver()[0]) == first
    assert retrieve([FILE], first, tmp_path, save=saver({"status": "not_found"})[0]) == first


def test_a_site_that_does_not_answer_is_left_for_the_next_run(tmp_path):
    files = [{**FILE, "url": f"https://example.jp/{i}.pdf"} for i in range(4)]
    answers = [got("s1"), {"status": "no_response"}, {"status": "no_response"}, {"status": "error"}]
    with pytest.raises(RuntimeError):
        retrieve(files, [], tmp_path, save=saver(*answers)[0])
    assert len(retrieve(files, [], tmp_path, save=saver(got("s1"), got("s2"), {"status": "no_response"}, got("s3"))[0])) == 3


class Handler(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path == "/robots.txt":
            self.send_error(404)
        elif self.headers.get("If-None-Match") == '"v1"':
            self.send_response(304)
            self.end_headers()
        else:
            self.send_response(200)
            self.send_header("Content-Type", "application/pdf")
            self.send_header("ETag", '"v1"')
            self.end_headers()
            self.wfile.write(b"%PDF-1.4 result")

    def log_message(self, *args):
        pass


def test_save_writes_the_file_under_its_hash_and_asks_with_the_etag(tmp_path, monkeypatch):
    monkeypatch.setattr(site, "WAIT", 0)
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        url = f"http://127.0.0.1:{server.server_port}/r6/kekka.pdf"
        got = notice_files.save(url, tmp_path)
        assert got["status"] == "open" and got["bytes"] == 15 and got["etag"] == '"v1"'
        assert got["path"] == tmp_path / f"{got['sha256']}.pdf"
        assert got["path"].read_bytes() == b"%PDF-1.4 result"
        assert notice_files.save(url, tmp_path, etag='"v1"') == {"status": "not_modified"}
        assert notice_files.save(url, tmp_path, limit=5) == {"status": "too_large"}
        assert [p.name for p in tmp_path.iterdir()] == [got["path"].name]
    finally:
        server.shutdown()


@pytest.mark.parametrize("folder", ["notices", "notice_files"])
def test_the_description_files_are_yaml(folder):
    root = Path(__file__).resolve().parent.parent / folder
    files = [*root.glob("datapackage.json"), *root.glob("tabledoc.yml"), *root.rglob("*.tabledoc.yml"), *root.rglob("*.fdl.yml")]
    assert len(files) > 1
    for file in files:
        assert isinstance(yaml.safe_load(file.read_text(encoding="utf-8")), dict), file


@pytest.fixture
def build():
    path = Path(__file__).resolve().parent.parent / "scripts" / "build_notice_files.py"
    spec = importlib.util.spec_from_file_location("build_notice_files", path)
    module = importlib.util.module_from_spec(spec)
    try:
        spec.loader.exec_module(module)
    except ModuleNotFoundError:
        pytest.skip("shared is not cloned")
    return module


def test_the_governments_are_cut_into_batches_by_the_number_of_files(build):
    files = {"a": [{}], "b": [{}, {}], "c": [{}], "d": [{}, {}, {}], "e": [{}]}
    units = {code: "v" for code in files}
    assert build.batches(units, files, 3) == [{"a": "v", "b": "v"}, {"c": "v", "d": "v"}, {"e": "v"}]
    assert build.batches(units, files, 100) == [units]


def test_rows_whose_files_are_not_in_the_dataset_are_dropped_and_their_governments_are_asked_again(build):
    con = duckdb.connect()
    con.execute(f"ATTACH ':memory:' AS {build.CATALOG}")
    build.drop_without_file(con)  # the first run has no table yet
    con.execute(f"CREATE SCHEMA {build.CATALOG}._source")
    con.execute(f"CREATE SCHEMA {build.CATALOG}.files")
    con.execute(f"CREATE TABLE {build.TABLE} ({', '.join(f'{c} VARCHAR' for c in build.COLUMNS)})")
    for code, sha256 in [("a", "a1"), ("b", "b1"), ("b", "b2"), ("c", "c1")]:
        con.execute(f"INSERT INTO {build.TABLE} (local_government_code, url, sha256) VALUES (?, ?, ?)",
                    [code, f"https://example.jp/{sha256}.pdf", sha256])
    con.execute(f"CREATE TABLE {build.CATALOG}._source._units AS SELECT unnest(['a', 'b', 'c']) AS unit")
    con.execute(f"CREATE TABLE {build.CATALOG}.files.files AS SELECT url, sha256 FROM {build.TABLE} "
                "WHERE sha256 IN ('a1', 'b1')")

    build.drop_without_file(con)

    assert con.execute(f"SELECT sha256 FROM {build.TABLE} ORDER BY ALL").fetchall() == [("a1",), ("b1",)]
    assert con.execute(f"SELECT unit FROM {build.CATALOG}._source._units").fetchall() == [("a",)]
