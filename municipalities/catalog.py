"""Find each item's file in the catalog a municipality publishes to.

Three kinds of catalog, told apart by the portal's URL:
- CKAN (BODIK and most catalogs): the organization is the CKAN organization's name
- dataeye (*.dataeye.jp and DATAEYE_HOSTS): the organization is the catalog's organization_id
- ArcGIS Hub (https://hub.arcgis.com, or one municipality's Hub site): the organization is the orgId
- SHIRASAGI (SHIRASAGI_HOSTS): the organization is the dataset's author (the municipality's name)
- HARP (https://www.harp.lg.jp/opendata, the Hokkaido portal): the organization is the municipality's name
- site (site+<URL>): the open data page on a municipality's own website, and the pages below it
Each gives packages with their files; choosing the package and the file is the same for all.
"""

import functools
import html
import json
import re
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Sequence
from dataclasses import dataclass, replace
from datetime import date, datetime, timezone
from http.client import IncompleteRead

from municipalities import observations, ownership, portal_license, site

USER_AGENT = "queria-build (+https://queria.io)"
ARCGIS = "https://hub.arcgis.com"
HARP = "https://www.harp.lg.jp/opendata"
# dataeye catalogs on their own domains
DATAEYE_HOSTS = {"opendata.pref.saitama.lg.jp", "opendata.pref.chiba.lg.jp", "shimane-opendata.jp", "www.okayama-opendata.jp"}
# SHIRASAGI (prefectures' shared catalogs)
SHIRASAGI_HOSTS = {
    "opendata.pref.shizuoka.jp",
    "opendata.pref.aomori.lg.jp",
    "opendata.pref.tokushima.lg.jp",
    "odp-pref-tottori.tori-info.co.jp",
    "opendata.pref.kagawa.lg.jp",
    "dos-green-ci-tea.com",
}
READABLE = ("CSV", "XLSX", "XLS", "GEOJSON")
# Formats that hold the item for people to read. Taken when the catalog has no readable file,
# so the status shows the item is published as a document. ZIP, JSON and the like are not among them:
# what they hold is not known without opening them. Nor is HTML: a catalog gives that format to
# links to a description page or a map viewer as well.
DOCUMENT = ("PDF", "DOCX", "DOC", "PNG", "JPG", "JPEG")


@dataclass(frozen=True)
class Source:
    package_title: str
    resource_name: str
    url: str
    format: str
    modified: str  # ISO date of the resource (or its package)
    page_url: str
    license: str
    license_origin: str = "configured"
    license_terms: tuple[str, ...] = ()


@dataclass(frozen=True)
class Resource:
    name: str
    url: str
    format: str
    modified: str
    license: str = ""
    license_terms: tuple[str, ...] = ()


@dataclass(frozen=True)
class Package:
    id: str
    title: str
    modified: str
    page_url: str
    license: str
    resources: list[Resource]
    # Who published it: the id find() filters by, and the name a municipality is matched by
    organization: str = ""
    organization_name: str = ""
    license_origin: str = "site"
    license_terms: tuple[str, ...] = ()


def _terms(record):
    # Preserve each field for the audit, including disagreements between title, ID and URL.
    nested = record.get("license")
    fields = [record.get(key) for key in ("license_id", "license_title", "license_name", "license", "license_url")]
    if isinstance(nested, dict):
        fields.extend(nested.get(key) for key in ("name", "title", "url", "id"))
    return tuple(dict.fromkeys(value.strip() for value in fields if isinstance(value, str) and value.strip()))


# Seconds after the previous request to a host
PAUSE = 2.0
_last: dict[str, float] = {}
# A 403 is an answer, so it is not asked again. A catalog may refuse a client that sent many requests
RETRY_WAITS = (30, 60, 120, 240)
# Hosts that did not answer through every retry. Their other files are tried once, without waiting
_silent_hosts: set[str] = set()


def _reached(req: urllib.request.Request) -> str:
    """The host the request ended at, after the redirects urllib followed."""
    return site.host(next(reversed(getattr(req, "redirect_dict", None) or {}), req.full_url))


