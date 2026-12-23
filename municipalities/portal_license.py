"""Read license fields only from metadata belonging to the selected file."""
import json
import re
import unicodedata
from html.parser import HTMLParser
from urllib.parse import quote, urljoin, urlsplit

from municipalities import license_observation


def label(text: str) -> str:
    """A portal may show the Japanese name and its abbreviation together."""
    if not isinstance(text, str):
        return ""
    text = unicodedata.normalize("NFKC", text).strip()
    if text == "CC BY 2.1 JP(クリエイティブ・コモンズアトリビューション2.1)":
        return "CC-BY-2.1-JP"
    if text in ("いかなる権利も保有しない(CC 0)", "CC0(クリエイティブ・コモンズ)"):
        return "CC0-1.0"
    # SHIRASAGI's icon alt text and DataEye's bilingual table cells.
    pair = re.fullmatch(r"([^()]+)\(([^()]+)\)", text)
    if pair:
        left, right = pair.groups()
        if left.startswith("表示"):
            left = "CC " + left
        token = license_observation.normalize(left)
        other = license_observation.normalize(right)
        if token != "other" and other != "other":
            return token if token == other else ""
    token = license_observation.normalize(text)
    return token if token != "other" else ""


def resource_key(url):
    # Normalize Unicode paths without interpreting an encoded '/' as a separator.
    return quote(url, safe=":/%?&=+@!$'()*,;-._~")


class _Icons(HTMLParser):
    """In SHIRASAGI each file has its own icon and download controls."""

    def __init__(self, page):
        super().__init__()
        self.page = page
        self.depth = 0
        self.matched = {}

    def handle_starttag(self, tag, attrs):
        fields = dict(attrs)
        classes = (fields.get("class") or "").split()
        if tag == "div":
            if self.depth:
                self.depth += 1
            elif "icons" in classes:
                self.depth = 1
                self.licenses = []
                self.downloads = []
                self.in_license = False
        if not self.depth:
            return
        if tag == "span" and "license" in classes:
            self.in_license = True
        if self.in_license and tag == "img":
            self.licenses.append(label(fields.get("alt")))
        if tag == "a" and "download" in classes:
            self.downloads.append({
                resource_key(urljoin(self.page, fields[k])) for k in ("href", "data-url") if fields.get(k)
            })

    def handle_endtag(self, tag):
        if self.depth and tag == "span":
            self.in_license = False
        if self.depth and tag == "div":
            self.depth -= 1
            if not self.depth:
                token = self.licenses[0] if len(self.licenses) == len(self.downloads) == 1 else ""
                for urls in self.downloads:
                    for url in urls:
                        self.matched.setdefault(url, []).append(token)


def icon_labels(page_url, html):
    """Index a page once, retaining disagreements even across different icon blocks."""
    icons = _Icons(page_url)
    try:
        icons.feed(html)
        origin = urlsplit(page_url).netloc
        return {url: _one(values) for url, values in icons.matched.items()
                if urlsplit(url).netloc == origin and urlsplit(url).scheme == "https"}
    except (ValueError, AssertionError):
        return {}


def harp_page(url):
    return bool(re.fullmatch(r"https://www\.harp\.lg\.jp/opendata/dataset/[0-9]+\.html", url))


def harp_source(url):
    return harp_page(url) or bool(re.fullmatch(
        r"https://www\.harp\.lg\.jp/opendata/dataset/[0-9]+/resource/[0-9]+/source-url", url
    ))


def harp_publisher(title):
    match = re.search(r"【([^】]+)】\s*-\s*北海道オープンデータポータルサイト", title)
    if not match:
        match = re.match(r"^【([^】]+)】", title)
    if not match:
        match = re.match(r"^([^ ]+?[市町村])オープンデータ", title)
    return match[1] if match else ""


