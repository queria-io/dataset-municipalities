from datetime import date

import pytest

from municipalities import monthly, read
from scripts import build_city


def test_months_across_year_boundary():
    entry = {"month": "2026-01", "url": "a", "previous_months": [{"month": "2025-12", "url": "b"}]}
    assert monthly.previous_urls(entry) == ["b"]
    for month, url in [("2025-11", "b"), ("2026-01", "b"), ("2025-12", "a")]:
        with pytest.raises(ValueError):
            monthly.previous_urls(entry | {"previous_months": [{"month": month, "url": url}]})


def test_monthly_rebuild(monkeypatch):
    item = next(i for i in build_city.load_items() if i["id"] == "food_business")
    current, prior = "https://example.jp/current.csv", "https://example.jp/prior.csv"
    source = {"lg_code": "132098", "title": "食品営業許可", "page_url": "https://example.jp/",
              "url": current, "format": "CSV", "license": "cc-by", "modified": "2026-02-28",
              "month": "2026-02", "previous_months": [{"month": "2026-01", "url": prior}]}
    header = "ID,施設名称,営業の種類,所在地_連結表記,廃業年月日\n"
    one = "1,第一,飲食店営業,○○町,\n"
    two = "1,第二,飲食店営業,○○町,2026-02-01\n"
    files = {current: header + one, prior: header + one + two}
    monkeypatch.setattr(read, "download", lambda url, *_: files[url].encode())
    monkeypatch.setattr(build_city.time, "sleep", lambda _: None)

    def run():
        return build_city.judge_item({"lg_code": "132098"}, item | {"sources": [source]}, date(2026, 3, 1))[1]

    rows = run().rows
    assert [r["_source_url"] for r in rows] == [current, prior]
    assert rows[1]["廃業年月日"] == "2026-02-01"
    assert len({r["national_key"] for r in rows}) == 2
    files[prior] = header + one
    assert len(run().rows) == 1
    source["monthly_extra_columns"] = ["補足"]
    files[prior] = "補足," + header + "旧様式," + two
    assert run().rows[1]["施設名称"] == "第二"
    for broken in (header, "ID\n1\n"):
        files[prior] = broken
        with pytest.raises(ValueError):
            run()
