"""Measure the 31 standard items from complete catalogue title listings."""

import json
import logging
import random
import re
import time
from collections import defaultdict
from collections.abc import Container
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import UTC, datetime
from urllib.parse import parse_qsl, urlencode

from municipalities import catalog, site

log = logging.getLogger(__name__)

# The datasets of each municipality on each host (municipality code, host)
Listed = dict[tuple[str, str], list[catalog.Package]]

# The Hokkaido portal lists the municipalities' datasets only when asked for a word, and
# every title ends with the publisher in 【】.
# These are the catalogues in the initial inventory. The host aliases are the
# public front ends of the same catalogues, not separate sources.
# A SHIRASAGI catalogue without q searches for ":", which leaves out the datasets without a colon in
# their text. They are listed by a character every dataset has: "." of the names of its files.
PORTALS = (
    ("data.bodik.jp", "https://data.bodik.jp/api/3/action/package_search", "ckan", 500),
    ("www.harp.lg.jp", "https://www.harp.lg.jp/opendata/api/package_search?q=】", "shirasagi", 500),
    ("opendata.pref.saitama.lg.jp", "https://opendata.pref.saitama.lg.jp/ckan_api/package_search", "dataeye", 100),
    ("opendata.pref.shizuoka.jp", "https://opendata.pref.shizuoka.jp/api/package_search?q=.", "shirasagi", 500),
    ("opendata.pref.aomori.lg.jp", "https://opendata.pref.aomori.lg.jp/api/package_search?q=.", "shirasagi", 500),
    ("miyagi.dataeye.jp", "https://miyagi.dataeye.jp/ckan_api/package_search", "dataeye", 100),
    ("hiroshima-opendata.dataeye.jp", "https://hiroshima-opendata.dataeye.jp/ckan_api/package_search", "dataeye", 100),
    ("opendata.pref.tokushima.lg.jp", "https://opendata.pref.tokushima.lg.jp/api/package_search?q=.", "shirasagi", 500),
    ("shimane-opendata.jp", "https://shimane-opendata.jp/ckan_api/package_search", "dataeye", 100),
    ("catalog.data.metro.tokyo.lg.jp", "https://catalog.data.metro.tokyo.lg.jp/api/3/action/package_search", "ckan", 500),
    ("yamaguchi-opendata.jp", "https://yamaguchi-opendata.jp/ckan/api/3/action/package_search", "ckan", 500),
    ("iwate.dataeye.jp", "https://iwate.dataeye.jp/ckan_api/package_search", "dataeye", 100),
    ("opendata.pref.chiba.lg.jp", "https://opendata.pref.chiba.lg.jp/ckan_api/package_search", "dataeye", 100),
    ("www.okayama-opendata.jp", "https://www.okayama-opendata.jp/ckan_api/package_search", "dataeye", 100),
)
# The prefecture whose municipalities publish to the catalogue. Two prefectures can have a town of
# one name. BODIK is national
PREFECTURES = {
    "www.harp.lg.jp": "01", "opendata.pref.saitama.lg.jp": "11", "opendata.pref.shizuoka.jp": "22",
    "opendata.pref.aomori.lg.jp": "02", "miyagi.dataeye.jp": "04", "hiroshima-opendata.dataeye.jp": "34",
    "opendata.pref.tokushima.lg.jp": "36", "shimane-opendata.jp": "32", "catalog.data.metro.tokyo.lg.jp": "13",
    "yamaguchi-opendata.jp": "35", "iwate.dataeye.jp": "03", "opendata.pref.chiba.lg.jp": "12",
    "www.okayama-opendata.jp": "33",
}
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
    base, _, query = endpoint.partition("?")
    for _ in range(500):
        url = base + "?" + urlencode({**dict(parse_qsl(query)), "rows": page_size, "start": len(rows)})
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
            # The long descriptions of tens of thousands of datasets are not used
            {key: value for key, value in row.items() if key not in ("notes", "text", "extras", "tags")}
            for row in batch
        )
        if len(rows) == total:
            return rows
        if len(rows) > total:
            break
        time.sleep(site.crawl_delay(base))
    raise ValueError("catalogue pagination did not finish")


