"""Measure the 31 standard items from complete catalogue title listings."""

import json
import logging
import random
import re
import time
from collections import Counter, defaultdict
from collections.abc import Container
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from urllib.parse import urlencode

from municipalities import catalog, site

log = logging.getLogger(__name__)

# These are the catalogues in the initial inventory. The host aliases are the
# public front ends of the same catalogues, not separate sources.
PORTALS = (
    ("data.bodik.jp", "https://data.bodik.jp/api/3/action/package_search", "ckan", 500),
    ("www.harp.lg.jp", "https://www.harp.lg.jp/opendata/api/package_search", "shirasagi", 500),
    ("opendata.pref.saitama.lg.jp", "https://opendata.pref.saitama.lg.jp/ckan_api/package_search", "dataeye", 100),
    ("opendata.pref.shizuoka.jp", "https://opendata.pref.shizuoka.jp/api/package_search", "shirasagi", 500),
    ("opendata.pref.aomori.lg.jp", "https://opendata.pref.aomori.lg.jp/api/package_search", "shirasagi", 500),
    ("miyagi.dataeye.jp", "https://miyagi.dataeye.jp/ckan_api/package_search", "dataeye", 100),
    ("hiroshima-opendata.dataeye.jp", "https://hiroshima-opendata.dataeye.jp/ckan_api/package_search", "dataeye", 100),
    ("opendata.pref.tokushima.lg.jp", "https://opendata.pref.tokushima.lg.jp/api/package_search", "shirasagi", 500),
    ("shimane-opendata.jp", "https://shimane-opendata.jp/ckan_api/package_search", "dataeye", 100),
    ("catalog.data.metro.tokyo.lg.jp", "https://catalog.data.metro.tokyo.lg.jp/api/3/action/package_search", "ckan", 500),
    ("yamaguchi-opendata.jp", "https://yamaguchi-opendata.jp/ckan/api/3/action/package_search", "ckan", 500),
    ("iwate.dataeye.jp", "https://iwate.dataeye.jp/ckan_api/package_search", "dataeye", 100),
)
ALIASES = {"odcs.bodik.jp": "data.bodik.jp"}
# Seconds between two municipalities read from one host (BODIK refuses an IP that reads too fast)
PAUSE = 2.0
# One worker per host: hosts are different servers, so they are read side by side
HOST_WORKERS = 256


def portal_host(url: str) -> str:
    host = site.host(url)
    return ALIASES.get(host, host)


def measurement_sites(baseline: list[dict], sites: list[dict]) -> list[dict]:
    """Use reconciled links, retaining active established measurement scope.

    Government information pages can sit alongside the API-backed catalogue.
    A new link on its own extends the measurement scope only if we know which
    catalogue API lists its items. Active original links still count even
    when their host cannot be queried.
    """
    supported = {portal[0] for portal in PORTALS}
    baseline_urls = {link["url"] for link in baseline}
    return [
        link for link in sites
        if link["url"] in baseline_urls or portal_host(link["url"]) in supported
    ]


def collect(endpoint: str, page_size: int) -> list[dict]:
    rows = []
    seen = set()
    expected = None
    for _ in range(500):
        url = endpoint + "?" + urlencode({"rows": page_size, "start": len(rows)})
        # The shared reader obeys robots.txt, spaces requests to each origin and
        # returns no body on refusal or exception. Stop this portal on failure.
        body = site.get_bytes(url, limit=50_000_000, same_origin=True)
        if not body:
            raise ValueError("catalogue could not be read")
        response = json.loads(body)
        result = response.get("result", response)
        batch, total = result.get("results"), result.get("count")
        if (response.get("success") is False or not isinstance(batch, list)
                or type(total) is not int or total <= 0):
            raise ValueError("catalogue did not return results and a positive count")
        if expected is not None and expected != total:
            raise ValueError("catalogue count changed during pagination")
        expected = total
        ids = {row.get("id") for row in batch}
        if not batch or None in ids or len(ids) != len(batch) or seen.intersection(ids):
            raise ValueError("catalogue returned an incomplete or repeated page")
        seen.update(ids)
        rows.extend(
            {
                **{key: row[key] for key in ("id", "name", "title", "url", "groups", "organization") if key in row},
                "modified": str(row.get("metadata_modified") or row.get("updated") or "")[:10],
                "formats": sorted({str(r.get("format") or "").upper() for r in row.get("resources") or []} - {""}),
            }
            for row in batch
        )
        if len(rows) == total:
            return rows
        if len(rows) > total:
            break
    raise ValueError("catalogue pagination did not finish")


def normalized(name: str) -> str:
    return re.sub(r'[\s「」｢｣（）()]', '', re.sub(r'^(北海道|東京都|(?:京都|大阪)府|.{2,3}県)', '', name))


def page_url(row: dict, endpoint: str, kind: str) -> str:
    """The page of the dataset in the catalogue, where a person reads it."""
    if kind == "shirasagi":
        return row.get("url") or ""
    if kind == "dataeye":
        return f"{endpoint.split('/ckan_api/')[0]}/datasets/{row.get('id')}"
    return f"{endpoint.split('/api/')[0]}/dataset/{row.get('name')}"


def title_by_code(rows: list[dict], kind: str, codes: dict[str, str], names: dict[str, str]):
    for row, code, title in rows_by_code(rows, kind, codes, names):
        yield code, title