def _fetch(url: str) -> bytes:
    host = site.host(url)
    if (rest := _last.get(host, -PAUSE) + PAUSE - time.monotonic()) > 0:
        time.sleep(rest)
    try:
        return _attempts(url)
    finally:
        _last[host] = time.monotonic()


def _attempts(url: str) -> bytes:
    for wait in RETRY_WAITS + (None,):
        # A new request each time: urllib counts the redirects on the request, and takes the fifth
        # try of a redirected URL for a redirect loop
        req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
        try:
            with site.open_url(req, timeout=60) as r:
                return r.read()
        except urllib.error.HTTPError as e:
            observations.request_failure(url, e)
            if wait is None or e.code not in (429, 500, 502, 503, 504):
                raise
            time.sleep(wait)
        except IncompleteRead as e:
            observations.request_failure(url, e)
            # Interrupted mid-response
            if wait is None:
                raise
            time.sleep(wait)
        except OSError as e:
            observations.request_failure(url, e)
            # Connection reset, timed out or closed without a response
            reached = _reached(req)
            if wait is None or reached in _silent_hosts:
                _silent_hosts.add(reached)
                raise
            time.sleep(wait)
    raise AssertionError("unreachable")


def _get(url: str) -> dict:
    return json.loads(_fetch(url))


SITE = "site+"


def kind(portal: str) -> str:
    if portal.startswith(SITE):
        return "site"
    host = urllib.parse.urlparse(portal).netloc
    if portal == HARP:
        return "harp"
    if host == "hub.arcgis.com" or host.endswith(".arcgis.com"):
        return "arcgis"
    if host in SHIRASAGI_HOSTS:
        return "shirasagi"
    return "dataeye" if host.endswith(".dataeye.jp") or host in DATAEYE_HOSTS else "ckan"


@functools.lru_cache(maxsize=1 << 18)
def normalize(text: str) -> str:
    return unicodedata.normalize("NFKC", text or "")


# CKAN


@functools.cache
def _ckan(portal: str, organization: str) -> tuple[Package, ...]:
    """Every package of the organizations (separated by "|"), or of the whole catalog without one. Listed once, and the
    items are matched to the list: a search for each item's words would send dozens of requests."""
    names = " OR ".join(f'"{name}"' for name in organization.split("|"))
    rows: list[dict] = []
    while True:
        # Some catalogs refuse a q they did not expect (409), so none is sent
        q = urllib.parse.urlencode({
            **({"fq": f"organization:({names})"} if organization else {}),
            "sort": "metadata_modified desc, name asc", "rows": 1000, "start": len(rows),
        })
        result = _get(f"{portal}/api/3/action/package_search?{q}")["result"]
        rows += result["results"]
        if not result["results"] or len(rows) >= result["count"]:
            return tuple(ckan_packages(portal, rows))


def refuses(portal: str, error: Exception) -> bool:
    """Whether a file was refused (403) because its catalog now refuses this client altogether."""
    if getattr(error, "code", None) != 403 or site.host(portal) != site.host(getattr(error, "url", "") or ""):
        return False
    try:
        _fetch(f"{portal}/api/3/action/package_search?rows=0" if kind(portal) == "ckan" else portal.removeprefix(SITE))
    except urllib.error.HTTPError as answer:
        return answer.code == 403
    except OSError:
        pass
    return False


def _extension(name: str) -> str:
    """The format a file's name says, for a catalog that leaves the format empty."""
    m = ANY_FILE.search(name)
    return m[1] if m else ""


def ckan_packages(portal: str, rows: list[dict]) -> list[Package]:
    return [
        Package(
            id=p["id"],
            title=p["title"],
            modified=p["metadata_modified"][:10],
            page_url=f"{portal}/dataset/{p['name']}",
            license=p.get("license_id") or "",
            license_origin="catalog",
            license_terms=_terms(p),
            resources=[
                Resource(
                    name=r.get("name") or "",
                    license_terms=_terms(r),
                    url=r.get("url") or "",
                    format=(r.get("format") or _extension(r.get("name") or r.get("url") or "")).upper(),
                    modified=(r.get("last_modified") or r.get("created") or p["metadata_modified"])[:10],
                )
                for r in p["resources"]
            ],
            organization=(p.get("organization") or {}).get("name") or "",
            organization_name=(p.get("organization") or {}).get("title") or "",
        )
        for p in rows
    ]