def normalized(name: str) -> str:
    return re.sub(r'[\s「」｢｣（）()]', '', re.sub(r'^(北海道|東京都|(?:京都|大阪)府|.{2,3}県)', '', name))


def package(row: dict, endpoint: str, kind: str) -> catalog.Package:
    """The dataset of a catalogue row, with its files."""
    if kind == "shirasagi":
        [found] = catalog.shirasagi_packages([row])
        return found
    portal = endpoint.split("/ckan_api/" if kind == "dataeye" else "/api/")[0]
    [found] = catalog.ckan_packages(portal, [row])
    return replace(found, page_url=f"{portal}/datasets/{row['id']}") if kind == "dataeye" else found


def names_in(registry: list[dict], prefecture: str) -> dict[str, str]:
    """The municipality code of each name only one municipality of the prefecture has ("" for the whole country)."""
    codes = defaultdict(set)
    for row in registry:
        if row["lg_code"][2:5] != "000" and row["lg_code"].startswith(prefecture):
            codes[normalized(row["name"])].add(row["lg_code"])
    return {name: next(iter(found)) for name, found in codes.items() if len(found) == 1}


def publisher_code(names: dict[str, str], publisher: str) -> str | None:
    """The municipality of a publisher: its name, or the name of one of its departments, <name>教育委員会."""
    publisher = normalized(publisher)
    if publisher in names:
        return names[publisher]
    name = max((name for name in names if name[-1:] in "市区町村" and publisher.startswith(name)), key=len, default="")
    return names.get(name)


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
                if re.fullmatch(r"[0-9]{5,6}", org):
                    code = codes.get(org[:5])
                    if len(org) == 6 and code != org:
                        code = None
                else:
                    code = names.get(normalized(organization.get("title") or ""))
            else:
                code = publisher_code(names, organization.get("title") or "")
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
) -> tuple[dict[str, tuple[list[int], str]], Listed, dict[str, set[str]]]:
    """The item numbers measured for each municipality whose catalogues could all be read,
    every municipality's datasets in the catalogues read, and the municipalities with a dataset
    in each of those catalogues (none for one that could not be read)."""
    # Avoid treating shared catalogues that cannot be mapped to an organization
    # as an observed absence. Only known public front ends participate.
    sites = {
        row["code"]: {portal_host(link["url"]) for link in row["sites"]}
        for row in directory
        if row["code"][2:5] != "000" and row["sites"]
    }
    hosts = set().union(*sites.values())
    codes = {row["lg_code"][:5]: row["lg_code"] for row in registry if row["lg_code"][2:5] != "000"}
    titles = defaultdict(set)
    observed_hosts = defaultdict(set)
    datasets = defaultdict(list)
    publishers = {}

    def read(portal):
        host, endpoint, kind, page_size = portal
        # Some catalogues also hold a few municipalities of the neighbouring prefectures
        names = names_in(registry, "") | names_in(registry, PREFECTURES.get(host, ""))
        try:
            rows = [
                (code, title, package(row, endpoint, kind))
                for row, code, title in rows_by_code(collect(endpoint, page_size), kind, codes, names)
            ]
            if not rows:
                raise ValueError("no local government codes could be matched")
            return host, rows
        except (ValueError, TypeError, AttributeError, KeyError) as error:
            log.warning("%s: catalog discovery not updated (%s)", host, error)
            return host, []

    with ThreadPoolExecutor(max_workers=6) as pool:
        for host, rows in pool.map(read, [portal for portal in PORTALS if portal[0] in hosts]):
            publishers[host] = {code for code, *_ in rows}
            for code, title, dataset in rows:
                datasets[code, host].append(dataset)
                if host in sites.get(code, ()):
                    observed_hosts[code].add(host)
                    titles[code].update(classify(title, items))

    measured_at = datetime.now(UTC).date().isoformat()
    measured = [code for code, row_hosts in sites.items() if row_hosts <= observed_hosts[code]]
    return (
        {code: (sorted(titles[code]), measured_at) for code in measured},
        dict(datasets),
        publishers,
    )


