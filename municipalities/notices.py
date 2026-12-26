"""Tenders, proposals and subsidies on a municipality's own website.

The crawl starts from the top page and its section pages, follows links named like
tenders or subsidies, and stays in pages whose title or breadcrumb names one of them.
Each page and each link on a list page is sorted by keyword rules; the matched rule is kept.
"""

import re
import time
import urllib.parse
from dataclasses import asdict, dataclass, field, replace
from datetime import date

import io
import json
import tempfile
from pathlib import Path

from pypdf import PdfReader

from municipalities.site import anchors, get, get_bytes, host, origin, sitemap, text
from municipalities.site import page as open_page

MAX_PAGES = 300
# A top page with this many links of its own site or fewer is a gate to the real top pages
GATE_LINKS = 10
MAX_DEPTH = 4

TOPIC = re.compile(r"入札|契約|発注|プロポーザル|公募|企画提案|補助|助成|支援金|奨励金|給付金|交付金")
SECTION = re.compile(r"くらし|暮らし|事業者|産業|ビジネス|しごと|仕事|市政|町政|村政|区政|行政|サイトマップ|サイト内案内|ページ一覧")
# URL paths of sections, for a sitemap.xml whose URLs carry no titles
TOPIC_PATH = re.compile(r"nyu+satsu|nyusatu|keiyaku|hachu|hacchu|proposal|puropo|kobo|koubo|hojo|josei|bid|tender|subsid", re.I)
SKIP = re.compile(r"\.(pdf|docx?|xlsx?|csv|zip|jpe?g|png|gif)$|^mailto:|^tel:|^javascript:", re.I)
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
# A link to a notice's PDF named only by its number ("日野市告示第192号", "公告文")
NUMBERED = re.compile(r"^(.{0,10}(告示|公告)第?\s*\d+\s*号|公告文|公告|入札公告)(\s|[（(\[［]|$)")
MAX_PDFS = 30
# The subject of a tender notice in its text
PDF_SUBJECT = (
    re.compile(r"([^\n。]{4,80}?)の(?:制限付き?|条件付き?|希望型|事後審査型|要件設定型)?(?:一般|指名)?競争入札"),
    re.compile(r"(?:件\s*名|工事名|業務名|委託名|案件名|物品名)[\s:：]+([^\n]{4,80})"),
)
COLLECTED = {"proposal", "tender_result", "tender_notice", "subsidy"}

ERA = {"令和": 2018, "平成": 1988}
DATE = r"(令和|平成)\s*(\d+|元)\s*年\s*(\d+)\s*月\s*(\d+)\s*日|(\d{4})\s*[年/.-]\s*(\d{1,2})\s*[月/.-]\s*(\d{1,2})(?!\d)"
PUBLISHED = re.compile(r"(?:更新日|掲載日|公開日|登録日)[：:\s]*(?:" + DATE + ")")
DEADLINE = re.compile(r"(?:締切|締め切り|提出期限|受付期限|申請期限|受付期間|募集期間|申請期間|提出期間)[^。\n]{0,40}?(?:～|~|〜|から|まで|：|:|\s)\s*(?:" + DATE + ")")


@dataclass(frozen=True)
class Notice:
    lg_code: str
    kind: str
    page_type: str  # item: its own page; list: a page listing several; link: a link on a list page; pdf: a numbered PDF on a list page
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


# A part of a <title> that names the website, not the page ("さいたま市", "中央区ホームページ", "鹿児島県 指宿市")
SITE_NAME = re.compile(
    r"^(.{1,8}[都道府県]\s*)?.{1,10}[都道府県市区町村](役所|役場)?\s*(公式|の)?\s*"
    r"(ホームページ|ウェブサイト|webサイト|サイト|ポータル|HP)?(へようこそ)?$", re.I
)
HEADING = re.compile(r"<h1[^>]*>(.*?)</h1>", re.I | re.S)


