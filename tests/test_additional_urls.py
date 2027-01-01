from datetime import date

import pytest

from municipalities import read
from scripts import build_city

HEADER = "学校コード,学校種,学校名,緯度,経度,連絡先電話番号\r\n"
CITY = {"lg_code": "132098"}
FIRST, SECOND = "https://example.jp/primary.csv", "https://example.jp/junior.csv"
TODAY = date(2026, 12, 29)


def _item(monkeypatch, files):
    monkeypatch.setattr(read, "download", lambda url, *args: (HEADER + files[url]).encode())
    monkeypatch.setattr(build_city.time, "sleep", lambda seconds: None)
    item = next(i for i in build_city.load_items() if i["id"] == "educational_institution")
    source = {"lg_code": "132098", "title": "学校一覧", "page_url": "https://example.jp/", "url": FIRST,
              "additional_urls": [SECOND], "format": "CSV", "license": "cc-by"}
    return item | {"sources": [source]}


def test_a_list_split_into_files_becomes_one_table(monkeypatch):
    item = _item(monkeypatch, {FIRST: "B1,B1,第一小学校,35.5,139.4,(042)111-1111\r\n",
                               SECOND: "C1,C1,第一中学校,35.6,139.5,(042)222-2222\r\n,C1,第二中学校,35.6,139.5,\r\n"})
    source, result = build_city.judge_item(CITY, item, TODAY)
    assert source.url == FIRST
    assert [(r["学校名"], r["_source_url"]) for r in result.rows] == [
        ("第一小学校", FIRST), ("第一中学校", SECOND), ("第二中学校", SECOND)]
    assert len({r["national_key"] for r in result.rows}) == 3
    phones = [i.count for i in result.issues if (i.label, i.column) == ("value_format", "連絡先電話番号")]
    assert phones == [2]


def test_a_part_without_rows_fails_instead_of_publishing_the_rest(monkeypatch):
    item = _item(monkeypatch, {FIRST: "B1,B1,第一小学校,35.5,139.4,\r\n", SECOND: ""})
    with pytest.raises(ValueError, match="junior.csv"):
        build_city.judge_item(CITY, item, TODAY)
