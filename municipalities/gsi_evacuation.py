"""Municipality-level designated emergency evacuation sites distributed by GSI."""

import csv
import re
from pathlib import Path
from urllib.parse import urlsplit


PAGE = "https://www.gsi.go.jp/bousaichiri/hinanbasho-menseki.html"
LICENSE = "JP-PDL-1.0"
LICENSE_DEFINITION = {
    "id": LICENSE,
    "title": "公共データ利用規約（第1.0版）",
    "url": "https://www.digital.go.jp/resources/open_data/public_data_license_v1.0",
    "commercial_use": True,
    "attribution_required": True,
}
CSV_PATH = re.compile(r"/hinanjocp/defaultFtpData/csv/([0-9]{5})_2\.csv")
HAZARDS = ("洪水", "崖崩れ、土石流及び地滑り", "高潮", "地震", "津波", "大規模な火事", "内水氾濫", "火山現象")
ID_HEADERS = ("共通ID", "全国共通避難所・避難場所ID")
ALIASES = {
    "施設・場所名": "名称",
    **dict.fromkeys(ID_HEADERS, "ID"),
    **{hazard: f"災害種別_{hazard}" for hazard in HAZARDS},
}
ATTRIBUTION = (
    f"出典：[指定緊急避難場所・指定避難所データ（国土地理院）]({PAGE})。"
    "市町村が登録した指定緊急避難場所の情報をQueriaが加工しました。指定は災害種別ごとに異なります。"
    "指定緊急避難場所と指定避難所は区別してください。データは随時更新され、未掲載や更新前の情報があるため、"
    "最新の指定と詳細は該当する市町村に確認してください。第三者に提供する際も、リンク先の利用上の注意を伝えてください。"
)
ATTRIBUTION_EN = (
    f"Source: [Designated Emergency Evacuation Sites and Designated Shelters (GSI)]({PAGE}). "
    "Queria processed the designated emergency evacuation site records submitted by municipalities. "
    "Designations depend on the type of disaster. Distinguish designated emergency evacuation sites from designated shelters. "
    "The data are updated periodically and may be incomplete or outdated. Check the current designation and details with the municipality. "
    "When sharing the data, pass on the linked conditions of use."
)


def municipality_prefix(url: str) -> str | None:
    location = urlsplit(url)
    if location.scheme == "https" and location.netloc == "hinanmap.gsi.go.jp":
        match = CSV_PATH.fullmatch(location.path)
        return match[1] if match else None
    return None


def validate_publisher(rows: list[list[str]], prefix: str) -> None:
    header = rows[0] if rows else []
    column = next((header.index(name) for name in ID_HEADERS if name in header), None)
    records = [row for row in rows[1:] if any(value.strip() for value in row)]
    if column is None or not records or any(
        len(row) <= column or not re.fullmatch(f"E{prefix}[0-9]+", row[column].strip()) for row in records
    ):
        raise ValueError(f"GSI CSV does not identify municipality {prefix} in every record")


def with_sources(item: dict, directory: Path) -> dict:
    """Add approved GSI files without replacing a directly configured municipal source."""
    explicit = list(item.get("sources", []))
    reserved = {source["lg_code"] for source in explicit + item.get("exclude", [])}
    sources = {}
    for path in sorted(directory.glob("*.csv")):
        with path.open(encoding="utf-8", newline="") as file:
            for row in csv.DictReader(file):
                code, url = row["lg_code"], row["url"]
                if not re.fullmatch(r"[0-9]{6}", code) or code[:2] != path.stem or municipality_prefix(url) != code[:5]:
                    raise ValueError(f"GSI CSV does not belong to municipality {code}: {path}")
                if code in sources:
                    raise ValueError(f"Duplicate GSI source for municipality {code}: {path}")
                if code not in reserved:
                    sources[code] = row | {"title": "指定緊急避難場所一覧（国土地理院配布）", "format": "CSV",
                                           "page_url": PAGE, "license": LICENSE}
    if not sources:
        return item
    licenses = item.get("licenses", ["CC-BY-4.0"])
    return item | {
        "sources": explicit + list(sources.values()),
        "source_attributions": item.get("source_attributions", {}) | {PAGE: ATTRIBUTION},
        "source_attributions_en": item.get("source_attributions_en", {}) | {PAGE: ATTRIBUTION_EN},
        "licenses": licenses if LICENSE_DEFINITION in licenses else [*licenses, LICENSE_DEFINITION],
    }
