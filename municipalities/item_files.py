"""The files of each item, chosen from the national list of datasets and files.

A dataset's file belongs to an item when the title of the dataset contains one of the item's words, or
when the file is named as the standard datasets name it. A page of a website and a dataset of HARP can
hold files about many things, so there the words are looked for in the title and the file's name
together. A file named as the standard names another item is not this item's. The files items.yml registers for a municipality replace the ones found.

One file is used per municipality and item: the one catalog.choose picks, among the files of the
municipality's registered catalog when it has any.
"""

import re
from collections import defaultdict
from collections.abc import Container, Iterable
from dataclasses import dataclass, replace

from municipalities import catalog, discovery, registry
from municipalities.catalog import Package, Resource

COLUMNS = {
    "local_government_code": "VARCHAR", "item": "VARCHAR", "dataset_title": "VARCHAR", "dataset_page_url": "VARCHAR",
    "name": "VARCHAR", "url": "VARCHAR", "format": "VARCHAR", "modified": "VARCHAR", "host": "VARCHAR",
    "matched_by": "VARCHAR", "selected": "BOOLEAN",
}
# What a browser or a content management system adds to the name of a second copy
COPY = re.compile(r"\s*\(\d+\)$")


@dataclass(frozen=True)
class Listed:
    host: str
    package: Package
    # The standard item each file is named for, by the file's URL
    slugs: dict[str, str]


def packages(datasets: Iterable[tuple], files: Iterable[tuple], slugs: Iterable[str]) -> dict[str, list[Listed]]:
    """The datasets of each municipality with their files, from the rows of catalog_datasets and
    catalog_files. A dataset whose catalog does not list the addresses of its files keeps the formats."""
    resources = defaultdict(list)
    for code, title, page_url, name, url, format, modified, _, _, host in files:
        resources[code, host, page_url, title].append(Resource(name or "", url, format or "", modified or ""))
    out = defaultdict(list)
    for code, title, page_url, formats, modified, host in dict.fromkeys(
            (*row[:3], tuple(row[3] or ()), *row[4:]) for row in datasets):
        listed = resources[code, host, page_url, title] or [Resource("", "", format, "") for format in formats]
        out[code].append(Listed(host, Package(
            id=page_url or title, title=title or "", modified=modified or "", page_url=page_url or "", license="",
            resources=listed), {r.url: slug for r in listed if (slug := named_for(slugs, r))}))
    return out


def named_for(slugs: Iterable[str], resource: Resource) -> str | None:
    """The slug of the standard datasets in the file's name, <code>_<slug>.csv or <code>_<slug>(1).csv."""
    stem = COPY.sub("", catalog._file_stem(resource.url))
    return max((slug for slug in slugs if stem.endswith(f"_{slug}")), key=len, default=None)


def candidates(item: dict, listed: list[Listed], catalogs: Container[str]) -> list[tuple[str, Listed]]:
    """The datasets of the item, each with what matched (title or file_name).
    catalogs: the hosts where a dataset is about one thing, as its title says."""
    out = []
    slug = catalog._slug(item)
    for one in listed:
        resources = [r for r in one.package.resources if one.slugs.get(r.url, slug) == slug]
        if not resources:
            continue
        one = replace(one, package=replace(one.package, resources=resources))
        whole = [one.package] if one.host in catalogs else [
            # A page has no date for its files but the one written beside the link
            replace(one.package, title=f"{one.package.title} {r.name}", resources=[r],
                    modified=r.modified or catalog._japanese_date(r.name) or one.package.modified)
            for r in one.package.resources
        ]
        for package in whole:
            if catalog._matches(item, package.title):
                out.append(("title", replace(one, package=package)))
            elif named := catalog._named(item, package):
                out.append(("file_name", replace(one, package=named)))
    return out


def catalog_hosts(kinds: Iterable[tuple[str, str]]) -> set[str]:
    """The hosts of the catalogs, among the (URL, kind) of the sites found. HARP's datasets are read file by file."""
    known = {portal[0] for portal in discovery.PORTALS}
    known.update(discovery.target_host(t) for t in registry.targets()
                 if t["portal"] and catalog.kind(t["portal"]) != "site")
    known.update(discovery.portal_host(url) for url, kind in kinds if kind and kind != "site")
    return known - {discovery.portal_host(catalog.HARP)}


def rows(datasets: Iterable[tuple], files: Iterable[tuple], items: list[dict], catalogs: Container[str]) -> list[tuple]:
    """The rows of coverage.item_files."""
    listed = packages(datasets, files, {slug for item in items if (slug := catalog._slug(item))})
    portals = {t["lg_code"]: discovery.target_host(t) for t in registry.targets() if t["portal"]}
    out = []
    for item in items:
        registered = defaultdict(list)
        for source in item.get("sources", []):
            registered[source["lg_code"]].append(source)
        for code, sources in registered.items():
            for n, s in enumerate(sources):
                url = s.get("url")
                page = s.get("page_url")
                out.append((code, item["id"], s.get("title"), page, None, url, s.get("format"), s.get("modified"),
                            discovery.portal_host(url or page or ""), "registered", n == len(sources) - 1))
        for code, all_listed in listed.items():
            if code in registered or not registry.applies(item, code):
                continue
            found = [
                (how, one.host, kept) for how, one in candidates(item, all_listed, catalogs)
                for kept in catalog.owned_by(code, [one.package])
            ]
            # Of a catalog's datasets as new as each other, the one whose title says little else than the word
            found.sort(key=lambda one: len(one[2].title) if one[1] in catalogs else 0)
            own = [package for _, host, package in found if host == portals.get(code)]
            source = catalog.choose(item, own) or catalog.choose(item, [package for *_, package in found])
            chosen = source and (source.package_title, source.page_url, source.resource_name, source.url)
            seen = set()
            for how, host, package in found:
                for r in package.resources:
                    key = package.title, package.page_url, r.name, r.url
                    if (key, r.format) in seen:
                        continue
                    seen.add((key, r.format))
                    out.append((code, item["id"], package.title, package.page_url, r.name or None, r.url or None,
                                r.format, r.modified or package.modified or None, host, how,
                                key == chosen and r.format == source.format))
    return out
