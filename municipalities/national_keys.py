"""Identify rows of the standard datasets without replacing the publisher's values."""

import hashlib
import json
from collections import Counter
from urllib.parse import quote

from municipalities.judge import Issue, normalize

# The remaining standard items define a single column named ID. A school's ID
# identifies the school, not an individual row of its school district table.
ID_COLUMNS = {
    "population": ("地域コード", "調査年月日"),
    "open_data_list": ("データセット_ID", "ファイル_ID"),
    "school_lunch": ("レコードID",),
    "school_district": (),
    "support_system": ("支援制度ID",),
    "educational_institution": ("学校コード",),
}
ADDRESS_COLUMNS = ("所在地_都道府県", "所在地_市区町村", "所在地_町字", "所在地_番地以下")
POLLING_ADDRESS_COLUMNS = ("都道府県", "市区町村", "町字", "番地以下")
OTHER_IDENTITY_COLUMNS = {
    "aed": ("建物名等(方書)", "設置位置"),
    "polling_place": ("建物名等_方書", "投票所区分", "投票区名", "選挙区分"),
    "population": ("調査年月日",),
    "open_data_list": ("データセット_URL", "ファイル_タイトル", "ファイル_ダウンロードURL", "ファイル_アクセスURL"),
    "event": ("開始日", "開始時間", "場所名称", "Web開催URL"),
    "food_business": ("営業の種類", "許可年月日"),
    "school_lunch": (
        "学校名称", "対象学年", "提供年月日", "同一料理内通し番号", "食品名称（成分表）", "食品名称（独自）",
    ),
    "school_district": ("学校ID", "通学区域の住所", "通学区域_登録年月日", "ポリゴン_ファイル名"),
    "support_system": ("制度所管組織", "対象地域"),
    "educational_institution": (
        "教育機関_学校所在地_市区町村", "教育機関_学校所在地_町字", "教育機関_学校所在地_番地以下",
    ),
    "garbage_separation": ("分別区分",),
}


def _digest(values: tuple[str, ...]) -> str:
    return hashlib.sha256(json.dumps(values, ensure_ascii=False, separators=(",", ":")).encode()).hexdigest()


def _value(row: dict, column: str) -> str:
    value = row.get(column)
    return str(value) if value is not None else ""


def id_fields(item: dict) -> tuple[str, ...]:
    """Return the definition's identifier fields at the granularity of a table row."""
    return ID_COLUMNS.get(item["id"], ("ID",)) if "ods_no" in item else ()


def row_identity(item: dict, row: dict) -> tuple[str, ...]:
    """Return the source name, address and item-specific identity values."""
    if item["id"] == "polling_place":
        address = row.get("連結表記") or "".join(_value(row, col) for col in POLLING_ADDRESS_COLUMNS)
    else:
        address = row.get("所在地_連結表記") or "".join(_value(row, col) for col in ADDRESS_COLUMNS)
    return (
        normalize(_value(row, item["row_name"])),
        normalize(address),
        *(normalize(_value(row, col)) for col in OTHER_IDENTITY_COLUMNS.get(item["id"], ())),
    )


def assign(item: dict, publisher: str, rows: list[dict]) -> list[Issue]:
    """Record one national key per row and report the cases that required a derived key."""
    if "ods_no" not in item or not rows:
        return []

    prefix = f"{publisher}:{item['id']}"
    id_columns = id_fields(item)
    identifiers = [tuple(_value(row, col).strip() for col in id_columns) for row in rows]
    counts = Counter(identifier for identifier in identifiers if identifier and all(identifier))
    key_counts: Counter[str] = Counter()
    labels: Counter[str] = Counter()
    for row, identifier in zip(rows, identifiers, strict=True):
        if counts[identifier] == 1:
            encoded = ":".join(quote(value, safe="") for value in identifier)
            row["national_key"] = f"{prefix}:id:{encoded}"
            continue

        if not id_columns:
            label = "national_key_derived"
        else:
            label = "national_key_duplicate_id" if counts[identifier] else "national_key_missing_id"
        row["national_key"] = f"{prefix}:derived:{_digest(row_identity(item, row))}"
        fixes = row.setdefault("_fixes", [])
        if label not in fixes:
            fixes.append(label)
        labels[label] += 1
        key_counts[row["national_key"]] += 1

    # A name and address can describe multiple records. Use their remaining
    # published fields to distinguish them. Identical values keep a set of
    # ordinal suffixes to retain every row.
    if any(count > 1 for count in key_counts.values()):
        columns = [col["name"] for col in item["columns"] if col["name"] not in {"緯度", "経度"}]
        occurrences: Counter[str] = Counter()
        for row in rows:
            key = row["national_key"]
            if key_counts[key] > 1:
                key += ":" + _digest(tuple(_value(row, col) for col in columns))
                occurrences[key] += 1
                row["national_key"] = f"{key}:{occurrences[key]}"

    return [
        Issue(label, column="・".join(id_columns), count=count, fixed=True)
        for label, count in sorted(labels.items())
    ]