# dataeye: HTML pages, no API


def _text(fragment: str) -> str:
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", fragment))).strip()


def _japanese_date(text: str) -> str:
    m = re.search(r"(?<!\d)(\d{4})(?:年|-|/)(\d{1,2})(?:月|-|/)(\d{1,2})(?!\d)", text)
    if not m:
        return ""
    try:
        return date(int(m[1]), int(m[2]), int(m[3])).isoformat()
    except ValueError:
        return ""


def dataeye_dataset(portal: str, dataset_id: str) -> Package:
    page = _fetch(f"{portal}/datasets/{dataset_id}").decode("utf-8", errors="replace")
    title = _text(re.search(r"<title>(.*?)\|", page, re.S)[1])
    org = re.search(r'datasets\?organization_id=(\d+)">([^<]*)<', page)
    dates = [re.search(rf"{label}</t[dh]>\s*<td>([^<]*)", page) for label in ("最終更新日", "リリース日", "公開日")]
    parsed_dates = (_japanese_date(match[1]) for match in dates if match)
    modified = next(filter(None, parsed_dates), "")
    resources = [
        Resource(name=_text(name), url=f"{portal}/resource_download/{rid}", format=fmt.upper(), modified=modified)
        for rid, name, fmt in re.findall(
            r'resources/(\d+)" class="is-resource">.*?<dt>(.*?)</dt>.*?u-bgc-[a-z0-9]+">([^<]+)<', page, re.S
        )
    ]
    return Package(
        dataset_id, title, modified, f"{portal}/datasets/{dataset_id}", "", resources,
        organization=org[1] if org else "", organization_name=_text(org[2]) if org else "",
    )


def dataeye_search(portal: str, keyword: str, organization: str = "") -> list[tuple[str, str]]:
    """(dataset id, title) of every dataset the keyword finds, page by page."""
    out: list[tuple[str, str]] = []
    for page in range(1, 100):
        q = urllib.parse.urlencode(
            {"keyword": keyword, "page": page, **({"organization_id": organization} if organization else {})}
        )
        text = _fetch(f"{portal}/datasets?{q}").decode("utf-8", errors="replace")
        found = re.findall(r'datasets/(\d+)">\s*<dl class="p-dataset-item">\s*<dt>(.*?)</dt>', text, re.S)
        if not found:
            return out
        out += [(i, _text(t)) for i, t in found]
    return out


def _dataeye(portal: str, organization: str, keyword: str, item: dict) -> list[Package]:
    # Read the page only of the datasets whose title is a candidate
    return [
        dataeye_dataset(portal, i)
        for i, title in dataeye_search(portal, keyword, organization)
        if _matches(item, title)
    ]


# SHIRASAGI: a CKAN-like API without organizations; the author names the municipality


def shirasagi_search(portal: str, keyword: str) -> list[dict]:
    out: list[dict] = []
    while True:
        q = urllib.parse.urlencode({"q": keyword, "rows": 50, "start": len(out)})
        result = _get(f"{portal}/api/package_search?{q}")["result"]
        out += result["results"]
        if not result["results"] or len(out) >= result["count"]:
            return out


def _shirasagi(portal: str, organization: str, keyword: str, publisher_id: str = "") -> list[Package]:
    return shirasagi_packages([
        p for p in shirasagi_search(portal, keyword)
        if (
            str((p.get("user") or {}).get("id") or "") == publisher_id if publisher_id
            else not organization or p.get("author") == organization
        )
    ])


def _shirasagi_terms(record):
    # Older APIs use a Japanese label with a parenthesized CC abbreviation.
    return tuple(term if term.startswith(("https://", "http://")) else portal_license.label(term) or term
                 for term in _terms(record))


