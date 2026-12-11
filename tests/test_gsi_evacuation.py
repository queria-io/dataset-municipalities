import pytest

from municipalities import gsi_evacuation, read


CSV = "https://hinanmap.gsi.go.jp/hinanjocp/defaultFtpData/csv/01517_2.csv"


def test_gsi_sources_keep_an_explicit_source_and_publish_gsi_attribution(tmp_path):
    sources = [{"lg_code": "015172", "url": "https://example.jp/direct.csv"}]
    (tmp_path / "01.csv").write_text(
        f"lg_code,url,modified\n015172,{CSV},2026-01-01\n"
        f"015181,{CSV.replace('01517', '01518')},2026-01-01\n"
    )
    item = gsi_evacuation.with_sources({"sources": sources}, tmp_path)
    assert item["sources"][0] == sources[0]
    assert item["sources"][1]["lg_code"] == "015181"
    assert item["sources"][1]["page_url"] in item["source_attributions"]
    assert item["aliases"]["共通ID"] == "ID"
    assert item["licenses"] == ["CC-BY-4.0", "JP-PDL-1.0"]


def test_gsi_download_rejects_a_csv_for_another_municipality(monkeypatch):
    data = "共通ID,施設・場所名\nE0151800000001,公民館\n".encode()
    monkeypatch.setattr(read.site, "get_bytes", lambda url, *, same_origin: data)
    with pytest.raises(ValueError, match="municipality 01517"):
        read.download(CSV, "CSV")
    assert read.download(CSV.replace("01517", "01518"), "CSV") == data
