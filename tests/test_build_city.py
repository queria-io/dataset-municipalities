from dataclasses import replace

from municipalities import catalog
from scripts import build_city

CHIBAN = {"keywords": ["地番"], "sources": [{"lg_code": "131016", "page_url": "https://example.jp/split"}]}


def package(id, page_url, modified):
    return catalog.Package(id, "地番参考図", modified, page_url, "CC BY 4.0",
                           [catalog.Resource(id, f"https://example.jp/{id}.csv", "CSV", modified)])


def test_a_prefecture_searches_each_bureau_and_leaves_files_split_by_municipality(monkeypatch):
    found = [replace(package("split", "https://example.jp/split", "2026-02-01"), organization="t000005"),
             replace(package("own", "https://example.jp/own", "2026-01-01"), organization="t000008"),
             replace(package("other", "https://example.jp/other", "2026-03-01"), organization="t131016")]
    monkeypatch.setattr(build_city.catalog, "packages", lambda portal, org, item: found)
    tokyo = {"lg_code": "130001", "portal": "https://catalog.example.jp", "portal_organization": "t000005|t000008"}
    assert build_city.find(tokyo, CHIBAN).resource_name == "own"


def test_a_municipality_takes_any_file_of_its_organization(monkeypatch):
    monkeypatch.setattr(build_city.catalog, "packages",
                        lambda portal, org, item: [package("split", "https://example.jp/split", "2026-02-01")])
    chiyoda = {"lg_code": "131016", "portal": "https://catalog.example.jp", "portal_organization": "t131016"}
    assert build_city.find(chiyoda, CHIBAN).resource_name == "split"