def shirasagi_packages(rows) -> list[Package]:
    return [
        Package(
            id=str(p["id"]),
            title=p["name"],
            modified=(p.get("updated") or "")[:10],
            page_url=p["url"],
            license="",
            license_origin="catalog",
            license_terms=_shirasagi_terms(p),
            resources=[
                Resource(
                    name=r.get("name") or "",
                    license_terms=_shirasagi_terms(r),
                    url=r.get("url") or r.get("download_url"),
                    format=(r.get("format") or "").upper(),
                    modified=(r.get("updated") or "")[:10],
                    license=(r["license"].get("name") or "") if isinstance(r.get("license"), dict) else "",
                )
                for r in p.get("resources") or []
                if r.get("url") or r.get("download_url")
            ],
            organization=p.get("author") or "",
            organization_name=p.get("author") or "",
        )
        for p in rows
    ]


# ArcGIS Online: items of the organization, found through the Hub search


def arcgis_search(portal: str, keyword: str, organization: str = "") -> list[dict]:
    """Items of the whole Hub (hub.arcgis.com, by orgid) or of one Hub site (its own domain)."""
    out: list[dict] = []
    while True:
        q = urllib.parse.urlencode(
            {**({"q": keyword} if keyword else {}), "limit": 100, "startindex": len(out) + 1,
             **({"orgid": organization} if organization else {})}
        )
        d = _get(f"{portal.rstrip('/')}/api/search/v1/collections/dataset/items?{q}")
        out += [f["properties"] for f in d["features"]]
        if not d["features"] or len(out) >= d.get("numberMatched", 0):
            return out


def _arcgis_date(ms: int | None) -> str:
    return datetime.fromtimestamp(ms / 1000, timezone.utc).date().isoformat() if ms else ""


def _arcgis_resource(p: dict) -> Resource | None:
    modified = _arcgis_date(p.get("modified"))
    if p["type"] == "CSV":
        url = f"https://www.arcgis.com/sharing/rest/content/items/{p['id']}/data"
        return Resource(p.get("name") or p["title"], url, "CSV", modified)
    if p["type"] == "Feature Service" and p.get("url"):
        # read.download asks the service for its first layer's features as GeoJSON
        return Resource(p["title"], p["url"], "GEOJSON", modified)
    return None


def _arcgis_terms(record):
    # licenseInfo can be HTML. Only retain the normalized license from this field.
    extra = tuple(t for k in ("licenseInfo", "licenseUrl") if (t := portal_license.arcgis_label(record.get(k))))
    return _terms(record) + extra


def _arcgis(portal: str, organization: str, keyword: str) -> list[Package]:
    return [
        Package(
            id=p["id"],
            title=p["title"],
            modified=_arcgis_date(p.get("modified")),
            page_url=f"https://www.arcgis.com/home/item.html?id={p['id']}",
            license=p.get("license") or "",
            license_origin="catalog",
            license_terms=_arcgis_terms(p),
            resources=[r] if (r := _arcgis_resource(p)) else [],
            organization=p.get("orgId") or "",
            organization_name=p.get("source") or "",
        )
        for p in arcgis_search(portal, keyword, organization)
    ]


# A municipality's own website: the open data page (portal is "site+<its URL>"),
# the files it links to, and the files on the pages it links to under the same path


FILE = re.compile(r"\.(csv|xlsx|xls)(\?.*)?$", re.I)


def _page(url: str) -> tuple[str, list[tuple[str, str]]]:
    page = _cached_page(url)[:2]
    if page == ("", []):
        observations.page_unavailable()
    return page


@functools.lru_cache(maxsize=96)
def harp_html(url):
    return site.get(url, html_only=True, same_origin=True)


