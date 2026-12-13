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


AED = {"id": "aed", "keywords": ["AED"], "excludes": [], "columns": [{"name": "名称"}]}
LABELS = {"document_only": {"requirement": "項目の統一"}, "not_vector": {"requirement": "項目の統一"}}


def test_a_document_is_recorded_without_reading_it(monkeypatch):
    pdf = catalog.Package("1", "AED", "2026-01-01", "https://example.jp/aed", "",
                          [catalog.Resource("aed", "https://example.jp/aed.pdf", "PDF", "2026-01-01")])
    monkeypatch.setattr(build_city.catalog, "packages", lambda portal, org, item: [pdf])
    monkeypatch.setattr(build_city.read, "download", lambda *a: (_ for _ in ()).throw(AssertionError("downloaded")))
    city = {"lg_code": "252018", "portal": "https://catalog.example.jp", "portal_organization": "o"}
    source, result = build_city.judge_item(city, AED, None)
    assert [(i.label, i.original) for i in result.issues] == [("document_only", "PDF")]
    assert build_city.stage(source, result.issues, LABELS) == 0


def test_a_parcel_map_in_pdf_keeps_its_stage():
    source = catalog.Source("地番図", "地番図", "https://example.jp/a.pdf", "PDF", "", "https://example.jp", "")
    issues = [build_city.judge.Issue("not_vector", original="PDF")]
    assert build_city.stage(source, issues, LABELS) == 1
