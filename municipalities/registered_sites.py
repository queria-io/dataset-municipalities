"""Where each government says it publishes open data: the Digital Agency's list and our corrections to it.

The Digital Agency's list is downloaded in the monthly survey and published as coverage.registered_catalogs.
Until the first download, coverage/reference/opendata_lg_list_20260630.csv is read.
corrections.csv: what we confirmed differs from that list, one row per government and URL:
- add: a site the list lacks (url, title)
- exclude: a listed site that no longer opens (url)
- move: a listed site that moved (url, new_url, title)
- unverified: a listed site we could not check; it stays in the result
"""

import csv
import io
import re
from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from urllib.parse import urljoin, urlsplit

from municipalities import site

ROOT = Path(__file__).resolve().parent.parent
FIRST_LIST = ROOT / "coverage" / "reference" / "opendata_lg_list_20260630.csv"
SOURCE_PAGE_URL = "https://www.digital.go.jp/resources/data_local_governments"
# Where FIRST_LIST was downloaded from
FIRST_URL = (
    "https://www.digital.go.jp/assets/contents/node/basic_page/field_ref_resources/"
    "2b1128e2-c699-4aa0-9206-37169a6697c8/3d2142af/20260630_resources_opendata_lg_list_02.csv"
)
LIST_LINK = re.compile(r'href="([^"]*/(\d{8})_resources_opendata_lg_list[^"/]*\.csv)"')
ACTIONS = {"add", "exclude", "move", "unverified"}
BLANK = re.compile(r"[-‐‑‒–—―−－ー]*")
LICENSES = {"cc-by": "CC-BY", "ccby": "CC-BY", "pdl1.0": "PDL1.0", "政府標準利用規約2.0": "政府標準利用規約2.0"}


def http_url(url: str) -> bool:
    try:
        parts = urlsplit(url)
        return parts.scheme in {"http", "https"} and bool(parts.hostname) and parts.username is None
    except ValueError:
        return False


def _squash(value: str) -> str:
    return re.sub(r"\s", "", value)


def blank(value: str) -> bool:
    """The list leaves a field empty or fills it with a dash of one kind or another."""
    return bool(BLANK.fullmatch(_squash(value)))


def _date(value: str) -> str | None:
    found = re.fullmatch(r"(\d{4})/(\d{1,2})/(\d{1,2})", value.strip())
    try:
        return date(*map(int, found.groups())).isoformat() if found else None
    except ValueError:
        return None


def _api(value: str) -> str:
    return {"有": "yes", "あり": "yes", "無": "no", "無し": "no", "なし": "no"}.get(_squash(value), "unknown")


def _license(value: str) -> str | None:
    return None if blank(value) else LICENSES.get(_squash(value).lower(), value.strip())


def _categories(value: str) -> list[str]:
    parts = re.split(r"[、,;；]|<br\s*/?>", value, flags=re.I)
    return [part.strip() for part in parts if not blank(part)]


def _sites(row: dict) -> list[dict]:
    sites = {}
    for n in "123":
        url, name = row[f"オープンデータ掲載サイトのURL{n}"].strip(), row[f"オープンデータ掲載サイトのURL{n}の名称"]
        if http_url(url):
            sites.setdefault(url, {"url": url, "name": urlsplit(url).netloc.lower() if blank(name) else name.strip()})
    return list(sites.values())


@dataclass(frozen=True)
class AgencyList:
    """The list as of a date, by lg_code, before the corrections."""

    as_of: str
    url: str
    rows: dict[str, dict]


def _parse(text: str) -> dict[str, dict]:
    rows = {}
    for row in csv.DictReader(io.StringIO(text)):
        if not (code := row["団体コード"].strip()):
            continue
        page = row["自治体サイトのオープンデータページURL"].strip()
        rows[code] = {
            "name": row["団体名"].strip(),
            "portalPageUrl": page if http_url(page) else None,
            "sites": _sites(row),
            "api": _api(row["API有無"]),
            "license": _license(row["ライセンス"]),
            "firstRegisteredAt": _date(row["初回登録日"]),
            "updatedAt": _date(row["更新日"]),
            "categories": _categories(row["主な分類"]),
        }
    if not rows:
        raise ValueError("the Digital Agency's list has no rows")
    return rows


