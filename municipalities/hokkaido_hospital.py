"""Split Hokkaido's medical directory by location, keeping Hokkaido as publisher."""
import re
from functools import lru_cache
from urllib.parse import unquote

from municipalities import catalog, judge, national_keys, observations, ownership, read, site

PAGE = "https://www.harp.lg.jp/opendata/dataset/1243.html"
KINDS = ("病院", "診療所", "歯科")
RESOURCE = re.compile(re.escape(PAGE[:-5]) + r"/resource/[0-9]+/[0-9]+_([^_]+)_北海道_[^/]+\.csv")
PUBLISHER = "都道府県コード又は市区町村コード"
ALIASES = {"所在地": "所在地_連結表記", "市町村": "所在地_市区町村", "現存・休止": "状況"}


def resources():
    publisher, labels = catalog.harp_metadata(PAGE)
    if publisher != "北海道":
        raise ValueError("Cannot verify Hokkaido medical directory publisher")
    files = {}
    for url, token in labels.items():
        match = RESOURCE.fullmatch(unquote(url))
        if not match or match[1] not in KINDS:
            continue
        if token != "CC-BY" or match[1] in files:
            raise ValueError(f"Check license or multiple files for {match[1]}")
        files[match[1]] = url
    if set(files) != set(KINDS):
        raise ValueError("Incomplete Hokkaido medical directory")
    return files


@lru_cache(maxsize=3)
def table(url, kind):
    data = site.get_bytes(url, same_origin=True)
    rows = read.read(data, "CSV").rows if data else []
    required = (PUBLISHER, "都道府県名", "市町村", "名称", "所在地", "医療機関の種類")
    if len(rows) < 2 or any(rows[0].count(k) != 1 for k in required):
        raise ValueError(f"Missing Hokkaido medical directory columns or rows: {url}")
    positions = [rows[0].index(k) for k in required]
    by_city = {}
    for row in rows[1:]:
        if not any(row):
            continue
        code, pref, city, name, address, category = (row[i].strip() for i in positions)
        if (code, pref, category) != ("010006", "北海道", kind):
            raise ValueError(f"Unexpected medical directory publisher or type: {url}")
        by_city.setdefault(city, []).append(row)
    return rows[0], by_city


def build(m, item, aliases, today):
    code, city = m["lg_code"], m["name"]
    if ownership.name_codes(city, "北海道") != {code}:
        raise ValueError(f"Ambiguous Hokkaido municipality: {code}")
    files = resources()
    # The serial number (No) starts over in each file. It is not a facility ID.
    aliases = aliases | ALIASES
    records, issues = [], []
    for kind in KINDS:
        url = files[kind]
        observations.stage("download", url)
        header, groups = table(url, kind)
        rows = groups.get(city, [])
        if not rows:
            continue
        observations.stage("normalize")
        result = judge.judge(item, item["columns"], aliases, [header, *rows], "010006", "", today)
        if not result.rows:
            raise ValueError(f"No aligned records in {kind} for {code}")
        for record in result.rows:
            address = judge.normalize(record["所在地_連結表記"]).removeprefix("北海道")
            if not (address.startswith(city) or re.match(r"^[^郡]+郡" + re.escape(city), address)):
                raise ValueError(f"Conflicting address in {kind} for {code}")
            records.append(record | {"_source_url": url})
        issues.extend(result.issues)
    if not records:
        raise ValueError(f"No medical institutions in Hokkaido directory for {code}")
    # Coverage has one source per item, whereas each ODS row carries its exact URL.
    primary = records[0]["_source_url"]
    source = catalog.Source("道内医療機関一覧（位置情報付き）【北海道】", unquote(primary.rsplit("/", 1)[1]),
                            primary, "CSV", "", PAGE, "CC-BY", "catalog", ("CC-BY",))
    keys = national_keys.assign(item, code, records)
    return source, judge.Result(list(dict.fromkeys(issues)) + keys, [c["name"] for c in item["columns"]], records)
