"""Identify terms for one distribution. This never authorizes an import."""

import re
import unicodedata
from io import BytesIO
from dataclasses import dataclass, replace
from functools import lru_cache
from urllib.parse import quote, urlsplit

from municipalities import catalog, license_observation, portal_license, site

TERMS = re.compile(
    r"オープンデータ.{0,12}(?:利用|について|規約)|利用規約|利用条件|ライセンス|著作権|サイトポリシー|このサイトについて|当サイトについて|ホームページについて|利用に[あ当]たって"
)
MARK = re.compile(
    r"ライセンス|利用条件|利用規約|クリエイティブ|CC\s*[- ]?BY|著作権|第三者|無断転載|PDL", re.I
)
LIMITED = re.compile(
    r"非営利(?!(?:目的)?(?:を問わず|に関わらず|にかかわらず|をとわず)|団体|組織)|営利目的.{0,10}(?:禁止|不可|できません)|改変禁止|継承|無断転載.{0,4}(?:禁止|禁じ)|転載禁止|複製禁止|CC[ -]?BY[ -]?(?:NC|SA|ND)",
    re.I,
)
STANDARD = re.compile(
    r"(?<![a-z])CC[ -]?BY(?:[ -]?(?:NC[ -]?(?:SA|ND)?|ND|SA))?|クリエイティブ[・ ]?コモンズ(?:[・ ]?ライセンス)?[・ ]?表示",
    re.I,
)
VERSION = re.compile(r"^[\s・国際第v-]*(4\.0|3\.0|2\.5|2\.1|2\.0|1\.0)\s*(JP|日本)?", re.I)
APPLIES = re.compile(
    r"(?:オープンデータ|本サイト|当サイト|本ウェブサイト|当ホームページ|本ホームページ|このサイト|当ウェブサイト).{0,100}(?:利用できます|適用|提供して|提供され|ご利用|利用することができ|ライセンスの|に従|に基づ)",
    re.I,
)
ASSIGN = re.compile(
    r"ライセンス\s*[:：]?\s*(?:CC|クリエイティブ|公共データ)|利用ルール\s*CC|提供され|提供して|利用できます|適用|のもと|に基づ|の下に|利用することができ|従って|利用いただけ"
)
AMBIGUOUS = re.compile(
    r"個別に確認|ファイルごとに異な|データごとに異な|各データのライセンス|個別のライセンスを確認|ライセンスの種類|ライセンス一覧|二次利用不可"
)


@dataclass(frozen=True)
class Finding:
    status: str
    license: str = ""
    evidence: str = ""
    policy: str = ""


def _clean(page):
    return re.sub(r"<!--.*?-->|<(script|style|noscript)\b[^>]*>.*?</\1>", " ", page, flags=re.S | re.I)


def _text(page):
    return unicodedata.normalize("NFKC", site.text(page))


def _labels(page):
    """Resolve an abbreviated family only against a single version of that same family."""
    text = _text(page)
    tokens = set()
    for href, _ in site.anchors("https://example.invalid/", page):
        value = license_observation.normalize(href)
        if value.startswith(("CC", "PDL", "GJSTU")):
            tokens.add(value)
    for alt in re.findall(r"""<img\b[^>]*?\balt=["']([^"']+)["']""", page, re.I):
        token = portal_license.label(alt)
        if token.startswith("CC"):
            tokens.add(token)
    text = re.sub(r"クリエイティブ[・ ]?コモンズ[・ ]?ライセンス(?:\(以下[^)]{1,36}\))?の表示", "CC BY", text)
    for m in STANDARD.finditer(text):
        version = VERSION.match(text[m.end() :])
        raw = m[0] if m[0].upper().startswith("CC") else "CC BY"
        if version and version[2] and version[1] == "4.0":
            tokens.add("other")  # "4.0 日本" needs confirmation.
        else:
            tokens.add(
                license_observation.normalize(raw + (version[0].strip("・国際第 ") if version else ""))
            )
    if re.search(r"(?:公共データ利用規約|\bPDL)\s*[( ]?(?:第|ver\.?|v)?\s*1\.0", text, re.I):
        tokens.add("PDL-1.0")
    for family in license_observation.UNVERSIONED:
        if any(t.startswith(family + "-") and t[len(family) + 1].isdigit() for t in tokens):
            tokens.discard(family)
    return tokens