class _Fields(HTMLParser):
    """Keep table cells separate. The footer and description are not license fields."""

    def __init__(self):
        super().__init__()
        self.cell = None
        self.cells = []
        self.licenses = []
        self.links = []
        self.text = []

    def handle_starttag(self, tag, attrs):
        if tag == "tr":
            self.cells = []
        elif tag in ("td", "th"):
            self.cell = []
        elif tag == "a":
            self.links.append(dict(attrs).get("href") or "")

    def handle_data(self, text):
        if self.cell is not None:
            self.cell.append(text)
        self.text.append(text)

    def handle_endtag(self, tag):
        if tag in ("td", "th") and self.cell is not None:
            self.cells.append("".join(self.cell).strip())
            self.cell = None
        elif tag == "tr" and len(self.cells) == 2 and self.cells[0] == "ライセンス":
            self.licenses.append(label(self.cells[1]))


def _one(values):
    return values[0] if values and len(set(values)) == 1 else ""


def arcgis_label(info):
    """ArcGIS licenseInfo can contain a formatted link. Do not search arbitrary prose."""
    if not isinstance(info, str) or not info.strip():
        return ""
    parser = _Fields()
    parser.feed(info)
    content = "".join(parser.text).strip()
    return _one([label(v) for v in [content, *parser.links] if v])


def _arcgis(page_url, payload, file_url):
    item = re.fullmatch(r"https://www\.arcgis\.com/(?:home/item\.html\?id=([a-f0-9]{32})|"
                        r"sharing/rest/content/items/([a-f0-9]{32})\?f=json)", page_url)
    if not item:
        return ""
    record = json.loads(payload)
    if not isinstance(record, dict) or record.get("id") != (item[1] or item[2]):
        return ""
    if record.get("type") == "CSV":
        expected = f"https://www.arcgis.com/sharing/rest/content/items/{record['id']}/data"
    elif record.get("type") == "Feature Service":
        expected = record.get("url")
    else:
        return ""
    if not isinstance(expected, str) or resource_key(expected) != resource_key(file_url):
        return ""
    return _one([arcgis_label(record[k]) for k in ("license", "licenseInfo", "licenseUrl") if record.get(k)])


def detect(page_url: str, html: str, file_url: str) -> str:
    """Return an unambiguous label from the selected resource page, or nothing."""
    from municipalities import catalog

    if not page_url or not html or not file_url:
        return ""
    try:
        kind = catalog.kind(page_url)
        if kind == "arcgis":
            return _arcgis(page_url, html, file_url)
        page, file = urlsplit(page_url), urlsplit(file_url)
        if page.scheme != "https" or file.scheme != page.scheme or file.netloc != page.netloc:
            return ""
        if ((kind == "shirasagi" and re.fullmatch(r"/dataset/[A-Za-z0-9_-]+\.html", page.path))
                or (page.hostname == "www.harp.lg.jp" and re.fullmatch(r"/opendata/dataset/[0-9]+\.html", page.path))):
            return icon_labels(page_url, html).get(resource_key(file_url), "")
        if kind == "dataeye" and (match := re.fullmatch(r"/resources/([0-9]+)", page.path)):
            if file.path != "/resource_download/" + match[1] or file.query or page.query:
                return ""
            fields = _Fields()
            fields.feed(html)
            # Older sites use resource_link for an offsite distribution of the same ID.
            links = [urlsplit(urljoin(page_url, link)) for link in fields.links]
            # Okayama's shared portal uses a DataEye subdomain for each city.
            if not any(link.scheme == "https" and link.path in (f"/resource_link/{match[1]}", file.path)
                       and (link.netloc == page.netloc or (page.netloc == "www.okayama-opendata.jp"
                            and re.fullmatch(r"[a-z0-9-]+\.dataeye\.jp", link.netloc))) for link in links):
                return ""
            return _one(fields.licenses)
    except (ValueError, AssertionError):
        # Malformed markup or URLs should not interrupt the original data download.
        return ""
    return ""
