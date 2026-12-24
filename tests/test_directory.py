import json
import threading
import duckdb
import pytest

from municipalities import catalog, directory, discovery, registered_sites, registry, site_survey
from municipalities.site_survey import Site


NAMES = [name | {"website_url": None} for name in registry.names()]


def surveyed(code, url, title, status="open", opened="2026-12-08"):
    return Site(code, url, title, "site", "list", status, "2026-12-08", opened, "2026-12-08")


def test_a_site_stays_until_its_page_is_gone():
    urls = {status: f"https://example.org/{status}" for status in ("refused", "no_response", "not_found")}
    rows = [surveyed("012131", url, status, status) for status, url in urls.items()]
    never = surveyed("012131", "https://example.org/never", "never", "refused", opened=None)
    [row] = directory.directory_rows([{"lg_code": "012131"}], {}, [*rows, never])
    assert [site["name"] for site in row[3]] == ["refused", "no_response"]
    assert row[-2] == 2


def test_directory_preserves_registration_and_prioritizes_catalog_survey():
    names = [{"lg_code": "012131"}, {"lg_code": "012025"}, {"lg_code": "012033"}]
    baseline = {"012131": {
        "name": "北海道苫小牧市",
        "listed": True,
        "sites": [
            {"url": "https://example.org/old", "name": "旧URL"},
            {"url": "https://example.org/extra", "name": "公式掲載先"},
        ],
    }}
    records = [
        surveyed("012131", "https://example.org/old", "", status="not_found"),
        surveyed("012131", "https://example.org/new", "新URL"),
        surveyed("012025", "https://example.com", "函館市"),
    ]

    registered, newly_discovered, unmeasured = list(directory.directory_rows(names, baseline, records))

    assert registered[3] == [
        {"url": "https://example.org/new", "name": "新URL"},
        {"url": "https://example.org/extra", "name": "公式掲載先"},
    ]
    assert registered[-2:] == (1, True)
    assert newly_discovered[3] == [{"url": "https://example.com", "name": "函館市"}]
    assert newly_discovered[-1] is False
    assert unmeasured[3] == []


def test_catalog_discovery_distinguishes_missing_and_measured_empty(tmp_path, monkeypatch):
    monkeypatch.delenv("FDL_WORKING", raising=False)
    monkeypatch.delenv("SYNC_MODE", raising=False)
    names = NAMES
    with duckdb.connect() as con:
        directory.copy_directory(con, tmp_path, names)
        assert con.execute("SELECT count(*) FROM directory_reference").fetchone() == (len(names),)
        assert con.execute("SELECT count(*) FROM catalog_items").fetchone() == (31,)
        assert con.execute("SELECT count(*) FROM catalog_item_discovery").fetchone() == (499,)
        rows = con.execute("""
            SELECT local_government_code, item_numbers
            FROM catalog_item_discovery
            WHERE local_government_code IN ('012106', '011002')
        """).fetchall()
        assert rows == [("012106", [])]
        counts = con.execute("""
            SELECT n, count(*) FROM (SELECT unnest(item_numbers) AS n FROM catalog_item_discovery)
            GROUP BY n ORDER BY n
        """).fetchall()
        assert dict(counts)[8] == 199


def test_discovery_refuses_incomplete_catalogue_page(monkeypatch):
    replies = iter([
        {"result": {"count": 2, "results": [{"id": "first", "title": "AED"}]}},
        {"result": {"count": 2, "results": [{"id": "first", "title": "AED"}]}},
    ])
    monkeypatch.setattr(discovery.site, "get_bytes", lambda *args, **kwargs: json.dumps(next(replies)).encode())
    with pytest.raises(ValueError, match="incomplete or repeated"):
        discovery.collect("https://example.org/ckan", 1)


def test_discovery_keeps_formats_and_page_of_each_dataset(monkeypatch):
    reply = {"result": {"count": 1, "results": [{
        "id": "1", "name": "aed", "title": "AED", "metadata_modified": "2026-04-01T00:00:00",
        "resources": [{"format": "csv"}, {"format": "PDF"}, {"format": "CSV"}, {"format": ""}],
    }]}}
    monkeypatch.setattr(discovery.site, "get_bytes", lambda *args, **kwargs: json.dumps(reply).encode())
    [row] = discovery.collect("https://data.bodik.jp/api/3/action/package_search", 1)
    assert (row["formats"], row["modified"]) == (["CSV", "PDF"], "2026-04-01")
    assert discovery.page_url(row, "https://yamaguchi-opendata.jp/ckan/api/3/action/package_search", "ckan") == (
        "https://yamaguchi-opendata.jp/ckan/dataset/aed")
    assert discovery.page_url(row, "https://iwate.dataeye.jp/ckan_api/package_search", "dataeye") == (
        "https://iwate.dataeye.jp/datasets/1")