def _key(url):
    parts = urlsplit(url)
    # A municipality may have migrated the identical path from HTTP to HTTPS.
    return parts.netloc.lower(), quote(parts.path, safe="/%:@!$&'()*+,;=-._~"), parts.query


def _trusted(url):
    p = urlsplit(url)
    return (
        p.scheme in ("http", "https")
        and p.hostname
        and (p.hostname.endswith(".jp") or p.hostname == "www.akaigawa.com")
        and p.netloc == p.hostname
        and not p.hostname.endswith(".local.jp")
        and not re.search(r"[\s\\]", p.netloc)
    )


def _candidate(page, *, policy=False, row=False):
    text = _text(page)
    values = _labels(page)
    if len(values) != 1 or LIMITED.search(text) or AMBIGUOUS.search(text):
        return ""
    token = next(iter(values))
    if token in ("other", "restricted", "unspecified", "CC-BY-4.0-JP") or "-NC" in token or "-ND" in token:
        return ""
    if policy and re.search("互換|参考例|を例として|データによって異な", text):
        return ""
    if policy:
        explicit = "オープンデータ利用規約" in text and re.search(
            r"(?:著作権|オープンデータ|コンテンツ).{0,60}クリエイティブ.{0,80}(?:ライセンスされています|もとで提供|下で提供)",
            text,
        )
        if not explicit and (
            not APPLIES.search(text) or not re.search("オープンデータ|コンテンツ|掲載されている情報", text)
        ):
            return ""
    elif not row and not ASSIGN.search(text) and not re.search(r'rel=["\']license["\']', page, re.I):
        return ""
    return token


def policy_links(url, page):
    # No cross-origin policy inheritance or file downloads.
    for link, title in site.anchors(url, page):
        if (
            site.origin(link) == site.origin(url)
            and TERMS.search(title)
            and link != url
            and not re.search(r"\.(?:docx?|xlsx?|zip|csv)(?:$|\?)", link, re.I)
        ):
            yield link


def _portal_default(end, page, file_url, read):
    # The joint portal can also proxy other sites. Its defaults cannot speak for those.
    if (
        "ライセンス" in _text(page)
        or "このリソースの情報" not in _text(page)
        or not any(link == file_url for link, _ in site.anchors(end, page))
        or re.search("第三者|転載禁止|利用制限|別途|CC[ -]?BY|著作権|PDL", _text(page), re.I)
    ):
        return None
    url = site.origin(end) + "/pages/terms"
    if url not in policy_links(end, page):
        return None
    final, terms = read(url)
    if final != url:
        return None
    text = re.sub(r"\s+", "", _text(_clean(terms)))
    if (
        "権利表記の記載がない限り" in text
        and "公共データ利用規約(第1.0版)" in text
        and "適用されています" in text
        and ("県内市町" in text or "構成市町" in text)
    ):
        return Finding("policy", "PDL-1.0", end, url)
    if "注があるものを除いて、クリエイティブ・コモンズ・ライセンスの表示4.0国際により利用できます" in text:
        return Finding("policy", "CC-BY-4.0", end, url)
    return None