@functools.cache
def _cached_page(url: str) -> tuple[str, list[tuple[str, str]], dict[str, str], list[tuple[str, str]]]:
    """The page's title and its links, each with the text of the row, item or paragraph around it
    (a table often names the data in one cell and links it from another), the labels of its files,
    and the links again, each with its own text."""
    # Read once per build (cached), following robots.txt and the wait between requests to the
    # website; a cached page spends no wait
    harp = portal_license.harp_source(url)
    end, page = harp_html(url) if harp else site.get(url)
    if not page or (harp and not portal_license.harp_page(end)):
        return "", [], {}, []
    if harp:
        url = end  # A resource's source-url can redirect to the original dataset.
    labels = portal_license.icon_labels(url, page) if harp else {}
    title = re.search(r"<title[^>]*>(.*?)</title>", page, re.I | re.S)
    links = [
        (urllib.parse.urljoin(url, html.unescape(h.strip())).split("#")[0], _text(block), _text(text))
        for block in re.split(r"(?=<(?:tr|li|p|dt|h[1-6])[\s>])", page, flags=re.I)
        for h, text in site.ANCHOR.findall(block)
    ]
    links = [link for link in links if link[0].startswith("http")]
    return (_text(title[1]) if title else "", [(u, around) for u, around, _ in links], labels,
            [(u, own) for u, _, own in links])


def _anchors(url: str) -> list[tuple[str, str]]:
    """The page's links, each with its own text only."""
    return _cached_page(url)[3]


def harp_metadata(url: str) -> tuple[str, dict[str, str]]:
    """Publisher and file labels from the same Hokkaido page as the download links."""
    if not portal_license.harp_source(url):
        return "", {}
    title, _, labels, _ = _cached_page(url)
    return portal_license.harp_publisher(title), labels


@functools.lru_cache(maxsize=1 << 19)
def _file_stem(url: str) -> str:
    path = urllib.parse.unquote(urllib.parse.urlsplit(url).path)
    return path.rsplit("/", 1)[-1].rsplit(".", 1)[0].lower()


def owned_by(lg_code: str, packages: list[Package], *, verify_rows: bool = False) -> list[Package]:
    """Filter each resource before choosing the best version, even on shared portals."""
    kept = []
    for package in packages:
        if not (ownership.matches_label(lg_code, package.organization_name)
                and ownership.matches_label(lg_code, package.title)
                and ownership.matches_file(lg_code, package.page_url)):
            continue
        resources = [
            r for r in package.resources
            if ownership.matches_label(lg_code, r.name) and (
                (ownership.matches_file(lg_code, r.url) and ownership.matches_file(lg_code, r.name))
                or (verify_rows and r.format in READABLE and not ownership.names_neighbour(lg_code, r.url)
                    and not ownership.names_neighbour(lg_code, r.name))
            )
        ]
        if resources:
            kept.append(replace(package, resources=resources))
    return kept


LIST_SLUG = "open_data_list"


def _site(portal: str, keyword: str, slug: str = "") -> list[Package]:
    """The files named by the keyword on the open data page, on the pages it links to under
    its own path, and on the pages those link to by the keyword."""
    top = portal.removeprefix(SITE)
    word = normalize(keyword)
    host = urllib.parse.urlparse(top).netloc
    base = top.rsplit("/", 1)[0] + "/"

    def follow(links: list[tuple[str, str]], also) -> list[str]:
        return list(dict.fromkeys(
            u for u, t in links
            if urllib.parse.urlparse(u).netloc == host and not FILE.search(u) and (word in normalize(t) or also(u))
        ))[:50]

    title, links = _page(top)
    first = [(top, title, links)] + [(u, *_page(u)) for u in follow(links, lambda u: u.startswith(base))]
    second = [(u, *_page(u)) for _, _, page_links in first for u in follow(page_links, lambda u: False)]

    def package(page, page_title, url, text):
        # Shared regional search results also link to neighbouring towns.
        publisher = token = ""
        if portal_license.harp_source(page):
            publisher, labels = harp_metadata(page)
            if publisher == "北海道":  # Region-wide files are checked at row level.
                publisher = ""
            token = labels.get(portal_license.resource_key(url), "")
        modified = _japanese_date(text)
        resource = Resource(text[:80] or url.rsplit("/", 1)[-1], url, FILE.search(url)[1].upper(), modified,
                            license_terms=(token,) if token else ())
        return Package(id=url, title=f"{page_title} {text}", modified=modified, page_url=page, license="",
                       resources=[resource], organization_name=publisher, license_origin="catalog" if token else "site")

    return list({
        url: package(page, page_title, url, text)
        for page, page_title, page_links in first + second
        for url, text in page_links
        if FILE.search(url) and (
            word in normalize(f"{page_title} {text}") or (slug and _file_stem(url).endswith(f"_{slug}"))
        ) and (
            # The list of the open data stands beside the names of all the others
            slug == LIST_SLUG or f"_{LIST_SLUG}" not in _file_stem(url)
        )
    }.values())


