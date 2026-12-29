"""Kakogawa's historical monthly register and annual district workbooks."""
from collections import defaultdict
from datetime import date
import json
import re
from urllib.parse import urlencode

from municipalities import judge, read, site
from municipalities.town_population import release_bytes


def periods(rows):
    """Keep the actual dates, including the transition from Heisei to Reiwa."""
    if rows[0][:5] != ["団体名", "基準日", "住所コード", "町名", "大字名"]:
        raise ValueError("Unexpected register header")
    if rows[0][5:] != ["人口総数（人）", "人口男（人）", "人口女（人）", "世帯数（世帯）"]:
        raise ValueError("Unexpected register measures")
    grouped = defaultdict(list)
    for row in rows[1:]:
        if not any(row):
            continue
        if len(row) != 9 or row[0] != "兵庫県加古川市":
            raise ValueError("Unexpected register row")
        m = re.fullmatch(r"(平成|令和)(元|\d+)年(\d+)月(\d+)日", judge.normalize(row[1]))
        if not m:
            raise ValueError(f"Unknown reference date: {row[1]}")
        year = (1988 if m[1] == "平成" else 2018) + int(m[2].replace("元", "1"))
        grouped[date(year, int(m[3]), int(m[4]))].append([row[3] + row[4], row[8], *row[5:8]])
    return grouped


def district(rows, year):
    """A chapter has one sheet per district with totals above the towns."""
    if (judge.normalize(rows[3][5]) != f"令和{year - 2018}年"
            or not any("各年10月1日現在" in judge.normalize(r[1]) for r in rows if len(r) > 1)
            or rows[7][1] != "総数" or rows[5][6:9] != ["総数", "男", "女"]):
        raise ValueError("Unexpected year or district layout")
    prefix = rows[2][1].strip()
    total = list(map(int, rows[7][5:9]))
    city = None
    previous = ""
    towns = []
    for row in rows[8:]:
        if not any(row[5:9]):
            continue
        if row[1] == "加古川市計":
            city = list(map(int, row[5:9]))
            continue
        if row[1] != "〃":
            previous = row[1].strip()
        if not previous or not prefix or (row[2] and not row[2].isdigit()):
            raise ValueError("Missing district or town name")
        name = prefix + previous + (row[2] + "丁目" if row[2] else "")
        towns.append([name, *[judge.normalize(v) for v in row[5:9]]])
    known = [r for r in towns if r[1:] != ["X"] * 4]
    sums = [sum(int(r[i]) for r in known) for i in range(1, 5)]
    if (not towns or any(a > b for a, b in zip(sums, total))
            or (len(known) == len(towns) and sums != total)):
        raise ValueError(f"District totals differ: {prefix}")
    return towns, total, city


def links(url):
    _, text = site.get(url, html_only=True, same_origin=True)
    if not text:
        raise ValueError(f"Missing yearbook page: {url}")
    return [(u, t) for u, t in site.anchors(url, text) if site.origin(u) == site.origin(url)]


def yearbook(index, year):
    page, = [u for u, t in links(index) if t.endswith("人口") and "統計書" in t]
    files = sorted({u for u, t in links(page) if "町丁別住民基本台帳人口" in t
                    and re.search(r"\.xlsx?$", u, re.I)})
    if len(files) != 13:
        raise ValueError(f"Expected 13 district files at {page}")
    totals, cities, rows = [], [], []
    for url in files:
        data = release_bytes(url, same_origin=True)
        towns, total, city = district(read.read(data, "XLSX").rows, year)
        totals.append(total)
        if city:
            cities.append(city)
        rows.extend((url, r) for r in towns)
    if cities != [[sum(col) for col in zip(*totals)]]:
        raise ValueError(f"City total differs at {page}")
    return rows


def releases(portal):
    for query in ("人口統計", "加古川市統計書"):
        url = portal + "/api/3/action/package_search?" + urlencode({"q": query, "rows": 50})
        data = json.loads(site.get_bytes(url, same_origin=True))["result"]
        for p in data["results"]:
            if p["organization"]["name"] != "kakogawashi" or p["license_id"] != "cc-by":
                continue
            for r in p["resources"]:
                link = r["url"]
                if (query == "人口統計" and p["name"].startswith("jinkoutokei_")
                        and "町丁別住民基本台帳人口" in r["name"] and r["format"] == "CSV"
                        and site.origin(link) == site.origin(portal)):
                    rows = read.read(release_bytes(link, same_origin=True), "CSV").rows
                    for day, towns in periods(rows).items():
                        yield day, [(link, row) for row in towns]
                if query == "加古川市統計書" and (m := re.fullmatch(r"r(\d+)toukeisyo", p["name"])):
                    year = int(m[1]) + 2018
                    if year >= 2024 and link.startswith("https://www.city.kakogawa.lg.jp/"):
                        yield date(year, 10, 1), yearbook(link, year)
