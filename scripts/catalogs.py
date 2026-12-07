"""Write catalogs.csv: the open data sites and catalogs of every local government.

Starts from two lists:
- the Digital Agency's list of local governments publishing open data (up to three
  site URLs each): https://data.e-gov.go.jp/data/dataset/digi_20220315_0064
- the official site list (lg_code,name,prefecture_name,organization_type,url), whose
  top page is searched for open data links when the first list has none

Each URL, and each link named like open data on the pages it points to, is told apart by what it answers:
- ckan: /api/3/action/package_search answers (at the root or under /ckan), on the
  page's host or on a host its dataset links point to
- dataeye: a page served by DataEye
- shirasagi: a page served by SHIRASAGI
- arcgis: an ArcGIS Hub site
- site: a page on the government's own website
- other: any other page outside the government's own website

Usage: uv run python scripts/catalogs.py opendata_lg_list.csv official_sites.csv > catalogs.csv
"""

import csv
import html
import json
import re
import sys
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from functools import cache

USER_AGENT = "queria-build (+https://queria.io)"
TYPES = {"prefecture", "municipality", "designated_city", "special_ward"}
OPEN_DATA = re.compile(r"オープンデータ|open[-_ ]?data|データカタログ|data[-_ ]?catalog", re.I)
ANCHOR = re.compile(r"<a\s[^>]*href=[\"']([^\"'#]+)[\"'][^>]*>(.*?)</a>", re.I | re.S)
# Share buttons, translation and social media
IGNORED = re.compile(
    r"(^|\.)(twitter\.com|x\.com|facebook\.com|line\.me|instagram\.com|youtube\.com|tiktok\.com|"
    r"google\.[a-z.]+|translate\.goog|tsutaeru\.cloud|j-server\.com|hatena\.ne\.jp|adobe\.com)$"
)


def fetch(url: str) -> tuple[str, str]:
    """The final URL and the page text; empty when the page did not open."""
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            return r.geturl(), r.read(2_000_000).decode("utf-8", errors="replace")
    except Exception:
        return "", ""


def host(url: str) -> str:
    return urllib.parse.urlparse(url).hostname or ""


def anchors(base: str, page: str) -> list[tuple[str, str]]:
    links = [
        (urllib.parse.urljoin(base, html.unescape(href.strip())), re.sub(r"<[^>]+>|\s", "", text))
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


def row(site: dict, kind: str, url: str, title: str, via: str) -> dict:
    return {"lg_code": site["lg_code"], "name": site["name"], "kind": kind, "url": url, "title": title, "via": via}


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
    found = [u for u in sitemap(origin) if OPEN_DATA.search(u) or u.rsplit("/", 1)[-1] in moved]
    return sorted(found, key=len)[:3], "sitemap"


def sitemap(origin: str) -> list[str]:
    """The page URLs of /sitemap.xml, following a sitemap index one level."""
    _, text = fetch(origin + "/sitemap.xml")
    locs = re.findall(r"<loc>\s*([^<\s]+)", text)
    if "<sitemapindex" not in text:
        return locs
    return [u for child in locs[:30] for u in re.findall(r"<loc>\s*([^<\s]+)", fetch(child)[1])]


CATALOGS = ("ckan", "dataeye", "shirasagi", "arcgis")


def survey(site: dict, others: frozenset[str]) -> list[dict]:
    """The government's open data pages and the catalogs they are or link to.

    others: the top-page hosts of the other governments, whose pages are not followed
    (a prefecture's page links to each municipality's).
    """
    rows = []
    pages, via = [u for u in site["seeds"] if fetch(u)[1]], "list"
    rows += [row(site, "unreachable", u, "", via) for u in site["seeds"] if u not in pages]
    if not pages and site["url"]:
        pages, via = discover(site["url"], site["seeds"])
    for seed in dict.fromkeys(pages):
        final, page = fetch(seed)
        if not page:
            rows.append(row(site, "unreachable", seed, "", via))
            continue
        k, url = kind(final, page)
        if k in CATALOGS or not (government(host(final)) or host(final) == host(site["url"])):
            rows.append(row(site, k, url, title_of(page), via))
            continue
        rows.append(row(site, "site", seed, title_of(page), via))
        links = [u for u, t in anchors(final, page)
                 if host(u) != host(final) and host(u) not in others and OPEN_DATA.search(t + u)]
        for link in dict.fromkeys(links):
            final, page = fetch(link)
            if not page:
                continue
            k, url = kind(final, page)
            if k in CATALOGS or (
                (PORTAL.search(host(final)) or not government(host(final)))
                and OPEN_DATA.search(title_of(page) + final)
            ):
                rows.append(row(site, k, url, title_of(page), seed))
    return list({(r["kind"], r["url"]): r for r in rows}.values())


def main(listed: str, official: str) -> None:
    seeds: dict[str, list[str]] = {}
    for r in csv.DictReader(open(listed, encoding="utf-8-sig")):
        seeds[r["団体コード"]] = [r[k].strip() for k in ("サイトのURL1", "サイトのURL2", "サイトのURL3") if r.get(k, "").strip()]
    sites = [
        {**s, "seeds": seeds.get(s["lg_code"], [])}
        for s in csv.DictReader(open(official))
        if s["organization_type"] in TYPES
    ]
    tops = {s["lg_code"]: host(s["url"]) for s in sites if s["url"]}

    def one(site: dict) -> list[dict]:
        return survey(site, frozenset(h for c, h in tops.items() if c != site["lg_code"]))

    out = csv.DictWriter(sys.stdout, ["lg_code", "name", "kind", "url", "title", "via"])
    out.writeheader()
    with ThreadPoolExecutor(48) as pool:
        for i, rows in enumerate(pool.map(one, sites), 1):
            out.writerows(rows)
            sys.stdout.flush()
            if i % 100 == 0:
                print(f"{i}/{len(sites)}", file=sys.stderr)


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
