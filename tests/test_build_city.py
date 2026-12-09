from municipalities import catalog
from scripts import build_city

CHIBAN = {"keywords": ["地番"], "sources": [{"lg_code": "131016", "page_url": "https://example.jp/split"}]}


def package(id, page_url, modified):
    return catalog.Package(id, "地番参考図", modified, page_url, "CC BY 4.0",
                           [catalog.Resource(id, f"https://example.jp/{id}.csv", "CSV", modified)])


def test_a_prefecture_searches_each_bureau_and_leaves_files_split_by_municipality(monkeypatch):
    by_org = {"t000005": [package("split", "https://example.jp/split", "2026-02-01")],
              "t000008": [package("own", "https://example.jp/own", "2026-01-01")]}
    monkeypatch.setattr(build_city.catalog, "packages", lambda portal, org, item: by_org.get(org, []))
    tokyo = {"lg_code": "130001", "portal": "https://catalog.example.jp", "portal_organization": "t000005 t000008"}
    assert build_city.find(tokyo, CHIBAN).resource_name == "own"


def test_a_municipality_takes_any_file_of_its_organization(monkeypatch):
    monkeypatch.setattr(build_city.catalog, "packages",
                        lambda portal, org, item: [package("split", "https://example.jp/split", "2026-02-01")])
    chiyoda = {"lg_code": "131016", "portal": "https://catalog.example.jp", "portal_organization": "t131016"}
    assert build_city.find(chiyoda, CHIBAN).resource_name == "split"
