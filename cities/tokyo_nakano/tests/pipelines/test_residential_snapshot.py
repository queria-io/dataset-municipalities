from datetime import date
from pathlib import Path
import sys
from urllib.error import HTTPError

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[4]))
import fetch  # noqa: E402


DAY = date(2026, 10, 26)


def test_catalog_checks_all_layer_dates():
    html = "".join(
        f'<tr data-layerid="{code}"><td class="c2">2026/10/26</td>'
        f'<td><a href="{fetch.BASE_URL}/{path}">data</a></td></tr>'
        for code, _, path in fetch.LAYERS
    )
    assert fetch.catalog_date(html) == DAY
    with pytest.raises(ValueError, match="different catalog data dates"):
        fetch.catalog_date(html.replace("2026/10/26", "2026/11/01", 1))
    with pytest.raises(ValueError, match="catalog layer or download URL changed"):
        fetch.catalog_date(html.replace("opendata_3001586.zip", "other.zip"))


def test_downloaded_file_must_still_match_provider(monkeypatch):
    source = {"url": "https://example.invalid/residence.zip", "etag": '"v1"', "last_modified": "time", "bytes": 3}
    headers = {"ETag": '"v1"', "Last-Modified": "time", "Content-Length": "3"}
    monkeypatch.setattr(fetch, "request", lambda *_args, **_kwargs: headers)
    fetch.verify_source(source)
    headers["ETag"] = '"v2"'
    with pytest.raises(ValueError, match="changed or has no reliable validator"):
        fetch.verify_source(source)
    headers["ETag"] = source["etag"] = 'W/"v1"'
    with pytest.raises(ValueError, match="changed or has no reliable validator"):
        fetch.verify_source(source)


@pytest.mark.parametrize("failure", ["transfer", "catalog", "file", "parse"])
def test_incomplete_snapshot_keeps_previous_input(monkeypatch, tmp_path, failure):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(fetch, "sleep", lambda _: None)
    previous = Path("data/residential/address_point.csv")
    previous.parent.mkdir(parents=True)
    previous.write_text("previous snapshot\n")
    dates = iter([DAY, date(2026, 11, 1) if failure == "catalog" else DAY])
    monkeypatch.setattr(fetch, "read_catalog_date", lambda: next(dates))

    downloaded = []

    def download(url, path, *, retries):
        assert retries == 0
        downloaded.append(url)
        if failure == "transfer" and len(downloaded) == 3:
            raise HTTPError(url, 429, "rate limit", {}, None)
        path.write_bytes(b"file")
        return {"url": url, "etag": '"v1"', "sha256": "hash", "last_modified": None, "bytes": 4}

    def verify(_source):
        if failure == "file":
            raise ValueError("changed file")

    def convert(_sources, _metadata, directory):
        assert failure == "parse"
        (directory / previous.name).write_text("partial snapshot\n")
        raise ValueError("invalid archive")

    monkeypatch.setattr(fetch, "fetch_file", download)
    monkeypatch.setattr(fetch, "verify_source", verify)
    monkeypatch.setattr(fetch, "convert", convert)
    with pytest.raises(HTTPError if failure == "transfer" else ValueError):
        fetch.main()
    assert len(downloaded) == (3 if failure == "transfer" else 4)
    assert previous.read_text() == "previous snapshot\n"
    assert list(Path("data").iterdir()) == [previous.parent]
