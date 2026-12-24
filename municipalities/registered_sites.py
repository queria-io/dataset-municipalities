"""Where each government says it publishes open data: the Digital Agency's list and our corrections to it.

coverage/reference/opendata_lg_list_<YYYYMMDD>.csv: the Digital Agency's list as downloaded, one file per
reference date. The latest one is read.
corrections.csv: what we confirmed differs from that list, one row per government and URL:
- add: a site the list lacks (url, title)
- exclude: a listed site that no longer opens (url)
- move: a listed site that moved (url, new_url, title)
- unverified: a listed site we could not check; it stays in the result
"""

import csv
import re
from collections import Counter, defaultdict
from datetime import date
from pathlib import Path
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parent.parent
REFERENCE = ROOT / "coverage" / "reference"
SOURCE_PAGE_URL = "https://www.digital.go.jp/resources/data_local_governments"
# Where the latest list was downloaded from
SOURCE_URL = (
    "https://www.digital.go.jp/assets/contents/node/basic_page/field_ref_resources/"
    "2b1128e2-c699-4aa0-9206-37169a6697c8/3d2142af/20260630_resources_opendata_lg_list_02.csv"
)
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
    return f"{found[1]}-{int(found[2]):02}-{int(found[3]):02}" if found else None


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


def latest_list() -> tuple[Path, str]:
    """The latest downloaded list and its reference date."""
    path = max(REFERENCE.glob("opendata_lg_list_*.csv"), key=lambda p: p.name)
    stamp = path.stem.removeprefix("opendata_lg_list_")
    if not SOURCE_URL.rsplit("/", 1)[1].startswith(stamp):
        raise ValueError(f"SOURCE_URL is not where {path.name} was downloaded from")
    return path, date.fromisoformat(stamp).isoformat()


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


def baseline() -> dict:
    """The list with the corrections applied, by lg_code, and what the corrections changed."""
    path, as_of = latest_list()
    with path.open(encoding="utf-8-sig", newline="") as source:
        listed = [row for row in csv.DictReader(source) if row["団体コード"].strip()]
    rows, fixes = corrections(), defaultdict(list)
    for row in rows:
        fixes[row["lg_code"]].append(row)

    result, total = {}, Counter()
    for row in listed:
        code = row["団体コード"].strip()
        page = row["自治体サイトのオープンデータページURL"].strip()
        excluded = {fix["url"] for fix in fixes[code] if fix["action"] == "exclude"}
        sites, changed = _corrected(_sites(row), fixes[code])
        total.update(changed)
        result[code] = {
            "name": row["団体名"].strip(),
            "portalPageUrl": page if http_url(page) and page not in excluded else None,
            "sites": sites,
            "api": _api(row["API有無"]),
            "license": _license(row["ライセンス"]),
            "firstRegisteredAt": _date(row["初回登録日"]),
            "updatedAt": _date(row["更新日"]),
            "categories": _categories(row["主な分類"]),
            "deadSiteCount": changed["removed"],
            "listed": True,
        }
    for code in fixes.keys() - result.keys():
        sites, changed = _corrected([], fixes[code])
        total.update(changed)
        result[code] = {"sites": sites, "listed": False}
    return {
        "asOf": as_of,
        "sourcePageUrl": SOURCE_PAGE_URL,
        "sourceUrl": SOURCE_URL,
        "municipalities": result,
        "survey": {
            "checkedAt": max(row["checked_on"] for row in rows),
            "addedCount": total["added"],
            "removedCount": total["removed"],
            "replacedCount": total["replaced"],
            "unverifiableCount": sum(row["action"] == "unverified" for row in rows),
        },
    }
