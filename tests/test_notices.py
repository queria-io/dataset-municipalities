import importlib.util
from pathlib import Path

from municipalities import notices


def test_rules_decide_the_kind_in_order():
    assert notices.kind_of("令和8年度入札結果（工事案件）") == ("tender_result", "tender_result:結果")
    assert notices.kind_of("自動販売機の設置に係る一般競争入札の結果について")[0] == "tender_result"
    assert notices.kind_of("地域防災計画改定支援業務委託の公募型プロポーザルの実施について")[0] == "proposal"
    assert notices.kind_of("一般競争入札（令和8年11月16日公告分）のお知らせ")[0] == "tender_notice"
    assert notices.kind_of("住宅防犯対策補助金")[0] == "subsidy"
    # Rules and forms are not collected, even when they name a tender
    assert notices.kind_of("指名競争入札における業者の指名停止等措置要綱")[0] == "rule"
    assert notices.kind_of("補助金交付申請書[PDF：80.4KB]")[0] == "rule"
    assert notices.kind_of("ごみの分別")[0] == "other"


def test_dates_read_era_and_western_years():
    assert notices.first_date(notices.PUBLISHED, "更新日：令和8年11月26日") == "2026-11-26"
    assert notices.first_date(notices.PUBLISHED, "掲載日 2026年4月1日") == "2026-04-01"
    assert notices.first_date(notices.DEADLINE, "提出期限 令和元年5月7日（火）17時") == "2019-05-07"
    assert notices.first_date(notices.DEADLINE, "受付期間：令和8年4月1日から") == "2026-04-01"


def test_the_site_name_and_breadcrumb_are_read():
    page = (
        "<title>入札情報｜日野市公式ホームページ</title>"
        '<div class="pankuzu"><a href="/">ホーム</a> &gt; <a href="/shisei/">市政</a> &gt; 入札情報</div>'
    )
    assert notices.page_title(page) == "入札情報"
    assert notices.breadcrumb(page) == "ホーム > 市政 > 入札情報"
    assert notices.in_section(page)


def test_a_list_page_gives_its_links():
    links = "".join(f'<a href="/p/{i}.html">第{i}号 公募型プロポーザルの実施</a>' for i in range(5))
    page = f"<title>プロポーザル｜綾部市</title>{links}<a href='https://other.example/x'>補助金</a>"
    found = notices.notices("262030", "https://www.city.ayabe.lg.jp/category/p.html", page)
    assert [n.page_type for n in found] == ["list"] + ["link"] * 5
    assert {n.kind for n in found} == {"proposal"}


def test_flat_urls_are_followed_only_by_their_text():
    assert notices.follows("https://a.jp/nyusatsu/index.html", "https://a.jp/nyusatsu/1.html", "工事")
    assert not notices.follows("https://a.jp/0000004665.html", "https://a.jp/0000004666.html", "ごみ")
    assert notices.follows("https://a.jp/0000004665.html", "https://a.jp/0000004666.html", "入札結果")


def test_top_directories_are_the_first_level_ones():
    links = [("https://v.jp/gyoseijoho/koho/a.html", ""), ("https://v.jp/kanko/index.html", ""), ("https://v.jp/x.html", "")]
    assert notices.top_directories(links) == ["https://v.jp/gyoseijoho/", "https://v.jp/kanko/"]


def test_numbered_pdfs_on_a_tender_list_are_kept_for_their_titles():
    links = "".join(f'<a href="/k/{i}.pdf">日野市告示第{i}号 （PDF 900KB）</a>' for i in range(5))
    links += "".join(f'<a href="/n/{i}.html">令和8年度第{i}回一般競争入札の公告</a>' for i in range(5))
    page = f"<title>工事発注情報（制限付一般競争入札）｜日野市</title>{links}"
    found = notices.notices("132128", "https://www.city.hino.lg.jp/hachu/1.html", page)
    assert [n.title for n in found if n.page_type == "pdf"][:1] == ["日野市告示第0号 （PDF 900KB）"]


def test_the_subject_is_read_from_the_notice_text():
    body = "207\n　幹線市道Ⅰ-10 号線舗装補修工事（8-1）（電子入札案件）の制限付一般競争入札執行に伴う案件の\n公表について"
    assert notices.subject_of(body) == "幹線市道Ⅰ-10 号線舗装補修工事（8-1）（電子入札案件）"
    assert notices.subject_of("１ 件名　消防用ホース（消防団用）\n２ 数量") == "消防用ホース（消防団用）"


