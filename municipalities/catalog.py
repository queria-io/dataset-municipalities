"""Find each item's file in a municipality's CKAN catalog."""

import json
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass

USER_AGENT = "queria-build (+https://queria.io)"


@dataclass(frozen=True)
class Source:
    package_title: str
    resource_name: str
    url: str
    format: str
    modified: str  # ISO date of the resource (or its package)
    page_url: str
    license: str  # the catalog's license id of the package


# A catalog that refuses a client sending many requests answers 403 or 429 for a while
RETRY_WAITS = (30, 60, 120, 240)


def _get(url: str) -> dict:
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    for wait in RETRY_WAITS + (None,):
        try:
            with urllib.request.urlopen(req, timeout=60) as r:
                return json.load(r)
        except urllib.error.HTTPError as e:
            if wait is None or e.code not in (403, 429, 500, 502, 503, 504):
                raise
            time.sleep(wait)
    raise AssertionError("unreachable")


def search(portal: str, organization: str, keyword: str, start: int = 0) -> list[dict]:
    rows = 1000
    q = urllib.parse.urlencode(
        {
            "q": f'title:"{keyword}"',
            # A catalog of one municipality has no organization to filter by
            **({"fq": f"organization:{organization}"} if organization else {}),
            "rows": rows,
            "start": start,
        }
    )
    result = _get(f"{portal}/api/3/action/package_search?{q}")["result"]
    rest = search(portal, organization, keyword, start + rows) if result["count"] > start + rows else []
    return result["results"] + rest


def _matches(item: dict, title: str) -> bool:
    return any(k in title for k in item["keywords"]) and not any(
        e in title for e in item["excludes"]
    )


def _preference(item: dict, package: dict) -> int:
    prefer = item.get("prefer", [])
    return next((i for i, p in enumerate(prefer) if p in package["title"]), len(prefer))


def _modified(resource: dict) -> str:
    return (resource.get("last_modified") or resource.get("created") or "")[:10]


def _resource(package: dict) -> dict | None:
    readable = [
        r for r in package["resources"] if (r.get("format") or "").upper() in ("CSV", "XLSX", "XLS")
    ]
    if not readable:
        return None
    # The newest file of the package; CSV before spreadsheets on the same day
    csv_first = sorted(readable, key=lambda r: (r.get("format") or "").upper() != "CSV")
    return sorted(csv_first, key=_modified, reverse=True)[0]


def find(portal: str, organization: str, item: dict) -> Source | None:
    packages = {
        p["id"]: p
        for k in item["keywords"]
        for p in search(portal, organization, k)
        if _matches(item, p["title"])
    }
    # Finer areas first (item's prefer), then the newest
    newest = sorted(packages.values(), key=lambda p: p["metadata_modified"], reverse=True)
    for package in sorted(newest, key=lambda p: _preference(item, p)):
        resource = _resource(package)
        if resource:
            return Source(
                package_title=package["title"],
                resource_name=resource.get("name") or "",
                url=resource["url"],
                format=(resource.get("format") or "").upper(),
                modified=(resource.get("last_modified") or package["metadata_modified"])[:10],
                page_url=f"{portal}/dataset/{package['name']}",
                license=package.get("license_id") or "",
            )
    return None