def page_title(page: str) -> str:
    """The title without the site name around a separator; the first heading when the title is only the site name."""
    m = re.search(r"<title[^>]*>(.*?)</title>", page, re.I | re.S)
    parts = [p for p in re.split(r"\s*[｜|／]\s*|\s+[-–—]\s+", text(m[1])) if p] if m else []
    named = [p for p in parts if not SITE_NAME.match(p)]
    if named or not parts:
        return named[0] if named else ""
    headings = [h for h in (text(h) for h in HEADING.findall(page)) if h and not SITE_NAME.match(h)]
    return headings[0] if headings else parts[0]


def breadcrumb(page: str) -> str:
    m = BREADCRUMB.search(page)
    if not m:
        return ""
    marked = re.sub(r"</(a|li|span)>", "\x00", m[2], flags=re.I)
    parts = re.split(r"\x00|[>＞›»]|&gt;", text(marked).replace("&gt;", ">")) if marked else []
    return " > ".join(p.strip() for p in parts if p.strip() and p.strip() != "/")


def to_date(m: re.Match) -> str:
    """The date as YYYY-MM-DD; empty when it is not a calendar date (a page's typo)."""
    era, year, month, day, y, mo, d = m.groups()[-7:]
    if era:
        y, mo, d = ERA[era] + (1 if year == "元" else int(year)), month, day
    try:
        return date(int(y), int(mo), int(d)).isoformat()
    except ValueError:
        return ""


def first_date(pattern: re.Pattern, body: str) -> str:
    for match in pattern.finditer(body):
        if value := to_date(match):
            return value
    return ""


@dataclass(frozen=True)
class Issue:
    """A problem in a municipality's page, kept so that it can be reported to the municipality."""
    lg_code: str
    page_url: str
    problem: str  # date_not_on_calendar
    value: str


def bad_dates(lg_code: str, url: str, body: str) -> list[Issue]:
    """The published and deadline dates of a page that are not on the calendar."""
    found = [m for p in (PUBLISHED, DEADLINE) for m in [p.search(body)] if m and not to_date(m)]
    return [Issue(lg_code, url, "date_not_on_calendar", m[0]) for m in found]


def is_list(links: list[tuple[str, str]]) -> bool:
    """A page with five or more links to collected kinds lists several notices."""
    return sum(1 for _, t in links if kind_of(t)[0] in COLLECTED) >= 5


def notices(lg_code: str, url: str, page: str, *, listing: bool | None = None) -> list[Notice]:
    """The notices on one page: the page itself, and the links when it is a list.

    listing=True reads a page already known as a list, even when it now has fewer links."""
    title, crumb = page_title(page), breadcrumb(page)
    body = text(page)
    links = anchors(url, page)
    listing = is_list(links) if listing is None else listing
    kind, rule = kind_of(title)
    own = [] if kind not in COLLECTED else [Notice(
        lg_code, kind, "list" if listing else "item", title, url, url, crumb,
        first_date(PUBLISHED, body), "" if listing else first_date(DEADLINE, body), rule,
    )]
    # On a tender notice page, a PDF named only by its number: its title is read from the PDF later
    numbered = [] if kind != "tender_notice" else [
        Notice(lg_code, "tender_notice", "pdf", t, u, url, crumb, "", "", "tender_notice:pdf")
        for u, t in dict.fromkeys(links)
        if u.lower().endswith(".pdf") and host(u) == host(url) and NUMBERED.search(t)
    ]
    if not listing:
        return own + numbered
    linked = [
        Notice(lg_code, k, "link", t, u, url, crumb, "", "", r)
        for u, t in dict.fromkeys(links)
        for k, r in [kind_of(t)]
        if k in COLLECTED and host(u) == host(url) and len(re.sub(r"[(（\[［].*$", "", t)) >= MIN_LINK_TITLE
    ]
    return own + linked + numbered


