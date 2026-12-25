"""Reading governments' websites politely, shared by the catalog search and the notices crawl.

Every request to a host follows its robots.txt (read with our own User-Agent) and waits
WAIT seconds after the previous request to that host. Hosts are read in parallel, one
request at a time each. The wait is spent only on the network: callers cache what they reuse.
"""

import codecs
import hashlib
import html
import re
import socket
import ssl
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import urllib.robotparser
from collections.abc import Callable
from functools import cache
from pathlib import Path

import certifi

from municipalities import observations

USER_AGENT = "queria-build (+https://queria.io)"
WAIT = 2.0
# A page answered with 408 is asked again this many times, WAIT seconds apart
TIMEOUT_RETRIES = 2
# A link with a fragment counts; a link to a fragment of the same page does not
ANCHOR = re.compile(r"<a\s[^>]*href=[\"']([^\"'#][^\"']*)[\"'][^>]*>(.*?)</a>", re.I | re.S)


def host(url: str) -> str:
    return urllib.parse.urlparse(url).hostname or ""


def origin(url: str) -> str:
    p = urllib.parse.urlparse(url)
    return f"{p.scheme}://{p.netloc}"


class _Host:
    """A host's robots.txt and the time of its last request. robots.txt is read on the first
    request, under the host's own lock, so a slow host does not hold up the others."""

    def __init__(self, origin: str):
        self.origin = origin
        self.lock = threading.Lock()
        self.last = 0.0
        self.robots: urllib.robotparser.RobotFileParser | None = None

    def allows(self, url: str) -> bool:
        """Call with self.lock held."""
        if self.robots is None:
            self.robots = _robots(self.origin)
            self.last = time.monotonic()
        return self.robots.can_fetch(USER_AGENT, url)


@cache
def _public_ca_context() -> ssl.SSLContext:
    return ssl.create_default_context(cafile=certifi.where())


@cache
def _yamaguchi_ca_context() -> ssl.SSLContext:
    context = ssl.create_default_context(cafile=certifi.where())
    context.set_ciphers("DEFAULT:AES256-SHA256")
    return context


class _SameOriginRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if origin(req.full_url) != origin(newurl):
            raise urllib.error.HTTPError(req.full_url, code, "Redirect outside the source origin", headers, fp)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def open_url(request: urllib.request.Request, *, timeout: int, same_origin: bool = False):
    yamaguchi = host(request.full_url) == "yamaguchi-opendata.jp"

    def fetch(context=None):
        if same_origin or yamaguchi:
            opener = urllib.request.build_opener(_SameOriginRedirect(), urllib.request.HTTPSHandler(context=context))
            return opener.open(request, timeout=timeout)
        if context is None:
            return urllib.request.urlopen(request, timeout=timeout)
        return urllib.request.urlopen(request, timeout=timeout, context=context)

    if yamaguchi:
        # The catalog negotiates this TLS 1.2 cipher with clients that offer it.
        return fetch(_yamaguchi_ca_context())
    try:
        return fetch()
    except urllib.error.URLError as error:
        if not isinstance(error.reason, ssl.SSLCertVerificationError):
            raise
    return fetch(_public_ca_context())


def _robots(origin: str) -> urllib.robotparser.RobotFileParser:
    robots = urllib.robotparser.RobotFileParser()
    # RobotFileParser.read() asks with urllib's default User-Agent, which some sites refuse
    # with 403; read() takes that as "disallow everything"
    req = urllib.request.Request(origin + "/robots.txt", headers={"User-Agent": USER_AGENT})
    try:
        with open_url(req, timeout=20) as r:
            robots.parse(r.read(500_000).decode("utf-8", errors="replace").splitlines())
    except urllib.error.HTTPError as e:
        robots.disallow_all = e.code in (401, 403)
        robots.allow_all = not robots.disallow_all
    except Exception:
        robots.allow_all = True
    return robots


_hosts: dict[str, _Host] = {}
_hosts_lock = threading.Lock()


def _host(url: str) -> _Host:
    key = origin(url)
    with _hosts_lock:
        return _hosts.setdefault(key, _Host(key))