def test_discovery_refresh_requires_attribution_and_preserves_measured_empty(monkeypatch):
    registry_rows = [
        {"lg_code": "012131", "name": "苫小牧市"},
        {"lg_code": "012025", "name": "函館市"},
        {"lg_code": "012033", "name": "小樽市"},
    ]
    entries = [
        {"code": "012131", "sites": [{"url": "https://odcs.bodik.jp/012131/"}]},
        {"code": "012025", "sites": [{"url": "https://data.bodik.jp"}]},
        {"code": "012033", "sites": [{"url": "https://data.bodik.jp"}, {"url": "https://example.net"}]},
    ]
    items = [{"no": 8, "keywords": ["AED"], "excludes": []}]
    monkeypatch.setattr(discovery, "collect", lambda *args: [
        {"title": "AED", "name": "aed", "organization": {"name": "012131"}},
        {"title": "未分類", "name": "other", "organization": {"name": "012025"}},
        {"title": "AED", "organization": {"name": "012033"}},
        {"title": "AED", "organization": {"name": "unknown"}},
    ])

    results, datasets, publishers = discovery.refresh(entries, registry_rows, items)
    assert publishers == {"data.bodik.jp": {"012131", "012025", "012033"}}
    assert {code: nums for code, (nums, _) in results.items()} == {"012131": [8], "012025": []}
    assert {code: [row[:2] for row in rows] for code, rows in datasets.items()} == {
        "012131": [("AED", "https://data.bodik.jp/dataset/aed")],
        "012025": [("未分類", "https://data.bodik.jp/dataset/other")],
    }



def test_ckan_title_requires_exact_municipality_organization():
    records = [
        {"title": title, "organization": {"name": code}}
        for title, code in [
            ("known long code", "012131"),
            ("known short code", "01213"),
            ("Tokyo prefix", "t131016"),
            ("invalid check digit", "012139"),
            ("unrelated slug", "chapter-012131"),
            ("unexpected prefix", "t012131"),
        ]
    ]
    assert list(discovery.title_by_code(records, "ckan", {"01213": "012131", "13101": "131016"}, {})) == [
        ("012131", "known long code"),
        ("012131", "known short code"),
        ("131016", "Tokyo prefix"),
    ]



def test_measurement_uses_current_portal_after_migration():
    previous = [{"url": "https://odcs.bodik.jp/012131/"}]
    new_catalog = {"url": "https://www.harp.lg.jp/opendata/"}
    information_page = {"url": "https://example.org/about"}
    assert discovery.measurement_sites(previous, [information_page, new_catalog]) == [new_catalog]
    assert discovery.measurement_sites(previous, [*previous, information_page]) == previous


def test_catalog_datasets_replace_measured_and_keep_unmeasured(tmp_path, monkeypatch):
    previous = {
        "catalog_item_discovery": [],
        "publication_sites": [
            ("012131", "https://example.org/old", "旧", "site", "list", "open", "2026-11-02", "2026-11-02", "2026-11-02"),
        ],
        "catalog_datasets": [
            ("012131", "旧AED", "https://data.bodik.jp/dataset/old", ["CSV"], "2025-01-01", "data.bodik.jp"),
            ("012025", "避難所", "https://data.bodik.jp/dataset/shelter", ["PDF"], "2025-01-01", "data.bodik.jp"),
        ],
    }
    monkeypatch.setattr(directory, "previous_rows", lambda con, table, columns: previous.get(table, []))
    monkeypatch.setenv("SYNC_MODE", "refresh-discovery")
    monkeypatch.setattr(discovery, "refresh", lambda *args: (
        {"012131": ([8], "2026-12-20")},
        {"012131": [("AED", "https://data.bodik.jp/dataset/aed", ["CSV"], "2026-12-01", "data.bodik.jp")]},
        {"data.bodik.jp": {"012131"}},
    ))
    monkeypatch.setattr(directory, "current_list", lambda previous: previous)
    monkeypatch.setattr(site_survey, "refresh", lambda seeds, tops, previous, today: previous)
    monkeypatch.setattr(site_survey, "front", lambda portal: ("open", "BODIK"))
    monkeypatch.setattr(discovery, "own_catalogs", lambda targets, measured: {
        "011002": [("統計書", "https://example.org/toukei", ["XLSX"], "", "example.org")],
    })
    with duckdb.connect() as con:
        directory.copy_directory(con, tmp_path, NAMES)
        rows = con.execute("""
            SELECT local_government_code, title FROM catalog_datasets
            WHERE local_government_code IN ('012131', '012025', '011002') ORDER BY 1
        """).fetchall()
        sites = con.execute(
            "SELECT url, found_from FROM publication_sites WHERE local_government_code = '012131'").fetchall()
    assert ("https://example.org/old", "list") in sites
    assert rows == [("011002", "統計書"), ("012025", "避難所"), ("012131", "AED")]


