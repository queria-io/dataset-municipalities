"""An explicitly licensed list of download links, not a standard inventory file."""
import re
from urllib.parse import unquote, urlsplit

from municipalities import judge, national_keys, observations, site


def records(item, entry, source):
    end, page = site.get(source.url, html_only=True, same_origin=True)
    heading = entry["inventory_heading"]
    if (end != source.url or not source.license or not entry["license_notice"]
            or entry["license_notice"] not in site.text(page) or page.count(heading) != 1):
        raise ValueError("Inventory heading or reuse notice changed")
    section, close, _ = page.split(heading, 1)[1].partition("</p>")
    if not close:
        raise ValueError("Unclosed inventory paragraph")
    names = [c["name"] for c in item["columns"]]
    rows = []
    seen = set()
    for line in re.split(r"<br\s*/?>", section, flags=re.I):
        links = site.anchors(end, line)
        if not links and not site.text(line):
            continue
        if len(links) != 1:
            raise ValueError("Expected one download per line")
        url, label = links[0]
        suffix = urlsplit(url).path.rsplit(".", 1)[-1].upper()
        if (site.origin(url) != site.origin(end) or not label or url in seen
                or suffix not in {"CSV", "XLS", "XLSX", "ZIP", "JSON", "GEOJSON"}):
            raise ValueError("Unexpected inventory link")
        seen.add(url)
        title = re.sub(r"\s*\([0-9.,]+[KMG]?B\)$", "", label, flags=re.I)
        match = site.ANCHOR.search(line)
        if not title or not match:
            raise ValueError("Missing link title")
        description = site.text(line[match.end():])
        rows.append(dict.fromkeys(names, "") | {
            "全国地方公共団体コード": entry["lg_code"], "地方公共団体名": entry["publisher"],
            "データセット_タイトル": title, "データセット_URL": end,
            "ファイル_タイトル": title, "ファイル_ダウンロードURL": url, "ファイル_説明": description,
            "ファイル形式": suffix,
            "ファイル_ライセンス": source.license, "_fixes": ["missing_code"],
        })
    if not rows:
        raise ValueError("No inventory entries")
    observations.record_file_list(["ファイル_ダウンロードURL", "ファイル_ライセンス"], rows)
    issues = [judge.Issue("other_format", count=sum(c["requirement"] == "必須" for c in item["columns"]),
                          original="0"), judge.Issue("missing_code", column="全国地方公共団体コード", fixed=True)]
    return judge.Result(issues + national_keys.assign(item, entry["lg_code"], rows), names, rows)


def harp_inventory(item, entry):
    """Reconstruct a publisher's catalog from its own HARP metadata, not the file contents."""
    from municipalities import catalog

    terms_url = f"{catalog.HARP}/terms.html"
    end, terms = site.get(terms_url, html_only=True, same_origin=True)
    if end != terms_url or "表示4.0国際" not in terms or "サービス提供団体が著作権を有する" not in terms:
        raise ValueError("Check HARP metadata terms")
    names = [c["name"] for c in item["columns"]]
    records = []
    for package in catalog.listing(catalog.HARP, entry["publisher"]):
        for resource in package.resources:
            path = re.fullmatch(re.escape(package.page_url[:-5]) + r"/resource/([0-9]+)/([^/]+)", resource.url)
            if not path or not package.modified or not resource.modified:
                raise ValueError(f"Check HARP resource metadata: {package.page_url}")
            filename = unquote(path[2])
            records.append(dict.fromkeys(names, "") | {
                "全国地方公共団体コード": entry["lg_code"], "地方公共団体名": entry["publisher"],
                "データセット_ID": package.id, "データセット_タイトル": package.title,
                "データセット_URL": package.page_url, "データセット_最終更新日": package.modified,
                "ファイル_ID": path[1], "ファイル_タイトル": filename,
                "ファイル_ダウンロードURL": resource.url, "ファイル形式": filename.rsplit(".", 1)[-1].upper(),
                "ファイル_ライセンス": "".join(resource.license_terms),
                "ファイル_最終更新日": resource.modified,
                "_source_url": package.page_url, "_fixes": ["missing_code"],
            })
    if not records:
        raise ValueError("Empty HARP publisher inventory")
    observations.record_file_list(names, records)
    issues = [judge.Issue("missing_code", column="全国地方公共団体コード", fixed=True)]
    return judge.Result(issues + national_keys.assign(item, entry["lg_code"], records), names, records)