def pdf_subject(data: bytes) -> str:
    """The subject of a tender notice from the text of its PDF's first page."""
    try:
        body = PdfReader(io.BytesIO(data)).pages[0].extract_text() or ""
    except Exception:
        return ""
    return subject_of(body)


def subject_of(body: str) -> str:
    for pattern in PDF_SUBJECT:
        m = pattern.search(body)
        if m:
            return re.sub(r"\s+", " ", m[1]).strip(" 　「」『』")
    return ""


def titled(n: Notice) -> Notice:
    """A notice named only by its number, titled from its PDF (kept as is when none is read)."""
    subject = pdf_subject(get_bytes(n.url))
    number = m[1].strip() if (m := NUMBERED.search(n.title)) else n.title
    return replace(n, title=f"{subject}（{number}）") if subject else n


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
    return directory != origin(page_url) and url.startswith(directory + "/")


@dataclass(frozen=True)
class Crawl:
    lg_code: str
    top: str
    pages: int
    seconds: int
    error: str
    notices: list[Notice]
    issues: list[Issue] = field(default_factory=list)

    def summary(self) -> dict:
        d = asdict(self)
        d["notices"] = len(self.notices)
        return d


def top_directories(links: list[tuple[str, str]]) -> list[str]:
    """The index pages of the first-level directories a top page links to."""
    parts = [urllib.parse.urlparse(u) for u, _ in links]
    dirs = [f"{p.scheme}://{p.netloc}/{seg}/" for p in parts for seg in [p.path.strip("/").split("/")[0]]
            if "/" in p.path.strip("/") and seg]
    return list(dict.fromkeys(dirs))[:12]


def crawl(lg_code: str, top: str) -> Crawl:
    started = time.monotonic()
    status, base, page = open_page(top, html_only=True)
    if not page:
        # The status tells a site that refuses the crawler from one that did not answer
        status = "empty" if status == "open" else status
        return Crawl(lg_code, top, 0, round(time.monotonic() - started), f"top page not opened: {status}", [])
    own = host(base)
    links = [(u, t) for u, t in anchors(base, page) if host(u) == own]
    sections = list(dict.fromkeys(u for u, t in links if SECTION.search(t)))[:20]
    for s in sections:
        links += [(u, t) for u, t in anchors(*get(s, html_only=True)) if host(u) == own]
    entries = [u for u, t in links if TOPIC.search(t)]
    if not entries:
        # A top page that names no section: the directories it links to
        for d in top_directories(links):
            entries += [u for u, t in anchors(*get(d, html_only=True)) if host(u) == own and TOPIC.search(t)]
    if not entries and len(links) <= GATE_LINKS:
        # A gate page (a choice between the residents' site and the tourists' one): the pages it links to
        for g in list(dict.fromkeys(u for u, _ in links if not SKIP.search(u)))[:GATE_LINKS]:
            inner = [(u, t) for u, t in anchors(*get(g, html_only=True)) if host(u) == own]
            inner += [(u, t) for s in list(dict.fromkeys(u for u, t in inner if SECTION.search(t)))[:20]
                      for u, t in anchors(*get(s, html_only=True)) if host(u) == own]
            entries += [u for u, t in inner if TOPIC.search(t)]
    if not entries:
        entries = sitemap(origin(base), lambda u: bool(TOPIC_PATH.search(u)))[:50]
    queue = list(dict.fromkeys((u, 0, "") for u in entries if not SKIP.search(u)))
    seen, found, issues, fetched = {u for u, _, _ in queue}, [], [], 0
    while queue and fetched < MAX_PAGES:
        url, depth, parent = queue.pop(0)
        final, page = get(url, html_only=True)
        fetched += 1
        if not page or host(final) != own or not in_section(page):
            continue
        # A notice's own page keeps the page of the section that links to it: the page to watch for the next one
        page_notices = [replace(n, page_url=parent) if parent and n.page_type == "item" else n
                        for n in notices(lg_code, final, page)]
        found += page_notices
        if page_notices:
            issues += bad_dates(lg_code, final, text(page))
        if depth >= MAX_DEPTH:
            continue
        for u, t in anchors(final, page):
            if u not in seen and host(u) == own and not SKIP.search(u) and follows(final, u, t):
                seen.add(u)
                queue.append((u, depth + 1, final))
    unique = list({(n.kind, n.url): n for n in found}.values())
    pdfs = [n for n in unique if n.page_type == "pdf"][:MAX_PDFS]
    unique = [n for n in unique if n.page_type != "pdf"] + [titled(n) for n in pdfs]
    error = "no section found" if not seen else ""
    issues = list(dict.fromkeys(issues))
    return Crawl(lg_code, top, fetched, round(time.monotonic() - started), error, unique, issues)


