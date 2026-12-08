"""Tenders, proposals and subsidies on a municipality's own website.

The crawl starts from the top page and its section pages, follows links named like
tenders or subsidies, and stays in pages whose title or breadcrumb names one of them.
Each page and each link on a list page is sorted by keyword rules; the matched rule is kept.
"""

import html
import re
import time
import urllib.error
import urllib.parse
import urllib.request
import urllib.robotparser
from dataclasses import asdict, dataclass

USER_AGENT = "queria-build (+https://queria.io)"
WAIT = 2.0
MAX_PAGES = 300
MAX_DEPTH = 4

TOPIC = re.compile(r"入札|契約|発注|プロポーザル|公募|企画提案|補助|助成|支援金|奨励金|給付金|交付金")
SECTION = re.compile(r"くらし|暮らし|事業者|産業|ビジネス|しごと|仕事|市政|町政|村政|区政|行政|サイトマップ|サイト内案内|ページ一覧")
# URL paths of sections, for a sitemap.xml whose URLs carry no titles
TOPIC_PATH = re.compile(r"nyu+satsu|nyusatu|keiyaku|hachu|hacchu|proposal|puropo|kobo|koubo|hojo|josei|bid|tender|subsid", re.I)
SKIP = re.compile(r"\.(pdf|docx?|xlsx?|csv|zip|jpe?g|png|gif)$|^mailto:|^tel:|^javascript:", re.I)
ANCHOR = re.compile(r"<a\s[^>]*href=[\"']([^\"'#]+)[\"'][^>]*>(.*?)</a>", re.I | re.S)
BREADCRUMB = re.compile(
    r"<(nav|div|ol|ul|p)[^>]*(?:class|id|aria-label)=[\"'][^\"']*(?:pankuzu|breadcrumb|topicpath|crumb|パンくず)[^\"']*[\"'][^>]*>(.*?)</\1>",
    re.I | re.S,
)

# In order: the first rule that matches a title decides its kind
RULES = (
    ("rule", r"要綱|要領|基準|制度|約款|規則|心得|参加資格|資格審査|様式|電子入札|システム|条例|名簿|指名停止|ガイドライン|申請書|記載例|届出書|報告書|請求書|チェック表|募集要項|仕様書|質問|回答|実績|使途|効果検証|チラシ"),
    ("proposal", r"プロポーザル|企画提案|事業者を?募集|公募型"),
    ("tender_result", r"結果|落札|随意契約の公表"),
    ("tender_notice", r"入札公告|告示案件|発注情報|入札の(公告|お知らせ)|一般競争入札|指名競争入札|見積合わせ|見積合せ|発注予定|調達の実施|入札について|入札を実施|公告"),
    ("subsidy", r"補助金|助成|支援金|奨励金|給付金|補助事業|補助制度"),
)
# A link with a shorter text ("公告文", "助成金") does not name its notice
MIN_LINK_TITLE = 8
COLLECTED = {"proposal", "tender_result", "tender_notice", "subsidy"}

ERA = {"令和": 2018, "平成": 1988}
DATE = r"(令和|平成)\s*(\d+|元)\s*年\s*(\d+)\s*月\s*(\d+)\s*日|(\d{4})\s*[年/.-]\s*(\d{1,2})\s*[月/.-]\s*(\d{1,2})"
PUBLISHED = re.compile(r"(?:更新日|掲載日|公開日|登録日)[：:\s]*(?:" + DATE + ")")
DEADLINE = re.compile(r"(?:締切|締め切り|提出期限|受付期限|申請期限|受付期間|募集期間|申請期間|提出期間)[^。\n]{0,40}?(?:～|~|〜|から|まで|：|:|\s)\s*(?:" + DATE + ")")


@dataclass(frozen=True)
class Notice:
    lg_code: str
    kind: str
    page_type: str  # item: its own page; list: a page listing several; link: a link on a list page
    title: str
    url: str
    page_url: str
    breadcrumb: str
    published: str
    deadline: str
    rule: str


def kind_of(title: str) -> tuple[str, str]:
    """The kind of a title and the keyword that decided it."""
    for kind, pattern in RULES:
        m = re.search(pattern, title)
        if m:
            return kind, f"{kind}:{m[0]}"
    return "other", ""


def text(fragment: str) -> str:
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", fragment))).strip()


