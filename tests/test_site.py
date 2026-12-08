from municipalities import site

INDEX = """<sitemapindex>
<sitemap><loc>https://c.jp/kurashi/sitemap.dir.xml</loc></sitemap>
<sitemap><loc>https://c.jp/sangyo/nyusatsu/sitemap.dir.xml</loc></sitemap>
</sitemapindex>"""
CHILD = "<urlset><url><loc>https://c.jp/sangyo/nyusatsu/123.html</loc></url></urlset>"


def test_a_wanted_child_sitemap_stands_for_its_directory(monkeypatch):
    pages = {"https://c.jp/sitemap.xml": INDEX, "https://c.jp/sangyo/nyusatsu/sitemap.dir.xml": CHILD}
    monkeypatch.setattr(site, "get", lambda url, **_: (url, pages.get(url, "")))
    site._sitemap_index.cache_clear()
    found = site.sitemap("https://c.jp", lambda u: "nyusatsu" in u, children=1)
    assert found == ["https://c.jp/sangyo/nyusatsu/", "https://c.jp/sangyo/nyusatsu/123.html"]


def test_anchors_are_absolute_without_fragments():
    page = '<a href="/a.html#top">入札 <b>情報</b></a><a href="mailto:x@c.jp">mail</a>'
    assert site.anchors("https://c.jp/x/", page) == [("https://c.jp/a.html", "入札 情報")]


def test_unknown_charset_names_fall_back_to_cp932():
    raw = "入札・髙島".encode("cp932")
    assert site.decode(raw, "x-sjis") == "入札・髙島"
    assert site.decode(raw, "nonsense") == "入札・髙島"
    assert site.decode("入札".encode(), None) == "入札"
    assert site.decode(b'<meta charset="Shift_JIS">' + raw, None).endswith("入札・髙島")