@dataclass(frozen=True)
class Source:
    """A list page to watch for one kind of notice, or the reason a municipality has none."""
    lg_code: str
    kind: str
    url: str  # empty when no list page is known for the kind
    title: str
    notices: int
    status: str  # ok; no_notices: opened but no notice of the kind; not_opened; without a URL, why none is known


def sources(lg_code: str, found: list[Notice], error: str = "") -> list[Source]:
    """The list pages of a crawl by kind, and one row without a URL for each kind that has none.

    A list page is a source for the kinds of its links, not for the kind of its own title. A page
    of the section that links to a notice's own page is a source too, however few it links to."""
    titles = {n.url: n.title for n in found if n.page_type == "list"}
    pages: dict[tuple[str, str], list[Notice]] = {}
    for n in found:
        if n.page_type not in ("item", "list") or (n.page_type == "item" and n.page_url != n.url):
            pages.setdefault((n.kind, n.page_url), []).append(n)
    listed = [
        Source(lg_code, kind, url, titles.get(url) or "", len(rows), "ok")
        for (kind, url), rows in pages.items()
    ]
    missing = sorted(COLLECTED - {s.kind for s in listed})
    reason = error.split(":")[0].replace(" ", "_") or "no_list_page"
    return listed + [Source(lg_code, kind, "", "", 0, reason) for kind in missing]


def with_known(found: list[Source], previous: list[Source]) -> list[Source]:
    """The sources of a crawl and the known pages it did not reach.

    A page that held notices when it was last opened stays a source when a crawl misses it (the
    top page did not open, the page limit was reached). The row without a URL of a kind goes
    when a known page stands for it."""
    reached = {(s.kind, s.url) for s in found}
    kept = [s for s in previous if s.url and s.status == "ok" and (s.kind, s.url) not in reached]
    kinds = {s.kind for s in kept}
    return [s for s in found if s.url or s.kind not in kinds] + kept


MAX_NEW_PAGES = 30


@dataclass(frozen=True)
class Watch:
    lg_code: str
    seen: list[Notice]  # every notice on the watched pages
    new: list[Notice]  # the ones not known before, with their own pages when they open
    sources: list[Source]
    issues: list[Issue]