def page_title(page: str) -> str:
    """The title without the site name after a separator."""
    m = re.search(r"<title[^>]*>(.*?)</title>", page, re.I | re.S)
    return re.split(r"\s*[｜|／]\s*|\s+-\s+", text(m[1]))[0] if m else ""


def breadcrumb(page: str) -> str:
    m = BREADCRUMB.search(page)
    if not m:
        return ""
    marked = re.sub(r"</(a|li|span)>", "\x00", m[2], flags=re.I)
    parts = re.split(r"\x00|[>＞›»]|&gt;", text(marked).replace("&gt;", ">")) if marked else []
    return " > ".join(p.strip() for p in parts if p.strip() and p.strip() != "/")


def to_date(m: re.Match) -> str:
    era, year, month, day, y, mo, d = m.groups()[-7:]
    if era:
        return f"{ERA[era] + (1 if year == '元' else int(year)):04d}-{int(month):02d}-{int(day):02d}"
    return f"{int(y):04d}-{int(mo):02d}-{int(d):02d}"


def first_date(pattern: re.Pattern, body: str) -> str:
    m = pattern.search(body)
    return to_date(m) if m else ""


def anchors(base: str, page: str) -> list[tuple[str, str]]:
    links = [(urllib.parse.urljoin(base, html.unescape(h.strip())), text(t)) for h, t in ANCHOR.findall(page)]
    return [(u.split("#")[0], t) for u, t in links if u.startswith("http")]


def host(url: str) -> str:
    return urllib.parse.urlparse(url).hostname or ""


def is_list(links: list[tuple[str, str]]) -> bool:
    """A page with five or more links to collected kinds lists several notices."""
    return sum(1 for _, t in links if kind_of(t)[0] in COLLECTED) >= 5


def notices(lg_code: str, url: str, page: str) -> list[Notice]:
    """The notices on one page: the page itself, and the links when it is a list."""
    title, crumb = page_title(page), breadcrumb(page)
    body = text(page)
    links = anchors(url, page)
    listing = is_list(links)
    kind, rule = kind_of(title)
    own = [] if kind not in COLLECTED else [Notice(
        lg_code, kind, "list" if listing else "item", title, url, url, crumb,
        first_date(PUBLISHED, body), "" if listing else first_date(DEADLINE, body), rule,
    )]
    if not listing:
        return own
    linked = [
        Notice(lg_code, k, "link", t, u, url, crumb, "", "", r)
        for u, t in dict.fromkeys(links)
        for k, r in [kind_of(t)]
        if k in COLLECTED and host(u) == host(url) and len(re.sub(r"[(（\[［].*$", "", t)) >= MIN_LINK_TITLE
    ]
    return own + linked


def in_section(page: str) -> bool:
    """A page about tenders or subsidies, by its title or breadcrumb."""
    return bool(TOPIC.search(page_title(page) + " " + breadcrumb(page)))


def follows(page_url: str, url: str, title: str) -> bool:
    """A link worth opening from a page in the section.

    Its text names a topic or a collected kind, or it sits under the page's own directory
    (a directory below the site root, so a site with flat URLs is not followed whole).
    """
    if TOPIC.search(title) or kind_of(title)[0] in COLLECTED:
        return True
    directory = page_url.rsplit("/", 1)[0]
    root = f"{urllib.parse.urlparse(page_url).scheme}://{host(page_url)}"
    return directory != root and url.startswith(directory + "/")


class Site:
    """One website fetched politely: robots.txt and one request every WAIT seconds."""

    def __init__(self, top: str):
        # Read robots.txt with our own User-Agent: some sites refuse urllib's default one with 403,
        # which RobotFileParser.read() takes as "disallow everything"
        self.robots = urllib.robotparser.RobotFileParser()
        self.last = 0.0
        req = urllib.request.Request(urllib.parse.urljoin(top, "/robots.txt"), headers={"User-Agent": USER_AGENT})
        try:
            with urllib.request.urlopen(req, timeout=20) as r:
                self.robots.parse(r.read(500_000).decode("utf-8", errors="replace").splitlines())
        except urllib.error.HTTPError as e:
            self.robots.disallow_all = e.code in (401, 403)
            self.robots.allow_all = not self.robots.disallow_all
        except Exception:
            self.robots.allow_all = True

    def fetch_text(self, url: str) -> str:
        """The body of any text response; empty when disallowed or not opened."""
        return self.fetch(url, html_only=False)[1]

    def fetch(self, url: str, html_only: bool = True) -> tuple[str, str]:
        """The final URL and the HTML; empty when disallowed, not HTML or not opened."""
        if not self.robots.can_fetch(USER_AGENT, url):
            return "", ""
        time.sleep(max(0.0, self.last + WAIT - time.monotonic()))
        self.last = time.monotonic()
        req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
        try:
            with urllib.request.urlopen(req, timeout=20) as r:
                if html_only and "html" not in r.headers.get("content-type", ""):
                    return "", ""
                raw = r.read(3_000_000)
                charset = r.headers.get_content_charset() or (
                    m[1] if (m := re.search(rb"charset=[\"']?([\w-]+)", raw[:2000])) else "utf-8"
                )
                return r.geturl(), raw.decode(charset if isinstance(charset, str) else charset.decode(), errors="replace")
        except Exception:
            return "", ""