def test_date_extraction_rejects_invalid_dates_and_phone_prefixes():
    assert notices.first_date(notices.PUBLISHED, "掲載日 0164-33-21") == ""
    assert notices.first_date(notices.PUBLISHED, "掲載日 0164-01-1234") == ""
    assert notices.first_date(
        notices.DEADLINE,
        "提出期限 令和8年2月30日\n提出期限 令和8年3月2日",
    ) == "2026-03-02"


def test_a_date_that_is_not_on_the_calendar_is_left_empty():
    assert notices.first_date(notices.PUBLISHED, "更新日 0164年33月21日") == ""
    assert notices.first_date(notices.PUBLISHED, "更新日：令和8年2月30日") == ""


def test_a_date_not_on_the_calendar_is_kept_as_an_issue_of_the_page():
    found = notices.bad_dates("132128", "https://c.jp/1.html", "更新日 0164年33月21日 提出期限 令和8年4月1日まで")
    assert found == [notices.Issue("132128", "https://c.jp/1.html", "date_not_on_calendar", "更新日 0164年33月21")]


def _list_page(count: int) -> str:
    links = "".join(f'<a href="/p/{i}.html">第{i}号 公募型プロポーザルの実施</a>' for i in range(count))
    return f"<title>プロポーザル｜綾部市</title>{links}"


def test_list_pages_become_sources_and_every_kind_has_a_row():
    url = "https://www.city.ayabe.lg.jp/category/p.html"
    found = notices.notices("262030", url, _list_page(5))
    rows = notices.sources("262030", found)
    assert [(s.kind, s.url, s.title, s.notices, s.status) for s in rows if s.url] == [("proposal", url, "プロポーザル", 5, "ok")]
    assert sorted(s.kind for s in rows if not s.url) == ["subsidy", "tender_notice", "tender_result"]
    assert {s.status for s in rows if not s.url} == {"no_list_page"}
    assert {s.status for s in notices.sources("262030", [], "top page not opened")} == {"top_page_not_opened"}


def test_a_watch_returns_only_the_notices_not_known(monkeypatch):
    url = "https://www.city.ayabe.lg.jp/category/p.html"
    item = "<title>第5号 公募型プロポーザルの実施｜綾部市</title>提出期限 令和9年1月15日"
    monkeypatch.setattr(notices, "open_page", lambda u, html_only=False: ("open", u, _list_page(6)))
    monkeypatch.setattr(notices, "get", lambda u, html_only=False: (u, item))
    known = {("proposal", url)} | {("proposal", f"https://www.city.ayabe.lg.jp/p/{i}.html") for i in range(5)}
    result = notices.watch("262030", [notices.Source("262030", "proposal", url, "プロポーザル", 5, "ok")], known)
    assert [(n.url, n.page_type, n.deadline) for n in result.new] == [
        ("https://www.city.ayabe.lg.jp/p/5.html", "item", "2027-01-15")
    ]
    assert len(result.seen) == 7
    assert [(s.notices, s.status) for s in result.sources] == [(6, "ok")]


def test_a_watched_page_that_does_not_open_is_recorded(monkeypatch):
    monkeypatch.setattr(notices, "open_page", lambda u, html_only=False: ("no_response", "", ""))
    source = notices.Source("262030", "proposal", "https://www.city.ayabe.lg.jp/category/p.html", "プロポーザル", 5, "ok")
    result = notices.watch("262030", [source], set())
    assert (result.new, [(s.notices, s.status) for s in result.sources]) == ([], [(0, "not_opened")])


def test_a_known_page_the_crawl_missed_stays_a_source():
    page = "https://www.city.ayabe.lg.jp/category/p.html"
    previous = [
        notices.Source("262030", "proposal", page, "プロポーザル", 5, "ok"),
        notices.Source("262030", "subsidy", "https://www.city.ayabe.lg.jp/s.html", "補助金", 0, "not_opened"),
        notices.Source("262030", "tender_notice", "", "", 0, "no_list_page"),
    ]
    rows = notices.with_known(notices.sources("262030", [], "top page not opened"), previous)
    assert [(s.kind, s.url, s.status) for s in rows if s.url] == [("proposal", page, "ok")]
    assert sorted(s.kind for s in rows if not s.url) == ["subsidy", "tender_notice", "tender_result"]


