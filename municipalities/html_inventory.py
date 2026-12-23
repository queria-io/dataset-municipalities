"""An explicitly licensed list of download links, not a standard inventory file."""
import re
from urllib.parse import urlsplit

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


def harp_inventory(item, entry, source):
    """Reconstruct a publisher's catalog from its own HARP metadata, not the file contents."""
    from urllib.parse import unquote

    from municipalities import catalog, portal_license

    base = "https://www.harp.lg.jp/opendata/"
    end, terms = site.get(base + "terms.html", html_only=True, same_origin=True)
    if end != base + "terms.html" or "表示4.0国際" not in terms or "サービス提供団体が著作権を有する" not in terms:
        raise ValueError("Check HARP metadata terms")
    datasets = {}
    url = source.url
    for number in range(1, 51):
        end, html = site.get(url, html_only=True, same_origin=True)
        links = site.anchors(end, html)
        if end != url or not any(portal_license.harp_page(link) for link, _ in links):
            raise ValueError("Missing HARP search results")
        for link, title in links:
            if portal_license.harp_page(link) and title.endswith("【" + entry["publisher"] + "】"):
                datasets[link] = title
        following = {link for link, title in links if title == "次のページ"}
        if not following:
            break
        url = source.url.replace("/search/?", f"/search/index.p{number + 1}.html?")
        if following != {url}:
            raise ValueError("Unexpected HARP pagination")
    else:
        raise ValueError("Unbounded HARP pagination")

    names = [c["name"] for c in item["columns"]]
    records = []
    seen = set()
    for page, title in datasets.items():
        end, html = catalog.harp_html(page)
        if end != page or f'<h1 class="name">{title}</h1>' not in html:
            raise ValueError(f"Check HARP publisher: {page}")
        dataset = page.split("/")[-1].removesuffix(".html")
        updated = re.search(r"<dt>更新日時</dt>\s*<dd>([^<]+)", html)
        labels = portal_license.icon_labels(page, html)
        blocks = html.split('<div class="resource"')[1:]
        if not updated or not blocks:
            raise ValueError(f"Missing HARP metadata: {page}")
        for block in blocks:
            links = {link for link, label in site.anchors(page, block) if label == "ダウンロード"}
            if len(links) != 1:
                raise ValueError(f"Check HARP resource: {page}")
            link = links.pop()
            path = re.fullmatch(re.escape(page[:-5]) + r"/resource/([0-9]+)/([^/]+)", link)
            modified = re.search(r'更新日時</dt>\s*<dd class="info-list__content">([^<]+)', block)
            if not path or not modified or (dataset, path[1]) in seen:
                raise ValueError(f"Check HARP resource metadata: {page}")
            seen.add((dataset, path[1]))
            filename = unquote(path[2])
            records.append(dict.fromkeys(names, "") | {
                "全国地方公共団体コード": entry["lg_code"], "地方公共団体名": entry["publisher"],
                "データセット_ID": dataset, "データセット_タイトル": title, "データセット_URL": page,
                "データセット_最終更新日": catalog._japanese_date(updated[1]),
                "ファイル_ID": path[1], "ファイル_タイトル": filename,
                "ファイル_ダウンロードURL": link, "ファイル形式": filename.rsplit(".", 1)[-1].upper(),
                "ファイル_ライセンス": labels.get(portal_license.resource_key(link), ""),
                "ファイル_最終更新日": catalog._japanese_date(modified[1]),
                "_source_url": page, "_fixes": ["missing_code"],
            })
    if not records:
        raise ValueError("Empty HARP publisher inventory")
    observations.record_file_list(names, records)
    issues = [judge.Issue("missing_code", column="全国地方公共団体コード", fixed=True)]
    return judge.Result(issues + national_keys.assign(item, entry["lg_code"], records), names, records)