@dataclass(frozen=True)
class Crawl:
    lg_code: str
    top: str
    pages: int
    seconds: int
    error: str
    notices: list[Notice]

    def summary(self) -> dict:
        d = asdict(self)
        d["notices"] = len(self.notices)
        return d


def sitemap(site: "Site", origin: str) -> list[str]:
    """The URLs of /sitemap.xml named like a section.

    A sitemap index is followed one level, child sitemaps named like a section first
    (a site that keeps one sitemap per directory names the directory in the child's URL).
    A child sitemap's URL also stands for its directory.
    """
    def locs(url: str) -> list[str]:
        return re.findall(r"<loc>\s*([^<\s]+)", site.fetch_text(url))

    top = site.fetch_text(origin + "/sitemap.xml")
    found = locs_in(top)
    if "<sitemapindex" not in top:
        return [u for u in found if TOPIC_PATH.search(u)]
    children = sorted(found, key=lambda u: not TOPIC_PATH.search(u))[:10]
    dirs = [re.sub(r"[^/]*\.xml$", "", u) for u in found if TOPIC_PATH.search(u)]
    return dirs + [u for c in children for u in locs(c) if TOPIC_PATH.search(u)]


def locs_in(xml: str) -> list[str]:
    return re.findall(r"<loc>\s*([^<\s]+)", xml)


def top_directories(links: list[tuple[str, str]]) -> list[str]:
    """The index pages of the first-level directories a top page links to."""
    parts = [urllib.parse.urlparse(u) for u, _ in links]
    dirs = [f"{p.scheme}://{p.netloc}/{seg}/" for p in parts for seg in [p.path.strip("/").split("/")[0]]
            if "/" in p.path.strip("/") and seg]
    return list(dict.fromkeys(dirs))[:12]


def crawl(lg_code: str, top: str) -> Crawl:
    started = time.monotonic()
    site = Site(top)
    base, page = site.fetch(top)
    if not page:
        return Crawl(lg_code, top, 0, round(time.monotonic() - started), "top page not opened", [])
    own = host(base)
    links = [(u, t) for u, t in anchors(base, page) if host(u) == own]
    sections = list(dict.fromkeys(u for u, t in links if SECTION.search(t)))[:20]
    for s in sections:
        links += [(u, t) for u, t in anchors(*site.fetch(s)) if host(u) == own]
    entries = [u for u, t in links if TOPIC.search(t)]
    if not entries:
        # A top page that names no section: the directories it links to
        for d in top_directories(links):
            entries += [u for u, t in anchors(*site.fetch(d)) if host(u) == own and TOPIC.search(t)]
    if not entries:
        entries = sitemap(site, f"{urllib.parse.urlparse(base).scheme}://{own}")[:50]
    queue = list(dict.fromkeys((u, 0) for u in entries if not SKIP.search(u)))
    seen, found, fetched = {u for u, _ in queue}, [], 0
    while queue and fetched < MAX_PAGES:
        url, depth = queue.pop(0)
        final, page = site.fetch(url)
        fetched += 1
        if not page or host(final) != own or not in_section(page):
            continue
        found += notices(lg_code, final, page)
        if depth >= MAX_DEPTH:
            continue
        for u, t in anchors(final, page):
            if u not in seen and host(u) == own and not SKIP.search(u) and follows(final, u, t):
                seen.add(u)
                queue.append((u, depth + 1))
    unique = list({(n.kind, n.url): n for n in found}.values())
    error = "no section found" if not seen else ""
    return Crawl(lg_code, top, fetched, round(time.monotonic() - started), error, unique)