# HARP: SHIRASAGI's API, read with one search for the municipality's name. robots.txt asks for a
# minute between requests, so the pages of the datasets are not read


@functools.cache
def _harp(municipality: str) -> tuple[Package, ...]:
    """The datasets of the municipality, and those of the prefecture that name it (the shelters of a
    region). The publisher of the prefecture's is left empty: whose the rows are is checked in the file."""
    q = urllib.parse.urlencode({"q": municipality, "rows": 500})
    result = _get(f"{HARP}/api/package_search?{q}")["result"]
    if result["count"] > len(result["results"]):
        raise ValueError(f"{municipality}: more datasets than one request returns")
    found = []
    for row in result["results"]:
        publishers = {part for group in row.get("groups") or [] for part in group["name"].split("/")[1:]}
        if municipality not in publishers and "北海道" not in publishers:
            continue
        # The address on the portal, not that of the copy (/fs/...), which changes with each upload
        files = [r | {"url": r.get("download_url")} for r in row.get("resources") or []]
        [package] = shirasagi_packages([row | {"resources": files}])
        found.append(replace(package, organization="",
                             organization_name=municipality if municipality in publishers else ""))
    return tuple(found)


def _harp_files(municipality: str, keyword: str, slug: str) -> list[Package]:
    """Each file the keyword or the standard file name names, as a package of its own."""
    return [
        replace(p, id=r.url, title=f"{p.title} {r.name}", modified=r.modified, resources=[r])
        for p in _harp(municipality)
        # Of files updated on one day the first is chosen, so the formats go in the order of _resource
        for r in sorted(p.resources, key=lambda r: READABLE.index(r.format) if r.format in READABLE else len(READABLE))
        if FILE.search(r.url) and (
            normalize(keyword) in normalize(f"{p.title} {r.name}") or (slug and _file_stem(r.url).endswith(f"_{slug}")))
    ]


# Every dataset a municipality lists, whatever it is about


# Any file a person can download, PDF included: a website's open data page has no list of datasets
ANY_FILE = re.compile(r"\.(csv|xlsx|xls|pdf|docx|doc|zip|json|geojson|xml|txt|kml|shp)(\?.*)?$", re.I)
# On a website, XML, JSON and TXT are the feeds and settings of the page itself (RSS, sitemap, robots.txt)
FEED = {"xml", "json", "txt"}
OPEN_DATA = re.compile(r"オープンデータ|open[-_ ]?data", re.I)
# The conditions of use of the data, which are not data
TERMS = re.compile(r"利用規約|利用ルール")
INDEX = re.compile(r"/(?:index\.\w+)?$", re.I)


def dataeye_list(portal: str, organization: str) -> list[Package]:
    """The datasets of the organization in a DataEye catalog, as its list pages show them."""
    out: list[Package] = []
    for page in range(1, 500):
        q = urllib.parse.urlencode({"page": page, **({"organization_id": organization} if organization else {})})
        text = _fetch(f"{portal}/datasets?{q}").decode("utf-8", errors="replace")
        found = re.findall(
            r'datasets/(\d+)">\s*<dl class="p-dataset-item">\s*<dt>(.*?)</dt>(.*?)</dl>', text, re.S)
        if not found:
            return out
        out += [
            Package(i, _text(t), "", f"{portal}/datasets/{i}", "",
                    [Resource("", "", fmt.upper(), "") for fmt in re.findall(r'p-label[^"]*">([^<]+)<', rest)])
            for i, t, rest in found
        ]
    return out


@functools.cache
def _shirasagi_all(portal: str) -> tuple[dict, ...]:
    # One SHIRASAGI catalog holds many municipalities: read it once and keep each one's datasets
    # "." is in the names of the files; an empty search finds only the datasets with a colon in their text
    return tuple(shirasagi_search(portal, "."))


