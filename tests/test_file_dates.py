import pytest

from municipalities import catalog, file_dates

PAGE = "https://catalog.dataeye.jp/datasets/171"


def source(page_url: str = PAGE, modified: str = "") -> catalog.Source:
    return catalog.Source(package_title="", resource_name="", url="https://catalog.dataeye.jp/resource_download/920",
                          format="CSV", modified=modified, page_url=page_url, license="")


@pytest.fixture
def pages(monkeypatch):
    opened = []

    def dataset(portal, dataset_id):
        opened.append((portal, dataset_id))
        return catalog.Package(dataset_id, "", "2022-06-24", PAGE, "", [])

    monkeypatch.setattr(catalog, "dataeye_dataset", dataset)
    return opened


def test_the_published_list_gives_the_date(monkeypatch, pages):
    monkeypatch.setattr(file_dates, "listed", lambda code: {source().url: "2024-03-05"})
    assert file_dates.enrich("112194", source()).modified == "2024-03-05"
    assert pages == []


def test_a_file_not_on_the_list_takes_the_date_of_its_dataset_page(monkeypatch, pages):
    monkeypatch.setattr(file_dates, "listed", lambda code: {})
    assert file_dates.enrich("112194", source()).modified == "2022-06-24"
    assert pages == [("https://catalog.dataeye.jp", "171")]


def test_a_page_that_is_not_a_catalog_dataset_is_not_opened(monkeypatch, pages):
    monkeypatch.setattr(file_dates, "listed", lambda code: {})
    assert file_dates.enrich("112194", source("https://www.city.example.jp/datasets/171")).modified == ""
    assert file_dates.enrich("112194", source("https://catalog.dataeye.jp/about")).modified == ""
    assert pages == []


def test_a_registered_date_is_kept(monkeypatch, pages):
    monkeypatch.setattr(file_dates, "listed", lambda code: pytest.fail("not needed"))
    assert file_dates.enrich("112194", source(modified="2025-01-01")).modified == "2025-01-01"


def test_a_page_that_does_not_open_leaves_the_date_empty(monkeypatch):
    def refused(portal, dataset_id):
        raise OSError("403")

    monkeypatch.setattr(file_dates, "listed", lambda code: {})
    monkeypatch.setattr(catalog, "dataeye_dataset", refused)
    assert file_dates.enrich("112194", source()).modified == ""