def first_list() -> AgencyList:
    return AgencyList("2026-06-30", FIRST_URL, _parse(FIRST_LIST.read_text(encoding="utf-8-sig")))


def download() -> AgencyList:
    """The list the Digital Agency's page links to now. The date is in the file's name."""
    page = site.get_bytes(SOURCE_PAGE_URL).decode("utf-8")
    links = {(stamp, urljoin(SOURCE_PAGE_URL, href)) for href, stamp in LIST_LINK.findall(page)}
    if not links:
        raise ValueError(f"no list is linked from {SOURCE_PAGE_URL}")
    stamp, url = max(links)
    return AgencyList(date.fromisoformat(stamp).isoformat(), url, _parse(site.get_bytes(url).decode("utf-8-sig")))


def corrections(path: Path = ROOT / "corrections.csv") -> list[dict]:
    with path.open(encoding="utf-8", newline="") as source:
        rows = list(csv.DictReader(source))
    seen = set()
    for n, row in enumerate(rows, 2):
        key = row["lg_code"], row["url"]
        urls = [row["url"], row["new_url"]] if row["action"] == "move" else [row["url"]]
        problem = (
            "unknown action" if row["action"] not in ACTIONS
            else "not an http(s) URL" if not all(map(http_url, urls))
            else "the same government and URL twice" if key in seen
            else "a site needs a title" if row["action"] in {"add", "move"} and not row["title"]
            else "a reason and the date it was checked are required" if not row["reason"] or not row["checked_on"]
            else ""
        )
        if problem:
            raise ValueError(f"{path.name}:{n}: {problem}")
        date.fromisoformat(row["checked_on"])
        seen.add(key)
    return rows


def withdrawn(path: Path = ROOT / "corrections.csv") -> set[tuple[str, str]]:
    """The lg_code and URL of the sites the corrections take out of the result."""
    return {(row["lg_code"], row["url"]) for row in corrections(path) if row["action"] in {"exclude", "move"}}


def _corrected(sites: list[dict], fixes: list[dict]) -> tuple[list[dict], dict]:
    """The sites after the corrections, each URL once and added ones last, and how many
    were removed, moved and added. A site moved to one already there counts as removed."""
    by_url = {fix["url"]: fix for fix in fixes}
    result, changed = {}, {"removed": 0, "replaced": 0, "added": 0}
    for site in sites:
        fix = by_url.get(site["url"], {})
        moved = fix.get("action") == "move"
        now = {"url": fix["new_url"], "name": fix["title"]} if moved else site
        if fix.get("action") == "exclude" or now["url"] in result:
            changed["removed"] += 1
            continue
        result[now["url"]] = now
        changed["replaced"] += moved
    for fix in fixes:
        if fix["action"] == "add" and fix["url"] not in result:
            result[fix["url"]] = {"url": fix["url"], "name": fix["title"]}
            changed["added"] += 1
    return list(result.values()), changed


def baseline(agency: AgencyList) -> dict:
    """The list with the corrections applied, by lg_code, and what the corrections changed."""
    rows, fixes = corrections(), defaultdict(list)
    for row in rows:
        fixes[row["lg_code"]].append(row)

    result, total = {}, Counter()
    for code, listed in agency.rows.items():
        excluded = {fix["url"] for fix in fixes[code] if fix["action"] == "exclude"}
        sites, changed = _corrected(listed["sites"], fixes[code])
        total.update(changed)
        result[code] = listed | {
            "portalPageUrl": None if listed["portalPageUrl"] in excluded else listed["portalPageUrl"],
            "sites": sites,
            "deadSiteCount": changed["removed"],
            "listed": True,
        }
    for code in fixes.keys() - result.keys():
        sites, changed = _corrected([], fixes[code])
        total.update(changed)
        result[code] = {"sites": sites, "listed": False}
    return {
        "asOf": agency.as_of,
        "sourcePageUrl": SOURCE_PAGE_URL,
        "sourceUrl": agency.url,
        "municipalities": result,
        "survey": {
            "checkedAt": max(row["checked_on"] for row in rows),
            "addedCount": total["added"],
            "removedCount": total["removed"],
            "replacedCount": total["replaced"],
            "unverifiableCount": sum(row["action"] == "unverified" for row in rows),
        },
    }