def rows_by_code(rows: list[dict], kind: str, codes: dict[str, str], names: dict[str, str]):
    """Each catalogue row with the municipality code its publisher maps to."""
    for row in rows:
        if kind == "shirasagi":
            title = row.get("name") or ""
            organization_names = (g.get("name") or "" for g in row.get("groups") or [])
            code = next((match for org in organization_names for part in org.split("/")
                         if (match := names.get(normalized(part)))), None)
        else:
            title = row.get("title") or ""
            organization = row.get("organization") or {}
            if kind == "ckan":
                org = organization.get("name") or ""
                # The Digital Agency codes are either five digits or six
                # digits including the check digit. Tokyo also prefixes "t".
                if re.fullmatch(r"t13[0-9]{4}", org):
                    org = org[1:]
                code = codes.get(org[:5]) if re.fullmatch(r"[0-9]{5,6}", org) else None
                if len(org) == 6 and code != org:
                    code = None
            else:
                code = names.get(normalized(organization.get("title") or ""))
        if code and title:
            yield row, code, title


def classify(title: str, items: list[dict]) -> set[int]:
    return {
        item["no"] for item in items
        if any(word in title for word in item["keywords"])
        and not any(word in title for word in item["excludes"])
    }


def refresh(
    directory: list[dict], registry: list[dict], items: list[dict],
) -> tuple[dict[str, tuple[list[int], str]], dict[str, list[tuple]], dict[str, set[str]]]:
    """The item numbers measured for each municipality whose catalogues could all be read,
    the datasets of those catalogues (title, page URL, formats, modified, host) by municipality,
    and the municipalities with a dataset in each catalogue read."""
    # Avoid treating shared catalogues that cannot be mapped to an organization
    # as an observed absence. Only known public front ends participate.
    sites = {
        row["code"]: {portal_host(link["url"]) for link in row["sites"]}
        for row in directory
        if row["code"][2:5] != "000" and row["sites"]
    }
    hosts = set().union(*sites.values())
    codes = {row["lg_code"][:5]: row["lg_code"] for row in registry if row["lg_code"][2:5] != "000"}
    municipalities = [row for row in registry if row["lg_code"][2:5] != "000"]
    name_counts = Counter(normalized(row["name"]) for row in municipalities)
    names = {normalized(row["name"]): row["lg_code"] for row in municipalities
             if name_counts[normalized(row["name"])] == 1}
    titles = defaultdict(set)
    observed_hosts = defaultdict(set)
    datasets = defaultdict(list)
    publishers = {}

    def read(portal):
        host, endpoint, kind, page_size = portal
        try:
            rows = [
                (code, title, page_url(row, endpoint, kind), row.get("formats", []), row.get("modified", ""))
                for row, code, title in rows_by_code(collect(endpoint, page_size), kind, codes, names)
            ]
            if not rows:
                raise ValueError("no local government codes could be matched")
            return host, rows
        except (ValueError, TypeError, AttributeError) as error:
            log.warning("%s: catalog discovery not updated (%s)", host, error)
            return host, []

    with ThreadPoolExecutor(max_workers=6) as pool:
        for host, rows in pool.map(read, [portal for portal in PORTALS if portal[0] in hosts]):
            publishers[host] = {code for code, *_ in rows}
            for code, title, url, formats, modified in rows:
                if host in sites.get(code, ()):
                    observed_hosts[code].add(host)
                    titles[code].update(classify(title, items))
                    datasets[code].append((title, url, formats, modified, host))

    measured_at = datetime.now(UTC).date().isoformat()
    measured = [code for code, row_hosts in sites.items() if row_hosts <= observed_hosts[code]]
    return (
        {code: (sorted(titles[code]), measured_at) for code in measured},
        {code: datasets[code] for code in measured},
        publishers,
    )


def reading_order(targets: list[dict], known: Container[str]) -> list[dict]:
    """The municipalities without rows from an earlier build first, and each part in a random order,
    so the ones the time limit of own_catalogs leaves out are not the same in every build."""
    return sorted(random.sample(targets, len(targets)), key=lambda target: target["lg_code"] in known)


def own_catalogs(targets: list[dict], measured: set[str], budget: float = 1200.0) -> dict[str, list[tuple]]:
    """The datasets of the municipalities' own catalogs and websites, for those not measured in a
    shared catalogue. Each host is read by its own worker, one municipality after another in the
    order of the targets, with a pause between them, so every host starts at once and no host gets
    more than one request at a time. The hosts with the most municipalities start first. A host that
    fails once is not read further, and reading stops after the budget (seconds). A municipality
    whose catalog was not read is left out, keeping its previous rows."""
    deadline = time.monotonic() + budget
    by_host = defaultdict(list)
    for target in targets:
        if target["portal"] and target["lg_code"] not in measured:
            by_host[portal_host(target["portal"].removeprefix(catalog.SITE))].append(target)

    def read(host_targets):
        host, todo = host_targets
        out = {}
        started = time.monotonic()
        for target in todo:
            if time.monotonic() > deadline:
                log.warning("%s: catalog datasets not updated (out of time)", host)
                break
            try:
                packages = catalog.listing(target["portal"], target["portal_organization"])
            except Exception as error:  # noqa: BLE001 - one host failing leaves the others
                log.warning("%s: catalog datasets not updated from %s (%s)", target["lg_code"], host, error)
                break
            out[target["lg_code"]] = [
                (p.title, p.page_url, sorted({r.format for r in p.resources} - {""}), p.modified, host)
                for p in packages
            ]
            time.sleep(PAUSE)
        log.info("%s: %d of %d municipalities read in %.0f s", host, len(out), len(todo), time.monotonic() - started)
        return out

    found = {}
    hosts = sorted(by_host.items(), key=lambda item: -len(item[1]))
    with ThreadPoolExecutor(max_workers=max(1, min(len(hosts), HOST_WORKERS))) as pool:
        for rows in pool.map(read, hosts):
            found.update(rows)
    return found