def _files(links: list[tuple[str, str]]) -> dict[str, str]:
    """The data files among the links of a website's page, with the text around each."""
    return {
        u: t for u, t in links
        if (m := ANY_FILE.search(u)) and m[1].lower() not in FEED and not TERMS.search(normalize(t))
    }


def _menu(url: str) -> set[str]:
    """The links of the pages above a page: its website's top page and the folders it is in. What a
    page shares with them is the website's menu, not what the page is about."""
    parts = urllib.parse.urlsplit(url)
    folders = parts.path.split("/")[:-1]
    above = [f"{parts.scheme}://{parts.netloc}{'/'.join(folders[:n])}/" for n in range(1, len(folders) + 1)]
    return {link for page in above if page != INDEX.sub("/", url) for link, _ in _anchors(page)}


def _site_all(portal: str) -> list[Package]:
    """The open data pages of a municipality's website. Each file on the open data page itself is one
    dataset. So is each of these pages with files:
    - one named open data, or in the open data page's own folder (/opendata/), and those below it
    - one with a CSV or Excel file that the open data page links to outside the website's menu
    Pages of one address and title that differ in the query (a list sorted in several ways) are one."""
    top = portal.removeprefix(SITE)
    host = urllib.parse.urlparse(top).netloc
    # The website's top page is an index too, but not a folder of open data
    folder = INDEX.sub("/", top) if INDEX.search(top) and urllib.parse.urlparse(INDEX.sub("", top)).path else ""

    def linked(page: str) -> dict[str, str]:
        return {u: t for u, t in _anchors(page)
                if urllib.parse.urlparse(u).netloc == host and u != top and not ANY_FILE.search(u)}

    def named(links: dict[str, str]) -> list[str]:
        return [u for u, t in links.items()
                if (folder and u.startswith(folder)) or OPEN_DATA.search(normalize(t) + u)]

    _, links = _page(top)
    if not links:
        # site.get answers nothing on a refusal or an error: not read, rather than no datasets
        raise OSError(f"{top}: the open data page could not be read")
    first = named(linked(top))[:100]
    second = list(dict.fromkeys(u for page in first for u in named(linked(page)) if u not in first))[:200]
    about = [u for u in linked(top) if u not in {*_menu(top), *first, *second}][:100]
    found = {u: _files(_page(u)[1]) for u in [*first, *second, *about]}

    def package(page: str, title: str, files: dict[str, str], modified: str = "") -> Package:
        return Package(id=next(iter(files)) if page == top else page, title=title, modified=modified, page_url=page, license="",
                       resources=[Resource(t[:200], f, ANY_FILE.search(f)[1].upper(), "") for f, t in files.items()])

    merged: dict[tuple[str, str], tuple[str, dict[str, str]]] = {}
    for u, files in found.items():
        if files and (u not in about or any(FILE.search(f) for f in files)):
            merged.setdefault((u.split("?")[0], _page(u)[0]), (u, {}))[1].update(files)
    return [
        package(top, t[:200] or u.rsplit("/", 1)[-1], {u: t}, _japanese_date(t)) for u, t in _files(links).items()
    ] + [package(u, title, files) for (_, title), (u, files) in merged.items()]


def listing(portal: str, organization: str) -> list[Package]:
    """Every dataset the municipality lists in its catalog (organizations separated by "|"),
    or every file on its open data page when the catalog is its website."""
    source_kind = kind(portal)
    if source_kind == "site":
        return _site_all(portal)
    orgs = organization.split("|") if organization else [""]
    if source_kind == "shirasagi":
        rows = [p for p in _shirasagi_all(portal) if not organization or p.get("author") in orgs]
        return shirasagi_packages(rows)
    found = {}
    for org in orgs:
        packages = {
            "ckan": lambda: _ckan(portal, org),
            "dataeye": lambda: dataeye_list(portal, org),
            "arcgis": lambda: _arcgis(portal, org, ""),
            "harp": lambda: [p for p in _harp(org) if p.organization_name],
        }[source_kind]()
        found.update((p.id, p) for p in packages)
    return list(found.values())


# Choosing the package and the file


