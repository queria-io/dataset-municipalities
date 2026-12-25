from municipalities.notices import NOTICE_COLUMNS, SOURCE_COLUMNS, Crawl, Notice
from scripts import build_notices


def test_a_crawl_without_notices_keeps_the_published_ones(monkeypatch):
    def row(code: str) -> list:
        return [code, "proposal", "item", "題名", f"https://{code}.example/1", "", "", "", "", "", "2026-12-01", "2026-11-01"]

    listed = ["012025", "proposal", "https://012025.example/", "一覧", 1, "ok", "2026-11-01", "2026-12-01"]
    tables = {"notices": [row("011002"), row("012025")], "sources": [listed]}
    found = Notice("011002", "proposal", "item", "新しい題名", "https://011002.example/2", "", "", "", "", "")
    crawls = {"011002": [found], "012025": []}
    monkeypatch.setattr(build_notices, "published", lambda table, columns: tables[table])
    monkeypatch.setattr(build_notices, "sites", lambda: [(code, "") for code in crawls])
    monkeypatch.setattr(build_notices, "crawl", lambda code, top: Crawl(code, top, 1, 0, "", crawls[code]))

    notices, summary, _, pages = build_notices.full("2026-12-25")

    assert [dict(zip(NOTICE_COLUMNS, n))["url"] for n in notices] == ["https://011002.example/2", "https://012025.example/1"]
    assert notices[1] == row("012025")
    assert [s[0] for s in summary] == ["011002", "012025"]
    assert [p for p in pages if p[0] == "012025"] == [listed]
    assert all(len(p) == len(SOURCE_COLUMNS) for p in pages)