def test_a_page_answered_with_408_is_asked_again(monkeypatch):
    import io
    import urllib.error

    from municipalities import site

    calls = []

    class Response(io.BytesIO):
        headers = __import__("email").message_from_string("content-type: text/html; charset=utf-8")

        def geturl(self):
            return "https://retry.example/a.html"

    def opened(request, *, timeout, same_origin=False):
        calls.append(request.full_url)
        if len(calls) == 1:
            raise urllib.error.HTTPError(request.full_url, 408, "", None, None)
        return Response(b"<title>a</title>")

    monkeypatch.setattr(site, "open_url", opened)
    monkeypatch.setattr(site, "_robots", lambda origin: type("R", (), {"can_fetch": lambda self, a, u: True})())
    monkeypatch.setattr(site, "WAIT", 0)
    assert site.page("https://retry.example/a.html", html_only=True) == ("open", "https://retry.example/a.html", "<title>a</title>")
    assert len(calls) == 2


def test_a_section_page_that_links_to_a_notice_is_a_source():
    section = "https://www.town.example.lg.jp/nyusatsu/index.html"
    item = notices.Notice("999999", "tender_notice", "item", "庁舎清掃業務の一般競争入札", "https://www.town.example.lg.jp/nyusatsu/1.html",
                          section, "", "", "", "tender_notice:一般競争入札")
    entry = notices.Notice("999999", "subsidy", "item", "住宅改修補助金", "https://www.town.example.lg.jp/hojo.html",
                           "https://www.town.example.lg.jp/hojo.html", "", "", "", "subsidy:補助金")
    rows = notices.sources("999999", [item, entry])
    assert [(s.kind, s.url, s.notices) for s in rows if s.url] == [("tender_notice", section, 1)]
    assert "subsidy" in {s.kind for s in rows if not s.url}


def test_the_site_name_is_not_the_title_wherever_it_stands():
    assert notices.page_title("<title>さいたま市／入札</title>") == "入札"
    assert notices.page_title("<title>補助金・助成 - 那須町公式ホームページ</title>") == "補助金・助成"
    assert notices.page_title("<title>中央区ホームページ</title><h1>中央区</h1><h1>入札・契約情報</h1>") == "入札・契約情報"
    assert notices.page_title("<title>鹿児島県 指宿市</title>") == "鹿児島県 指宿市"
    assert notices.page_title("<title>住宅防犯対策補助金｜日野市公式ホームページ</title>") == "住宅防犯対策補助金"


def build_notices():
    path = Path(__file__).resolve().parent.parent / "scripts" / "build_notices.py"
    spec = importlib.util.spec_from_file_location("build_notices", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def published_row(url, day, first="", page="https://a.jp/list", title="入札結果 1号工事"):
    return ["012343", "tender_result", "link", title, url, page, "", "", "", "tender_result:入札結果", day, first]


def test_earlier_versions_bring_back_only_the_notices_the_published_one_lacks():
    build = build_notices()
    current = [published_row("https://a.jp/1", "2026-12-25", "2026-12-25")]
    earlier = [published_row("https://a.jp/1", "2026-12-24"), published_row("https://a.jp/2", "2026-12-24"),
               published_row("https://a.jp/2", "2026-12-10"), published_row("https://a.jp/3", "2026-12-10", title="お知らせ")]
    notices, rows = build.restored(current, earlier)
    assert [(r[-2], r[-1]) for r in notices] == [("2026-12-25", "2026-12-24")]
    assert [(r[4], r[-2], r[-1]) for r in rows] == [("https://a.jp/2", "2026-12-24", "2026-12-10")]

    empty = ["012343", "tender_result", "", "", 0, "top_page_not_opened", "", "2026-12-25"]
    other = ["011002", "subsidy", "https://b.jp/list", "", 3, "ok", "2026-12-25", "2026-12-25"]
    pages = build.with_restored([empty, other], rows)
    assert ["012343", "tender_result", "https://a.jp/list", "", 1, "ok", "2026-12-24", "2026-12-24"] in pages
    assert other in pages and empty not in pages
