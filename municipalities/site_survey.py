"""Find where every local government publishes its open data: the sites of the monthly survey.

Each government starts from the sites known so far (the Digital Agency's list with
corrections.csv, and the sites of the previous survey). When none of them opens, its
official website is searched for open data links. Each URL, and each link named like open data
on the pages it points to, is told apart by what it answers:
- ckan: /api/3/action/package_search answers (at the root or under /ckan), on the
  page's host or on a host its dataset links point to
- dataeye: a page served by DataEye
- shirasagi: a page served by SHIRASAGI
- arcgis: an ArcGIS Hub site
- site: a page on the government's own website
- other: any other page outside the government's own website
A catalog many governments share is asked once whether it opens, not once per government.
"""

import csv
import html
import json
import logging
import re
import threading
import time
import urllib.parse
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from functools import cache
from pathlib import Path

from municipalities import catalog, discovery, site

log = logging.getLogger(__name__)

ROOT = Path(__file__).resolve().parent.parent
WORKERS = 128


@dataclass(frozen=True)
class Site:
    """A site of a government. The dates are None for one that was never opened or not checked yet."""
    lg_code: str
    url: str
    title: str
    kind: str | None
    found_from: str  # list, top, section, path, sitemap, catalog, or the page that links to it
    status: str  # site.page()
    first_found_on: str
    last_opened_on: str | None
    last_checked_on: str


OPEN_DATA = re.compile(r"オープンデータ|open[-_ ]?data|データカタログ|data[-_ ]?catalog", re.I)
ANCHOR = re.compile(r"<a\s[^>]*href=[\"']([^\"'#]+)[\"'][^>]*>(.*?)</a>", re.I | re.S)
# Share buttons, translation and social media
IGNORED = re.compile(
    r"(^|\.)(twitter\.com|x\.com|facebook\.com|line\.me|instagram\.com|youtube\.com|tiktok\.com|"
    r"google\.[a-z.]+|translate\.goog|tsutaeru\.cloud|j-server\.com|hatena\.ne\.jp|adobe\.com)$"
)


# Hosts that did not answer. Their other pages are not asked in the same survey
_silent: set[str] = set()


def _page(url: str) -> tuple[str, str, str]:
    if site.origin(url) in _silent:
        return "no_response", "", ""
    status, final, text = site.page(url, limit=2_000_000, optional=True)
    if status == "no_response":
        _silent.add(site.origin(url))
    return status, final, text


def fetch(url: str) -> tuple[str, str]:
    """The final URL and the page text; empty when the page did not open."""
    return _page(url)[1:]


@cache
def shared_portals() -> dict[str, tuple[str, str]]:
    """The front page and kind of the catalogs many governments publish to, by host."""
    with (ROOT / "portals.csv").open(encoding="utf-8", newline="") as source:
        portals = [row["portal"] for row in csv.DictReader(source) if not row["lg_code"]]
    listed = {host(p): (p, catalog.kind(p)) for p in portals if p != catalog.ARCGIS}
    return listed | {name: (re.split(r"/(?:ckan_)?api/", endpoint)[0], kind)
                     for name, endpoint, kind, _ in discovery.PORTALS}


def shared_portal(url: str) -> tuple[str, str] | None:
    """The front page and kind of the shared catalog the URL is on."""
    return shared_portals().get(discovery.portal_host(url))


_front_lock = threading.Lock()
_fronts: dict[str, tuple[str, str]] = {}


def front(portal: str) -> tuple[str, str]:
    """The status and title of a shared catalog's front page, asked once."""
    with _front_lock:
        if portal not in _fronts:
            status, _, page = _page(portal)
            _fronts[portal] = status, title_of(page)
        return _fronts[portal]


def host(url: str) -> str:
    return urllib.parse.urlparse(url).hostname or ""


def anchors(base: str, page: str) -> list[tuple[str, str]]:
    links = [
        (site.join(base, href), re.sub(r"<[^>]+>|\s", "", text))
        for href, text in ANCHOR.findall(page)
    ]
    return [(u, t) for u, t in links if u.startswith("http") and not IGNORED.search(host(u))]


def title_of(page: str) -> str:
    m = re.search(r"<title[^>]*>(.*?)</title>", page, re.I | re.S)
    return re.sub(r"\s+", " ", html.unescape(m[1])).strip() if m else ""