def crawl_delay(url: str) -> float:
    """The seconds robots.txt asks to leave between two requests, or 0."""
    h = _host(url)
    with h.lock:
        h.allows(url)
        return float(h.robots.crawl_delay(USER_AGENT) or 0)


def decode(raw: bytes, charset: str | None) -> str:
    """Bytes as text by the charset the response names, or its meta tag.

    A name Python does not know (x-sjis, x-euc-jp) falls back to cp932, which also reads
    Shift_JIS's vendor characters, or to UTF-8 when the bytes are valid UTF-8.
    """
    named = charset or (m[1].decode() if (m := re.search(rb"charset=[\"']?([\w-]+)", raw[:2000])) else "")
    alias = {"shift_jis": "cp932", "x-sjis": "cp932", "sjis": "cp932", "x-euc-jp": "euc_jp"}.get(named.lower(), named)
    try:
        codecs.lookup(alias)
    except LookupError:
        try:
            return raw.decode("utf-8")
        except UnicodeDecodeError:
            alias = "cp932"
    return raw.decode(alias or "utf-8", errors="replace")


@cache
def license_status(url: str) -> str:
    """Only called for allowlisted license links. Never count a probe as a failed download."""
    h = _host(url)
    with h.lock:
        if not h.allows(url):
            return "unchecked"
        time.sleep(max(0.0, h.last + WAIT - time.monotonic()))
        req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
        try:
            with open_url(req, timeout=5, same_origin=True) as response:
                return "ok" if response.status == 200 else "unknown"
        except urllib.error.HTTPError as error:
            return str(error.code) if error.code in (404, 410) else "unknown"
        except Exception:
            return "unknown"
        finally:
            h.last = time.monotonic()


def get_bytes(url: str, limit: int = 10_000_000, *, same_origin: bool = False, optional: bool = False) -> bytes:
    """The body as bytes (a PDF); empty under the same conditions as get()."""
    h = _host(url)
    with h.lock:
        if not h.allows(url):
            if not optional:
                observations.request_failure(url, "robots_denied")
            return b""
        time.sleep(max(0.0, h.last + WAIT - time.monotonic()))
        req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
        try:
            with open_url(req, timeout=60, same_origin=same_origin) as r:
                return r.read(limit)
        except Exception as error:
            if not optional:
                observations.request_failure(url, error)
            return b""
        finally:
            h.last = time.monotonic()


def save(url: str, folder: Path, *, etag: str = "", last_modified: str = "", limit: int = 100_000_000) -> dict:
    """Download a file into folder as <sha256><the suffix of the URL> and return what was received.

    status: open, or not_modified (the server answered 304 to etag or last_modified), too_large
    (over limit bytes; nothing is kept), or a status of page(). The other keys (sha256, bytes,
    media_type, etag, last_modified, path) are filled only when the status is open."""
    h = _host(url)
    with h.lock:
        if not h.allows(url):
            return {"status": "refused"}
        time.sleep(max(0.0, h.last + WAIT - time.monotonic()))
        conditions = {"If-None-Match": etag, "If-Modified-Since": last_modified}
        headers = {"User-Agent": USER_AGENT, **{k: v for k, v in conditions.items() if v}}
        folder.mkdir(parents=True, exist_ok=True)
        partial = folder / f".{threading.get_ident()}.partial"
        try:
            with open_url(urllib.request.Request(url, headers=headers), timeout=60) as r, partial.open("wb") as f:
                digest, size = hashlib.sha256(), 0
                while block := r.read(1 << 20):
                    size += len(block)
                    if size > limit:
                        return {"status": "too_large"}
                    digest.update(block)
                    f.write(block)
                suffix = Path(urllib.parse.urlparse(url).path).suffix.lower()
                path = folder / f"{digest.hexdigest()}{suffix}"
                partial.replace(path)
                return {
                    "status": "open", "sha256": digest.hexdigest(), "bytes": size, "path": path,
                    "media_type": r.headers.get_content_type(),
                    "etag": r.headers.get("ETag") or "", "last_modified": r.headers.get("Last-Modified") or "",
                }
        except urllib.error.HTTPError as error:
            return {"status": "not_modified" if error.code == 304 else _status(error)}
        except Exception as error:
            return {"status": _status(error)}
        finally:
            partial.unlink(missing_ok=True)
            h.last = time.monotonic()