def reading_order(targets: list[dict], known: Container[str]) -> list[dict]:
    """The municipalities without rows from an earlier build first, and each part in a random order,
    so the ones the time limit of own_catalogs leaves out are not the same in every build."""
    return sorted(random.sample(targets, len(targets)), key=lambda target: target["lg_code"] in known)


def target_host(target: dict) -> str:
    return portal_host(target["portal"].removeprefix(catalog.SITE))


def own_sites(sites: list, websites: dict[str, str], known: Container[str]) -> list[dict]:
    """The open data pages and catalogs of the municipalities without a registered or shared
    catalogue (not in known), as targets of own_catalogs. A page on another government's website,
    or on a host several governments are listed with, does not say whose the datasets are. Nor is a
    page that does not name open data, such as the one of all the town's administration, read.
    websites: the official website of each government, by code."""
    owners, listed = defaultdict(set), defaultdict(set)
    for code, url in websites.items():
        owners[portal_host(url)].add(code)
    for row in sites:
        listed[portal_host(row.url)].add(row.lg_code)
    return [
        {"lg_code": row.lg_code, "portal": catalog.SITE * (row.kind == "site") + row.url, "portal_organization": ""}
        for row in sites
        if row.lg_code not in known and row.status == "open" and row.kind in ("site", "ckan", "dataeye", "shirasagi")
        and (row.kind != "site" or catalog.OPEN_DATA.search(catalog.normalize(row.title or "") + row.url))
        and (owners.get(host := portal_host(row.url)) or listed[host]) == {row.lg_code}
    ]


def own_catalogs(targets: list[dict], budget: float = 1200.0) -> Listed:
    """The datasets of the municipalities' own catalogs and websites. Each host is read by its own
    worker, one target after another in their order, with a pause between them, so every host starts
    at once and no host gets more than one request at a time. The hosts with the most targets start
    first. A host that fails once is not read further, and reading stops after the budget (seconds).
    A municipality whose targets on a host were not all read is left out, keeping its previous rows."""
    deadline = time.monotonic() + budget
    by_host = defaultdict(list)
    for target in targets:
        by_host[target_host(target)].append(target)

    def read(host_targets):
        host, todo = host_targets
        # By the dataset's ID: two open data pages of a website can list the same page
        out = defaultdict(dict)
        started = time.monotonic()
        done = 0
        for target in todo:
            if time.monotonic() > deadline:
                log.warning("%s: catalog datasets not updated (out of time)", host)
                break
            try:
                packages = catalog.listing(target["portal"], target["portal_organization"])
            except Exception as error:  # noqa: BLE001 - one host failing leaves the others
                log.warning("%s: catalog datasets not updated from %s (%s)", target["lg_code"], host, error)
                break
            out[target["lg_code"]].update((p.id, p) for p in packages)
            done += 1
            if done < len(todo):
                time.sleep(max(PAUSE, site.crawl_delay(target["portal"].removeprefix(catalog.SITE))))
        unread = {target["lg_code"] for target in todo[done:]}
        log.info("%s: %d of %d targets read in %.0f s", host, done, len(todo), time.monotonic() - started)
        return {(code, host): list(packages.values()) for code, packages in out.items() if code not in unread}

    found = {}
    hosts = sorted(by_host.items(), key=lambda item: -len(item[1]))
    with ThreadPoolExecutor(max_workers=max(1, min(len(hosts), HOST_WORKERS))) as pool:
        for rows in pool.map(read, hosts):
            found.update(rows)
    return found