@cache
def ckan_root(origin: str) -> str:
    for prefix in ("", "/ckan"):
        _, body = fetch(f"{origin}{prefix}/api/3/action/package_search?rows=0")
        try:
            if json.loads(body).get("success"):
                return origin + prefix
        except (ValueError, AttributeError):
            pass
    return ""


@cache
def shirasagi(origin: str) -> bool:
    """SHIRASAGI's open data answers its own package_search API."""
    _, body = fetch(f"{origin}/api/package_search?rows=1")
    try:
        return "package_search" in json.loads(body).get("help", "")
    except (ValueError, TypeError):
        return False


# A host named like a data catalog, kept even on a government's domain
PORTAL = re.compile(r"opendata|open-data|(^|\.)data\.|catalog|portal")


def government(h: str) -> bool:
    """A host that looks like a government's own website."""
    return bool(re.search(r"(^|\.)(city|town|vill|pref|metro)\.|\.lg\.jp$|\.go\.jp$", h))


def kind(url: str, page: str) -> tuple[str, str]:
    """(kind, catalog URL) of a page outside the government's website."""
    parts = urllib.parse.urlparse(url)
    origin = f"{parts.scheme}://{parts.netloc}"
    if parts.netloc.endswith(".arcgis.com"):
        return "arcgis", origin
    if ckan_root(origin):
        return "ckan", ckan_root(origin)
    # A front page whose dataset links go to a CKAN on another host
    for linked in dict.fromkeys(
        f"{q.scheme}://{q.netloc}" for u, _ in anchors(url, page)
        if (q := urllib.parse.urlparse(u)).netloc != parts.netloc and "/dataset" in q.path
    ):
        if ckan_root(linked):
            return "ckan", ckan_root(linked)
    if re.search(rf'href="({re.escape(origin)})?/datasets_condition', page):
        return "dataeye", origin
    if shirasagi(origin):
        return "shirasagi", origin
    return "other", url


# Section pages of a government's website that often hold the open data page
SECTION = re.compile(r"[市区町村県都府道]政|行政|統計|情報公開|情報化|ICT|DX|デジタル|分類|組織|まちづくり|計画")
COMMON_PATHS = ("/opendata/", "/opendata/index.html", "/open_data/", "/site/opendata/", "/shisei/opendata/",
                "/kurashi/opendata/", "/gyosei/opendata/", "/soshiki/opendata/")


def discover(top_url: str, dead: list[str]) -> tuple[list[str], str]:
    """Open data pages of a website without a listed one, and how they were found.

    In order: links from the top page, from its section pages, a common path, the sitemap
    (a page named like open data, or one with the file name of a listed page that no longer opens).
    """
    # A page moved by a website's renewal often keeps its numbered file name
    moved = {u.rstrip("/").rsplit("/", 1)[-1] for u in dead if re.search(r"/\d{3,}\.html?$", u)}
    base, top = fetch(top_url)
    if not top:
        return [], ""
    own = host(base)
    links = [(u, t) for u, t in anchors(base, top) if host(u) == own]

    def named(found: list[tuple[str, str]]) -> list[str]:
        return list(dict.fromkeys(u for u, t in found if OPEN_DATA.search(t + u)))[:3]

    if named(links):
        return named(links), "top"
    sections = list(dict.fromkeys(u for u, t in links if SECTION.search(t)))[:15]
    second = named([(u, t) for s in sections for u, t in anchors(*fetch(s)) if host(u) == own])
    if second:
        return second, "section"
    origin = f"{urllib.parse.urlparse(base).scheme}://{own}"
    for path in COMMON_PATHS:
        _, page = fetch(origin + path)
        if page and OPEN_DATA.search(title_of(page)):
            return [origin + path], "path"
    found = site.sitemap(origin, lambda u: bool(OPEN_DATA.search(u)) or u.rsplit("/", 1)[-1] in moved, children=30)
    return sorted(found, key=len)[:3], "sitemap"


CATALOGS = ("ckan", "dataeye", "shirasagi", "arcgis")