def lookup(page_url, file_url, read):
    """read returns (final URL, HTML). A missing page never inherits site terms."""
    original = page_url
    if page_url.startswith("http://"):
        page_url = "https://" + page_url[7:]
    if not _trusted(page_url) or site.host(page_url) != site.host(file_url):
        return Finding("uncertain", evidence=page_url)
    host = site.host(page_url)
    kind = catalog.kind(page_url)
    if kind == "dataeye":
        if not re.fullmatch(r"/resource_download/[0-9]+", urlsplit(file_url).path):
            return Finding("uncertain", evidence=page_url)
        page_url = file_url.replace("/resource_download/", "/resources/")
        if not _trusted(page_url):
            return Finding("uncertain")
    end, page = read(page_url)
    if not page and original.startswith("http://") and _trusted(original):
        page_url = original
        end, page = read(original)
    if not page or not end or site.origin(end) != site.origin(page_url):
        return Finding("unreadable", evidence=page_url)
    if kind in ("dataeye", "shirasagi") or host == "www.harp.lg.jp":
        token = portal_license.detect(end, page, file_url)
        if not token and kind == "dataeye" and end == page_url:
            default = _portal_default(end, page, file_url, read)
            if default:
                return default
        return Finding("file" if token else "uncertain", token, end)
    page = _clean(page)
    links = site.anchors(end, page)
    if not any(_key(link) == _key(file_url) for link, _ in links):
        return Finding("uncertain", evidence=end)
    # Prefer an explicit license in the same table row. Don't borrow from a sibling row.
    local = set()
    other_rows = False
    for row in re.findall(r"<tr\b[^>]*>.*?</tr>", page, re.I | re.S):
        if any(_key(link) == _key(file_url) for link, _ in site.anchors(end, row)):
            if _labels(row):
                local.add(_candidate(row, row=True))
        elif any(
            re.search(r"\.(csv|xlsx?|zip|geojson|kml|pdf)(?:$|\?)", link, re.I)
            for link, _ in site.anchors(end, row)
        ) and _labels(row):
            other_rows = True
    if local:
        if len(local) == 1 and "" not in local:
            return Finding("file", local.pop(), end)
        return Finding("uncertain", evidence=end)
    if other_rows:
        return Finding("uncertain", evidence=end)
    values = _labels(page)
    if token := _candidate(page):
        return Finding("page", token, end)
    if values or LIMITED.search(_text(page)) or AMBIGUOUS.search(_text(page)):
        return Finding("uncertain", evidence=end)
    policies = {}
    found = ""
    candidates = list(dict.fromkeys(policy_links(end, page)))
    # The file page sometimes links to a catalog index which links to its terms.
    indexes = [
        link
        for link, label in links
        if site.origin(link) == site.origin(end)
        and link != end
        and re.fullmatch(
            r"(?:.{0,14}?[市町村区]|.{0,10}・)?(?:の)?オープンデータ(?:ライブラリ|サイト|ポータルサイト)?",
            label,
        )
    ]
    for index in list(dict.fromkeys(indexes))[:2]:
        final, body = read(index)
        if final and site.origin(final) == site.origin(end):
            candidates.extend(
                link
                for link, title in site.anchors(final, body)
                if site.origin(link) == site.origin(end)
                and re.search(r"オープンデータ.{0,5}(?:利用規約|利用条件)", title)
            )

    # A city may put reuse terms only in its top-level site navigation.
    home = site.origin(end) + "/"
    if end != home:
        home_url, front = read(home)
        if home_url and site.origin(home_url) == site.origin(end):
            candidates.extend(policy_links(home_url, front))
    candidates = sorted(
        dict.fromkeys(candidates), key=lambda url: not urlsplit(url).path.lower().endswith(".pdf")
    )
    for link in candidates[:5]:
        url, data = read(link)
        if not data or site.origin(url) != site.origin(end):
            continue
        if urlsplit(url).path.lower().endswith(".pdf"):
            data = re.sub(r"\s+", "", data)
        data = _clean(data)
        if MARK.search(_text(data)):
            found = found or url
        if token := _candidate(data, policy=True):
            if "オープンデータ" in _text(page) or re.search(r"open[_-]?data", end, re.I):
                policies[token] = url
    if len(policies) == 1:
        token, url = next(iter(policies.items()))
        return Finding("policy", token, url, url)
    return Finding(
        "uncertain" if found or MARK.search(_text(page)) else "not_found", evidence=end, policy=found
    )


@lru_cache(maxsize=64)
def read_html(url):
    if urlsplit(url).path.lower().endswith(".pdf"):
        from pypdf import PdfReader

        raw = site.get_bytes(url, limit=3_000_000, same_origin=True, optional=True)
        if not raw.startswith(b"%PDF-") or len(raw) >= 3_000_000:
            return "", ""
        try:
            doc = PdfReader(BytesIO(raw))
            if len(doc.pages) <= 16:
                return url, " ".join(p.extract_text() for p in doc.pages)
        except Exception:
            # Badly formed or protected terms are not a failure of the original file.
            pass
        return "", ""
    return site.get(url, html_only=True, same_origin=True, optional=True)


def enrich(source):
    if not source or (source.license or "").strip() or source.license_terms or not source.page_url:
        return source
    try:
        result = lookup(source.page_url, source.url, read_html)
    except (ValueError, UnicodeError, AssertionError):
        return source
    if not result.license:
        return source
    origin = "catalog" if result.status == "file" else result.status
    return replace(source, license=result.license, license_origin=origin, license_terms=(result.license,))