def test_own_catalogs_skip_measured_and_unreadable(monkeypatch):
    def listing(portal, organization):
        if portal == "https://broken.example":
            raise OSError("refused")
        return [catalog.Package("1", "統計書", "2026-04-01", "https://own.example/dataset/toukei", "",
                                [catalog.Resource("", "", "XLSX", ""), catalog.Resource("", "", "PDF", "")])]
    monkeypatch.setattr(catalog, "listing", listing)
    monkeypatch.setattr(discovery, "PAUSE", 0)
    targets = [
        {"lg_code": "011002", "portal": "https://own.example", "portal_organization": ""},
        {"lg_code": "012025", "portal": "https://broken.example", "portal_organization": ""},
        {"lg_code": "012131", "portal": "https://data.bodik.jp", "portal_organization": "012131"},
        {"lg_code": "012033", "portal": "", "portal_organization": ""},
    ]
    assert discovery.own_catalogs(targets, {"012131"}) == {
        "011002": [("統計書", "https://own.example/dataset/toukei", ["PDF", "XLSX"], "2026-04-01", "own.example")],
    }


def test_own_catalogs_stop_a_host_after_its_first_failure(monkeypatch):
    calls = []

    def listing(portal, organization):
        calls.append(organization)
        raise OSError("403")
    monkeypatch.setattr(catalog, "listing", listing)
    monkeypatch.setattr(discovery, "PAUSE", 0)
    targets = [{"lg_code": code, "portal": "https://data.bodik.jp", "portal_organization": code}
               for code in ("011002", "012025", "012033")]
    assert discovery.own_catalogs(targets, set()) == {}
    assert calls == ["011002"]


def test_own_catalogs_start_every_host_at_once(monkeypatch):
    release = threading.Event()

    def listing(portal, organization):
        if organization == "last":
            release.set()
        else:
            assert release.wait(10)
        return []
    monkeypatch.setattr(catalog, "listing", listing)
    monkeypatch.setattr(discovery, "PAUSE", 0)
    # Every host holds its reader until the last host is read: a pool smaller than the hosts
    # would never reach the last host, and the readers would give up
    targets = [
        {"lg_code": f"{i:06d}", "portal": f"https://host{i}.example",
         "portal_organization": "last" if i == 40 else ""}
        for i in range(1, 41)
    ]
    assert len(discovery.own_catalogs(targets, set())) == 40


def test_municipalities_without_rows_are_read_first():
    targets = [{"lg_code": str(code)} for code in range(20)]
    known = {str(code) for code in range(10)}
    order = [target["lg_code"] for target in discovery.reading_order(targets, known)]
    assert set(order[:10]) == {str(code) for code in range(10, 20)}
    assert set(order[10:]) == known


def test_the_published_list_reads_back_as_it_was(tmp_path):
    agency = registered_sites.first_list()
    with duckdb.connect() as con:
        directory.write_list(con, agency)
        con.execute("CREATE SCHEMA coverage; CREATE TABLE coverage.registered_catalogs AS FROM main.registered_catalogs")

        def rows(con, table, columns):
            return con.execute(f"SELECT {columns} FROM coverage.{table}").fetchall()

        with pytest.MonkeyPatch.context() as patch:
            patch.setattr(directory, "previous_rows", rows)
            assert directory.previous_list(con) == agency


def test_an_unreadable_list_keeps_the_previous_one(monkeypatch):
    previous = registered_sites.first_list()
    monkeypatch.setattr(registered_sites.site, "get_bytes", lambda url: b"")
    assert directory.current_list(previous) is previous
