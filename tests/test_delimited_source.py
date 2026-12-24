from datetime import date

import pytest

from municipalities import read
from scripts import build_city


def test_only_configured_csv_uses_tabs():
    raw = '名称\t住所\r\n"小学校,分校"\t"甲\t乙"\r\n'.encode("cp932")
    assert read.read(raw, "CSV", delimiter="\t").rows == [["名称", "住所"], ["小学校,分校", "甲\t乙"]]
    assert read.read(b"a,b\tc\n1,2\t3\n", "CSV").rows == [["a", "b\tc"], ["1", "2\t3"]]


def test_tab_separated_public_facilities(monkeypatch):
    item = next(i for i in build_city.load_items() if i["id"] == "public_facility")
    city = {"lg_code": "143642"}
    raw = "名称\t住所\r\n小学校\t甲\r\n中学校\t乙\r\n".encode()
    monkeypatch.setattr(read, "download", lambda *args: raw)
    source, result = build_city.judge_item(city, item, date(2026, 12, 23))
    assert source.format == "CSV"
    assert [r["名称"] for r in result.rows] == ["小学校", "中学校"]
    assert [r["所在地_連結表記"] for r in result.rows] == ["甲", "乙"]
    raw = "名称,住所\r\n小学校,甲\r\n".encode()
    with pytest.raises(ValueError, match="No standard rows"):
        build_city.judge_item(city, item, date(2026, 12, 23))