def _matches(item: dict, title: str) -> bool:
    title = normalize(title)
    return any(normalize(k) in title for k in item["keywords"]) and not any(
        normalize(e) in title for e in item["excludes"]
    )


def _preference(item: dict, package: Package) -> int:
    prefer = item.get("prefer", [])
    return next((i for i, p in enumerate(prefer) if p in normalize(package.title)), len(prefer))


def _resource(package: Package, formats: tuple[str, ...] = READABLE, partial: Sequence[str] = ()) -> Resource | None:
    readable = [r for r in package.resources if r.format in formats]
    if not readable:
        return None
    # The newest file of the package; on the same day, in the order of formats
    first = sorted(readable, key=lambda r: formats.index(r.format))
    newest = sorted(first, key=lambda r: r.modified, reverse=True)
    # A file of the whole list before a file of a part of it (item's partial), however new the part is
    return min(newest, key=lambda r: any(word in r.name for word in partial))


def _slug(item: dict) -> str:
    """The name the standard datasets give the file of the item: <code>_<slug>.csv"""
    return item.get("slug", item["id"]) if "ods_no" in item else ""


def _named(item: dict, package: Package) -> Package | None:
    """The package with only the files named as the item's, or None."""
    slug = _slug(item)

    def named(r: Resource) -> bool:
        return bool(slug) and _file_stem(r.url).endswith(f"_{slug}")

    resources = [r for r in package.resources if named(r)]
    excluded = any(normalize(e) in normalize(package.title) for e in item["excludes"])
    return replace(package, resources=resources) if resources and not excluded else None


def packages(portal: str, organization: str, item: dict) -> list[Package]:
    source_kind = kind(portal)
    slug = _slug(item)
    by_kind = {
        # Among packages of the same day, the one whose title says little else than the word comes first
        "ckan": lambda k: sorted((p for p in _ckan(portal, organization) if normalize(k) in normalize(p.title)),
                                 key=lambda p: len(p.title)),
        "dataeye": lambda k: _dataeye(portal, organization, k, item),
        "arcgis": lambda k: _arcgis(portal, organization, k),
        "shirasagi": lambda k: _shirasagi(portal, organization, k, item.get("shirasagi_publisher_id", "")),
        "site": lambda k: _site(portal, k, slug),
        "harp": lambda k: _harp_files(organization, k, slug),
    }[source_kind]
    titled = {
        p.id: p for k in item["keywords"] for p in by_kind(k)
        if _matches(item, p.title) or (source_kind in ("site", "harp") and _named(item, p))
    }
    # A file named as the standard datasets name it, whatever the title of its package
    found = [_named(item, p) for p in (
        _ckan(portal, organization) if slug and source_kind == "ckan" else []
    )]
    named = {p.id: p for p in found if p and p.id not in titled}
    return list((titled | named).values())


def find(portal: str, organization: str, item: dict) -> Source | None:
    return choose(item, packages(portal, organization, item))


def choose(item: dict, candidates: list[Package]) -> Source | None:
    """The file of the item among one municipality's packages."""
    # Finer areas first (item's prefer), then the newest
    newest = sorted(candidates, key=lambda p: p.modified, reverse=True)
    formats = tuple(item.get("formats", READABLE))
    # An item that names its formats also takes a file in any other format (a PDF), to judge it.
    # Other items take a document when there is no readable file.
    anyway = tuple(sorted({r.format for p in candidates for r in p.resources} - set(formats)))
    passes = (formats, anyway) if "formats" in item else (formats, DOCUMENT)
    for package, wanted in ((p, w) for w in passes for p in sorted(newest, key=lambda p: _preference(item, p))):
        resource = _resource(package, wanted, item.get("partial", ()))
        if resource:
            terms = resource.license_terms + package.license_terms
            # Keep the existing parcel admission check independent of audit metadata.
            license_id = package.license if item.get("kind") == "parcel_map" else next(iter(terms), package.license)
            return Source(
                package_title=package.title,
                resource_name=resource.name,
                url=resource.url,
                format=resource.format,
                modified=resource.modified or package.modified,
                page_url=package.page_url,
                license=license_id,
                license_origin=package.license_origin,
                license_terms=terms,
            )
    return None