def survey(code: str, seeds: dict[str, tuple[str, str]], top: str, others: frozenset[str]) -> dict[str, tuple]:
    """The government's open data pages and the catalogs they are or link to:
    URL to (status, kind, title, found_from).

    seeds: the URLs known so far, with their title and where they were found.
    others: the top-page hosts of the other governments, whose pages are not followed
    (a prefecture's page links to each municipality's).
    """
    found: dict[str, tuple] = {}

    def outside(final: str) -> bool:
        return not (government(host(final)) or host(final) == host(top))

    def add(url: str, status: str, k: str | None, title: str, via: str) -> None:
        if url not in found or found[url][0] != "open":
            found[url] = (status, k, title, via)

    def read(url: str, title: str, via: str) -> None:
        if shared := shared_portal(url):
            add(url, front(shared[0])[0], shared[1], title, via)
            return
        status, final, page = _page(url)
        if status != "open" or not page:
            add(url, "error" if status == "open" else status, None, title, via)
            return
        k, catalog_url = kind(final, page)
        if k in CATALOGS:
            add(catalog_url, "open", k, title_of(page) or title, via)
        elif outside(final):
            add(url, "open", k, title_of(page) or title, via)
        # A page of the government's own website stays beside the catalog on another host it leads to
        if outside(final) or (k in CATALOGS and host(catalog_url) == host(final)):
            return
        add(url, "open", "site", title_of(page) or title, via)
        if via.startswith("http"):
            # Found from another page: its links are one step too far from the government's own pages
            return
        links = [u for u, t in anchors(final, page)
                 if host(u) != host(final) and host(u) not in others and OPEN_DATA.search(t + u)]
        for link in sorted(set(links), key=lambda u: (len(u), u)):
            follow(link, url)

    def follow(link: str, parent: str) -> None:
        # One row for a website, however many of its pages are linked
        name = discovery.portal_host(link)
        if any(discovery.portal_host(u) == name for u in found.keys() | seeds.keys()):
            return
        if shared := shared_portal(link):
            status, title = front(shared[0])
            add(shared[0], status, shared[1], title, parent)
            return
        final, page = fetch(link)
        if not page:
            return
        k, url = kind(final, page)
        if k in CATALOGS or (
            (PORTAL.search(host(final)) or not government(host(final)))
            and OPEN_DATA.search(title_of(page) + final)
        ):
            add(url, "open", k, title_of(page), parent)

    for url, (title, via) in seeds.items():
        read(url, title, via)
    if top and not any(status == "open" for status, *_ in found.values()):
        pages, via = discover(top, list(seeds))
        for url in pages:
            read(url, "", via)
    return found


def refresh(seeds: dict[str, dict[str, tuple[str, str]]], tops: dict[str, str], previous: list[Site],
            today: str, budget: float = 2400.0) -> list[Site]:
    """The sites of every government after a survey. After the budget (seconds) no further government
    is started; the governments checked longest ago go first. Those left out, and one whose pages
    could not be read as expected, keep their previous rows."""
    known = defaultdict(dict)
    for row in previous:
        known[row.lg_code][row.url] = row
    hosts = {code: host(url) for code, url in tops.items()}
    deadline = time.monotonic() + budget
    lock, done = threading.Lock(), []

    def one(code: str) -> list[Site]:
        if time.monotonic() > deadline:
            return list(known[code].values())
        others = frozenset(h for c, h in hosts.items() if c != code and h != hosts.get(code))
        try:
            found = survey(code, seeds[code], tops.get(code, ""), others)
        except Exception:  # noqa: BLE001 - one government failing leaves the others
            log.exception("%s: publication sites not updated", code)
            return list(known[code].values())
        with lock:
            done.append(code)
        rows = []
        for url, (status, k, title, via) in found.items():
            before = known[code].get(url)
            opened = today if status == "open" else before and before.last_opened_on
            rows.append(Site(code, url, title, k or (before and before.kind), via, status,
                             before.first_found_on if before else today, opened, today))
        return rows

    order = sorted(seeds, key=lambda code: min((r.last_checked_on for r in known[code].values()), default=""))
    with ThreadPoolExecutor(WORKERS) as pool:
        rows = [row for rows in pool.map(one, order) for row in rows]
    log.info("publication sites: %d of %d governments surveyed", len(done), len(seeds))
    return sorted(rows, key=lambda r: r.lg_code)


def newly_listed(publishers: dict[str, set[str]], directory: list[dict], today: str) -> list[Site]:
    """The governments with datasets in a shared catalog that is not among their sites yet.
    publishers: the governments with a dataset, by the catalog's host (discovery.refresh)."""
    known = {row["code"]: {discovery.portal_host(link["url"]) for link in row["sites"]} for row in directory}
    return [
        Site(code, portal, front(portal)[1], kind, "catalog", "open", today, today, today)
        for name, codes in publishers.items()
        for portal, kind in [shared_portals()[name]]
        for code in sorted(codes) if name not in known.get(code, ())
    ]
