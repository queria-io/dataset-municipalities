"""Bounded metadata for the independent observations archive. Never infer reuse rights."""
import re
import unicodedata

COLUMNS = {"license": "ファイル_ライセンス", "terms": "ファイル_利用規約", "copyright": "ファイル_著作権表記"}
FILE_FIELDS = ("ファイル_ID", "ファイル_タイトル", "ファイル_アクセスURL", "ファイル_ダウンロードURL", "ファイル形式")
VARIANTS = {"": "", "sa": "-SA", "nc": "-NC", "nd": "-ND", "ncsa": "-NC-SA", "ncnd": "-NC-ND"}
UNVERSIONED = {"CC-BY" + suffix for suffix in VARIANTS.values()} | {"PDL", "GJSTU"}
CC_URL = re.compile(r"https?://(?:www\.)?creativecommons\.org/(licenses/by(?:-nc)?(?:-sa|-nd)?|publicdomain/zero)"
                    r"/([1-4]\.0|2\.[15])(/jp)?(?:/(?:deed|legalcode)(?:\.[a-z-]{2,10})?)?/?")
BODIK_URL = re.compile(r"https://odcs\.bodik\.jp/[0-9]{6}/tos/?")
PDL_URL = "https://www.digital.go.jp/resources/open_data/public_data_license_v1.0"


def normalize(raw: str) -> str:
    """Only emit known tokens. A bare family name or an opaque reference is not a version."""
    if not isinstance(raw, str):
        return "other" if raw else ""
    text = unicodedata.normalize("NFKC", raw).strip().casefold()
    if not text:
        return ""
    if re.fullmatch(r"https?://(?:www\.)?opendefinition\.org/licenses/cc-by/?", text):
        return "CC-BY"
    if text.rstrip("/") == PDL_URL:
        return "PDL-1.0"
    if match := CC_URL.fullmatch(text):
        family, version, jp = match.groups()
        text = ("cc0" if family == "publicdomain/zero" else "cc-" + family[9:]) + version + (jp or "")
    compact = re.sub(r"[-‐‑–—−・_/()\s]", "", text)
    if compact in ("notspecified", "unspecified", "none", "未指定", "不明", "未設定", "未記入", "指定なし"):
        return "unspecified"
    if compact in ("その他非オープンライセンス", "restricted", "otherclosed", "allrightsreserved", "再利用禁止", "無断転載禁止"):
        return "restricted"
    if re.fullmatch(r"(?:jp)?(?:pdl|publicdatalicense|公共データ利用規約)(?:v(?:ersion)?|第)?1\.?0版?", compact):
        return "PDL-1.0"
    if compact in ("pdl", "jppdl", "公共データ利用規約", "publicdatalicense"):
        return "PDL"
    if match := re.fullmatch(r"(?:gjstu|政府標準利用規約)(?:(?:v(?:ersion)?|第)?([12])\.?0版?)?", compact):
        return f"GJSTU-{match[1]}.0" if match[1] else "GJSTU"
    if compact in ("cc0", "cczero", "cc010", "cc01.0", "cc01.0universal", "cc01.0全世界"):
        return "CC0-1.0"
    compact = re.sub(r"^(?:creativecommons|クリエイティブコモンズ(?:ライセンス)?)", "cc", compact)
    compact = compact.replace("attribution", "by").replace("表示", "by")
    compact = re.sub(r"^(?:cc)?byccby", "ccby", compact)
    compact = compact.replace("非営利", "nc").replace("改変禁止", "nd").replace("継承", "sa")
    match = re.fullmatch(r"ccby(ncsa|ncnd|nc|sa|nd|)(?:v(?:ersion)?)?"
                         r"(?:(1\.?0|2\.?[015]|3\.?0|4\.?0)(jp|japan|日本|国際|intl|international|unported)?)?"
                         r"(?:ライセンス|license)?", compact)
    if match:
        family = "CC-BY" + VARIANTS[match[1]]
        if not match[2]:
            return family
        jp = "-JP" if match[3] in ("jp", "japan", "日本") else ""
        return f"{family}-{match[2][0]}.{match[2][-1]}{jp}"
    return "other"


def probe_links(values, probe):
    # Never follow arbitrary URLs supplied by a catalog. No userinfo, fragments, ports or queries.
    return [probe(v) for v in dict.fromkeys(values) if isinstance(v, str) and v.startswith("https://")
            and (CC_URL.fullmatch(v) or v in (PDL_URL, PDL_URL + "/") or BODIK_URL.fullmatch(v))]


def summarize(columns, rows, *, probe=None):
    """Counts among file entries only. [] means historical header information is unavailable."""
    result = dict(files=0, missing=0, unversioned=0, copyright=0)
    if columns:
        result["columns"] = [key for key, name in COLUMNS.items() if name in columns]
    if probe:
        result.update(checked=0, broken=0)
    fields = FILE_FIELDS + (("データセット_URL",) if "URL" in columns else ())
    for row in rows:
        if not any(str(row.get(name) or "").strip() for name in fields):
            continue
        result["files"] += 1
        values = [str(row.get(COLUMNS[k]) or "").strip() for k in ("license", "terms")]
        terms = {normalize(value) for value in values} - {""}
        if probe:
            statuses = probe_links(values, probe)
            result["checked"] += int(any(s in ("ok", "404", "410") for s in statuses))
            result["broken"] += int(any(s in ("404", "410") for s in statuses))
        result["missing"] += int(not terms)
        result["unversioned"] += int(bool(terms) and terms <= UNVERSIONED)
        result["copyright"] += int(bool(str(row.get(COLUMNS["copyright"]) or "").strip()))
    return result


def inspect(source):
    origin = getattr(source, "license_origin", "configured")
    values = getattr(source, "license_terms", ()) if origin == "catalog" else (getattr(source, "license", ""),)
    terms = list(dict.fromkeys(t for value in values if (t := normalize(value))))
    link = "unchecked"
    if origin == "catalog":
        from municipalities import site
        statuses = probe_links(values, site.license_status)
        link = next((s for s in ("410", "404", "unknown", "ok") if s in statuses), link)
    return dict(origin=origin, license=next(iter(terms), ""), terms=terms, link=link)


def valid(data):
    if not isinstance(data, dict) or data.keys() - {"list"} != {"origin", "license", "terms", "link"}:
        return False
    terms = data["terms"]
    if (data["origin"] not in ("configured", "catalog", "site", "page", "policy", "excluded")
            or data["link"] not in ("ok", "unknown", "unchecked", "404", "410")
            or not isinstance(terms, list) or len(terms) > 20
            or any(not isinstance(t, str) or not t or len(t) > 32 or normalize(t) != t for t in terms)
            or data["license"] != next(iter(terms), "")):
        return False
    if "list" not in data:
        return True
    stats = data["list"]
    keys = {"files", "missing", "unversioned", "copyright", "checked", "broken"}
    if not isinstance(stats, dict) or stats.keys() != keys | {"columns"}:
        return False
    columns = stats["columns"]
    return (isinstance(columns, list) and columns == [c for c in COLUMNS if c in columns]
            and all(type(stats[k]) is int and 0 <= stats[k] <= 2**53 - 1 for k in keys)
            and stats["missing"] + stats["unversioned"] <= stats["files"] >= stats["copyright"]
            and stats["broken"] <= stats["checked"] <= stats["files"] - stats["missing"])