def _status(error: Exception) -> str:
    if isinstance(error, urllib.error.HTTPError):
        return {404: "not_found", 410: "not_found", 401: "refused", 403: "refused"}.get(error.code, "error")
    reason = getattr(error, "reason", error)
    if isinstance(reason, socket.gaierror) and reason.errno == socket.EAI_NONAME:
        return "not_found"
    return "no_response"


def page(url: str, html_only: bool = False, limit: int = 5_000_000, *, same_origin: bool = False,
         optional: bool = False) -> tuple[str, str, str]:
    """The status, the final URL and the text; both empty unless the status is open.

    not_found: 404, 410 or a host name that does not exist. refused: robots.txt, 401 or 403.
    error: another HTTP error. no_response: no answer. skipped: html_only and it is not HTML."""
    h = _host(url)
    with h.lock:
        if not h.allows(url):
            if not optional:
                observations.request_failure(url, "robots_denied")
            return "refused", "", ""
        time.sleep(max(0.0, h.last + WAIT - time.monotonic()))
        req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
        try:
            for attempt in range(TIMEOUT_RETRIES + 1):
                try:
                    with open_url(req, timeout=30, same_origin=same_origin) as r:
                        if html_only and "html" not in r.headers.get("content-type", ""):
                            return "skipped", "", ""
                        return "open", r.geturl(), decode(r.read(limit), r.headers.get_content_charset())
                except urllib.error.HTTPError as error:
                    # Some sites answer 408 to a share of requests whatever the interval; the next one opens
                    if error.code != 408 or attempt == TIMEOUT_RETRIES:
                        raise
                    time.sleep(WAIT)
        except Exception as error:
            if not optional:
                observations.request_failure(url, error)
            return _status(error), "", ""
        finally:
            h.last = time.monotonic()


def get(url: str, html_only: bool = False, limit: int = 5_000_000, *, same_origin: bool = False, optional: bool = False) -> tuple[str, str]:
    """The final URL and the text; empty when robots.txt disallows it, it is not opened,
    or html_only and it is not HTML."""
    return page(url, html_only, limit, same_origin=same_origin, optional=optional)[1:]


def text(fragment: str) -> str:
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", fragment))).strip()


def join(base: str, href: str) -> str:
    """The link as an absolute URL, or empty when it is not a URL (a full-width # after //)."""
    try:
        return urllib.parse.urljoin(base, html.unescape(href.strip()))
    except ValueError:
        return ""


def anchors(base: str, page: str) -> list[tuple[str, str]]:
    """The links of a page with their text, absolute and without fragments."""
    links = [(join(base, h), text(t)) for h, t in ANCHOR.findall(page)]
    return [(u.split("#")[0], t) for u, t in links if u.startswith("http")]


def locs(xml: str) -> list[str]:
    return re.findall(r"<loc>\s*([^<\s]+)", xml)


@cache
def _sitemap_index(site_origin: str) -> tuple[bool, tuple[str, ...]]:
    xml = get(site_origin + "/sitemap.xml")[1]
    return "<sitemapindex" in xml, tuple(locs(xml))


def sitemap(site_origin: str, wanted: Callable[[str], bool], children: int = 10) -> list[str]:
    """The URLs of /sitemap.xml that wanted() accepts.

    A sitemap index is followed one level, the wanted child sitemaps first. A site that keeps one
    sitemap per directory names the directory in the child's URL, so a wanted child also stands
    for its directory.
    """
    is_index, found = _sitemap_index(site_origin)
    if not is_index:
        return [u for u in found if wanted(u)]
    first = sorted(found, key=lambda u: not wanted(u))[:children]
    dirs = [re.sub(r"[^/]*\.xml(\.gz)?$", "", u) for u in found if wanted(u)]
    return dirs + [u for c in first for u in locs(get(c)[1]) if wanted(u)]