def watch(lg_code: str, pages: list[Source], known: set[tuple[str, str]]) -> Watch:
    """Read the known list pages of a municipality again and return the notices not known before.

    known holds (kind, url) of the notices already collected. A new link is opened once to read
    its own page, which replaces the link when it is a notice of the same kind (it carries the
    dates), MAX_NEW_PAGES pages per municipality."""
    seen: list[Notice] = []
    opened: dict[str, bool] = {}
    for url in dict.fromkeys(s.url for s in pages):
        status, final, body = open_page(url, html_only=True)
        opened[url] = status == "open"
        if opened[url]:
            seen += [replace(n, page_url=url, url=url if n.url == final else n.url)
                     for n in notices(lg_code, final, body, listing=True)]
    seen = list({(n.kind, n.url): n for n in seen}.values())
    counts: dict[tuple[str, str], int] = {}
    for n in seen:
        if n.page_type != "list":
            counts[n.kind, n.page_url] = counts.get((n.kind, n.page_url), 0) + 1
    checked = [
        replace(s, notices=counts.get((s.kind, s.url), 0),
                status="not_opened" if not opened[s.url] else "ok" if counts.get((s.kind, s.url)) else "no_notices")
        for s in pages
    ]
    fresh = [n for n in seen if (n.kind, n.url) not in known]
    new, issues = [], []
    links = [n for n in fresh if n.page_type == "link" and not SKIP.search(n.url)][:MAX_NEW_PAGES]
    pdfs = [n for n in fresh if n.page_type == "pdf"][:MAX_PDFS]
    for n in links:
        final, body = get(n.url, html_only=True)
        own = [m for m in notices(lg_code, final, body) if m.url == final] if body and host(final) == host(n.url) else []
        new += [m for m in own if (m.kind, m.url) not in known]
        if own:
            issues += bad_dates(lg_code, final, text(body))
    titled_pdfs = {n.url: titled(n) for n in pdfs}
    new = [titled_pdfs.get(n.url, n) for n in fresh] + new
    return Watch(lg_code, seen, list({(n.kind, n.url): n for n in new}.values()), checked, list(dict.fromkeys(issues)))


# The columns of the tables built from the crawl, in order. crawled_at is the day the row was last
# seen on its page, first_seen_at the day it was first collected
NOTICE_COLUMNS = {
    "lg_code": "VARCHAR", "kind": "VARCHAR", "page_type": "VARCHAR", "title": "VARCHAR", "url": "VARCHAR",
    "page_url": "VARCHAR", "breadcrumb": "VARCHAR", "published": "DATE", "deadline": "DATE",
    "rule": "VARCHAR", "crawled_at": "DATE", "first_seen_at": "DATE",
}
SOURCE_COLUMNS = {
    "lg_code": "VARCHAR", "kind": "VARCHAR", "url": "VARCHAR", "title": "VARCHAR", "notices": "INTEGER",
    "status": "VARCHAR", "found_at": "DATE", "checked_at": "DATE",
}
CRAWL_COLUMNS = ["lg_code", "top", "pages", "seconds", "error", "notices", "crawled_at"]
CRAWL_TYPES = {"lg_code": "VARCHAR", "top": "VARCHAR", "pages": "INTEGER", "seconds": "INTEGER",
               "error": "VARCHAR", "notices": "INTEGER", "crawled_at": "DATE"}


def write_parquet(path: Path, types: dict[str, str], rows: list[list]) -> None:
    """Rows as a Parquet file with every column typed, empty strings as nulls."""
    import duckdb

    spec = "{" + ", ".join(f"'{c}': '{t}'" for c, t in types.items()) + "}"
    with tempfile.NamedTemporaryFile("w", suffix=".jsonl", encoding="utf-8") as f:
        for row in rows:
            f.write(json.dumps({c: (v if v != "" else None) for c, v in zip(types, row)}, ensure_ascii=False) + "\n")
        f.flush()
        duckdb.connect().execute(
            f"COPY (SELECT * FROM read_json('{f.name}', format='newline_delimited', columns={spec})) "
            f"TO '{path}' (FORMAT parquet)"
        )


ISSUE_TYPES = {"lg_code": "VARCHAR", "page_url": "VARCHAR", "problem": "VARCHAR", "value": "VARCHAR",
               "crawled_at": "DATE"}


def write_tables(build: Path, notices: list[list], crawls: list[list], issues: list[list], sources: list[list]) -> None:
    write_parquet(build / "notice.parquet", NOTICE_COLUMNS, notices)
    write_parquet(build / "source.parquet", SOURCE_COLUMNS, sources)
    write_parquet(build / "crawl.parquet", CRAWL_TYPES, crawls)
    write_parquet(build / "issue.parquet", ISSUE_TYPES, issues)
