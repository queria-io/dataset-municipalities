"""Judge a published file against the item's definition, and fix what can be fixed.

The judgement is made on the file as published. The fixed rows are a separate
result: fixing never changes the stage the file is judged at.
"""

import re
import unicodedata
from collections import Counter
from dataclasses import dataclass
from datetime import date

from municipalities import ownership, registry, shacl

TOTAL_NAMES = re.compile(r"^(市|町|村|区)?(合計|総計|総数|計|小計|全体)$|^全(市|町|村|区)$")
# The masks of the sample rows the definitions come with (○○公民館)
MASK = re.compile(r"[○〇]{2}")
# Template guidance rows placed below headers in Digital Agency standard formats
DESCRIPTION_CELL = re.compile(r"[をに]記載(?:[。.)）]|$)")
EXAMPLE_ADDRESS_COLUMNS = ("所在地_連結表記", "連結表記", "学校所在地_市区町村名", "教育機関_学校所在地_市区町村")
# The file's own version in a facility's place (Ver202505)
VERSION = re.compile(r"(?:ver\.?|v|バージョン)\s*\d+(?:[._-]\d+)*", re.IGNORECASE)
# The older definitions name the publisher in these columns
LEGACY_CODES = ("都道府県コード又は市区町村コード", "都道府県コード又は市町村コード", "市区町村コード", "市町村コード", "団体コード")
LEGACY_NAMES = ("市区町村名", "市町村名", "市町村")
NUMBER = re.compile(r"^-?\d+(\.\d+)?$")
GROUPED_NUMBER = re.compile(r"-?\d{1,3}(?:,\d{3})+(?:\.\d+)?")
DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
LOOSE_DATE = re.compile(r"^(\d{4})[/年.\-](\d{1,2})[/月.\-](\d{1,2})日?$")
CAPACITY = "想定収容人数"
STALE_DAYS = 365
VALUE_LABELS = {"empty": "empty_value", "format": "value_format"}


@dataclass(frozen=True)
class Issue:
    label: str
    column: str = ""
    original: str = ""
    count: int = 0
    fixed: bool = False


@dataclass(frozen=True)
class Result:
    issues: list[Issue]
    header: list[str]  # the definition's column names, in its order
    rows: list[dict]  # the fixed rows: definition column -> value, plus "_fixes"


def normalize(name: str) -> str:
    return re.sub(r"\s", "", unicodedata.normalize("NFKC", name))


def _heading_targets(columns: list[dict], aliases: dict[str, str], item: dict) -> dict[str, str]:
    """Match variants of the standard headings and of required columns' earlier names."""
    required = {c["name"] for c in columns if c["requirement"] == "必須"}
    targets = {header_key(k): v for k, v in aliases.items() if v in required}
    targets.update({header_key(k): v for k, v in item.get("alternate_headers", {}).items()})
    targets.update({header_key(c["name"]): c["name"] for c in columns})
    return targets


def find_header(rows: list[list[str]], columns: list[dict], aliases=None, *, item=None) -> int:
    """Use the same heading variants in publisher selection and in the required-column check."""
    targets = _heading_targets(columns, aliases or {}, item or {})
    defined = {c["name"] for c in columns}
    earlier = {normalize(k) for k, v in (aliases or {}).items() if v in defined}
    scores = [sum(header_key(h) in targets or normalize(h) in earlier for h in row) for row in rows[:20]]
    return max(range(len(scores)), key=lambda i: (scores[i], -i)) if scores else 0


def map_columns(header: list[str], columns: list[dict], aliases: dict[str, str]) -> dict[str, int]:
    """Definition column -> index in the file, by its name (normalized) or an earlier name.
    A column may have had several earlier names; the first one the file has is taken."""
    by_normal = {normalize(h): i for i, h in reversed(list(enumerate(header))) if normalize(h)}
    earlier: dict[str, list[str]] = {}
    for old, new in aliases.items():
        earlier.setdefault(new, []).append(normalize(old))

    def index(name: str) -> int | None:
        if normalize(name) in by_normal:
            return by_normal[normalize(name)]
        return next((by_normal[old] for old in earlier.get(name, []) if old in by_normal), None)

    return {c["name"]: i for c in columns if (i := index(c["name"])) is not None}


def header_key(name: str) -> str:
    """Match punctuation and form instructions only in column headings."""
    name = re.sub(r"\((必須|プルダウンから選択)\)$", "", normalize(name))
    return re.sub(r"(?<!^)_|[、・,()\[\]]", "", name)


def _alternatives(item: dict, aliases: dict[str, str], targets: dict[str, str], header: list[str], found: dict[str, int],
                  body: list[list[str]]) -> dict[str, list[int]]:
    """Additional, equivalent columns in source order. Keep the primary mapping first."""
    headings = [header_key(h) for h in header]
    if item.get("id") == "fire_hydrant" and "名称" in headings:
        # Some inventories use a letter and a serial number as the hydrant name.
        j = headings.index("名称")
        values = [normalize(r[j]) for r in body if j < len(r) and r[j].strip()]
        if values and all(re.fullmatch(r"[A-Za-z]+-[0-9]+", v) for v in values):
            targets["名称"] = "ID"
    if item.get("id") == "hospital":
        for h in headings:
            if re.fullmatch(r"診療科目[1-9][0-9]*", h):
                targets[h] = "診療科目"
    if item.get("id") == "preschool" and "認定" in headings:
        # A capacity by certification category is not the whole preschool's capacity.
        targets.pop("定員", None)
    # Old column names may also occur beside standard columns. Do not let
    # independent lookups choose different locations or intervals.
    first = {h: i for i, h in reversed(list(enumerate(headings)))}
    defined = set(targets.values())
    legacy = {header_key(k): v for k, v in aliases.items() if v in PAIRED_COLUMNS and v in defined}
    if ("経度" not in found and targets.get("軽度") == "経度"
            and headings.count("緯度") == headings.count("軽度") == 1):
        found["経度"] = first["軽度"]  # A misspelling of 経度 beside 緯度
    for pair in PAIRS:
        left, right = pair
        if item.get("id") == "cultural_property" and left == "電話番号":
            continue
        if all(n in defined and header_key(n) in first for n in pair):
            # Choose the same occurrence on both sides, even if one has a form suffix.
            for name in pair:
                found[name] = first[header_key(name)]
            continue
        if left not in found or right not in found:
            if left == "緯度":
                for name in pair:
                    if name in found and headings[found[name]] != name:
                        del found[name]
            continue
        a, b = headings[found[left]], headings[found[right]]
        if (left == "緯度" and [header[found[left]], header[found[right]]] == item.get("coordinate_headers")
                and headings.count(a) == headings.count(b) == 1):
            continue
        if _same_pair(pair, a, b):
            continue
        # A source can explicitly map a numeric column heading to a coordinate.
        # Only an existing mapping, never a numeric value by itself, qualifies.
        if left == "緯度" and ((NUMBER.fullmatch(a) and b == right) or
                            (a == left and (NUMBER.fullmatch(b) or b == "軽度"))):
            continue
        # An earlier heading beside a standard one is still the only interval in the file.
        if left != "緯度" and not any(targets.get(h, legacy.get(h)) in pair for i, h in enumerate(headings)
                                    if i not in (found[left], found[right])):
            continue
        for name in pair:
            if headings[found[name]] != header_key(name):
                del found[name]

    extra = {}
    for i, h in enumerate(headings):
        name = targets.get(h, legacy.get(h))
        # Never extend the existing owner, contact or notes columns with personal details.
        if item.get("id") == "cultural_property" and name in {"所有者等", "備考", "電話番号"}:
            continue
        if not name or name == CAPACITY or i in found.values():
            continue
        extra.setdefault(name, []).append(i)
    return extra


# Columns that describe one measurement, interval, or related value.
PAIRS = (
    ("緯度", "経度"), ("員数（数）", "員数（単位）"), ("高度の種別", "高度の値"),
    ("外部識別子", "外部識別子の値"), ("座標参照系", "座標参照系コード"),
    ("開始時間", "終了時間"), ("診療開始時間", "診療終了時間"), ("利用開始時間", "利用終了時間"),
    ("開始時刻", "終了時刻"), ("子供預かり開所時間", "子供預かり閉所時間"),
    ("開始日", "終了日"), ("掲載開始日", "掲載終了日"), ("公募開始日", "公募終了日"),
    ("受付開始日", "受付終了日"), ("許可開始日", "許可満了日"), ("属性情報設定年月日", "属性情報廃止年月日"),
    ("申込開始日", "申込開始時刻"), ("参加申込終了日", "参加申込終了時間"),
    ("料金種別", "料金"), ("子供預かり料金種別", "子供預かり料金"),
    *((name, name + "_ライセンス") for name in ("画像", "画像1", "画像2")),
    *((prefix + "電話番号", prefix + "内線番号") for prefix in ("", "連絡先", "データセット_連絡先")),
)

PAIRED_COLUMNS = {name for pair in PAIRS for name in pair}

# Different source headings can map to the same standard pair. Never zip across layouts.
PAIR_HEADINGS = {(header_key(a), header_key(b)) for a, b in (
    ("latitude", "longitude"), ("北緯", "東経"), ("原点(緯度)", "原点(経度)"),
    ("緯度(10進法)", "経度(10進法)"), ("JGD2011_10進_Y", "JGD2011_10進_X"),
    ("世界_10進_Y", "世界_10進_X"), ("設置場所_緯度", "設置場所_経度"),
    ("利用可能開始時間", "利用可能終了時間"), ("startTime", "endTime"),
    ("開始時間※オープンデータ定義書注2参照", "終了時間※オープンデータ定義書注3参照"),
    ("AED画像_画像", "AED画像_ライセンス"), ("数量", "数量(単位)"), ("数量", "単位"),
    ("11.緯度", "12.経度"), ("18.開始時間", "19.終了時間"), ("13.電話番号", "14.内線番号"),
    ("開始時間", "終了時間"), ("開始時刻", "終了時刻"), ("電話番号", "内線番号"), ("員数（数）", "単位"),
)}


def _same_pair(pair, a, b):
    if (a, b) in PAIR_HEADINGS:
        return True
    left, right = map(header_key, pair)
    if re.fullmatch(r"[0-9]+" + re.escape(left), a) and re.fullmatch(r"[0-9]+" + re.escape(right), b):
        return int(a[:-len(left)]) + 1 == int(b[:-len(right)])
    # A shared prefix/suffix names the same location, e.g. 施設_緯度 and 施設_経度.
    return left in a and a.replace(left, right, 1) == b


def _pair_sources(pair, header, found, extra):
    """Match repeated headings by occurrence, including empty columns."""
    def groups(name):
        indices = list(extra.get(name, []))
        # The only pair may have a spelling variant on just one side.
        if name in found and not indices and not all(n in found for n in pair) and pair[0] != "緯度":
            indices.append(found[name])
        grouped = {}
        for i in indices:
            grouped.setdefault(header_key(header[i]), []).append(i)
        return grouped

    first, second = map(groups, pair)
    for a, left in first.items():
        for b, right in second.items():
            if len(left) == len(right) and _same_pair(pair, a, b):
                yield from zip(left, right)


def _supplement_pairs(records, body, extra, header, found, supplemented):
    for pair in PAIRS:
        left, right = pair
        if left not in extra and right not in extra:
            continue
        sources = list(_pair_sources(pair, header, found, extra))
        for name in pair:
            if name in extra:
                found.setdefault(name, extra[name][0])
        for index, (record, row) in enumerate(zip(records, body)):
            for name in pair:
                if name in extra:
                    record.setdefault(name, "")
            a, b = (record.get(n, "").strip() for n in pair)
            if a and b:
                continue
            for i, j in sources:
                if max(i, j) >= len(row):
                    continue
                x, y = row[i].strip(), row[j].strip()
                if not x or not y or (a and a != x) or (b and b != y):
                    continue
                if not a:
                    record[left] = row[i]
                if not b:
                    record[right] = row[j]
                supplemented.add(index)
                break
            else:
                # An independent value (e.g. a phone without an extension) can stand alone.
                if a or b or left == "緯度":
                    continue
                single = [(n, row[i]) for n in pair for i in extra.get(n, [])
                          if i < len(row) and row[i].strip()]
                if len(single) == 1:
                    name, value = single[0]
                    record[name] = value
                    supplemented.add(index)


def _supplement(records: list[dict], body: list[list[str]], extra: dict[str, list[int]],
                header: list[str], found: dict[str, int]) -> set[int]:
    supplemented = set()
    _supplement_pairs(records, body, extra, header, found, supplemented)
    buildings = any(header_key(h) == "棟名称" for h in header)
    building_numbers = set()
    for name, indices in extra.items():
        if name in PAIRED_COLUMNS:
            continue
        found.setdefault(name, indices[0])
        for index, (record, row) in enumerate(zip(records, body)):
            if record.get(name, "").strip():
                continue
            record.setdefault(name, "")
            populated = [i for i in indices if i < len(row) and row[i].strip()]
            if name == "法人番号":
                # A second column with this heading can contain a different identifier.
                populated = [i for i in populated if re.fullmatch(r"[0-9]{13}", normalize(row[i]))]
            if not populated:
                continue
            if name == "診療科目":
                record[name] = "、".join(row[i] for i in populated)
            elif name.endswith(("日時特記事項", "時間特記事項")) and (
                len(populated) > 1 or not header_key(header[populated[0]]).endswith(("特記事項", "備考"))
            ):
                record[name] = "\n".join(f"{header[i]}：{row[i]}" for i in populated)
            else:
                populated = populated[:1]
                record[name] = row[populated[0]]
            if buildings and name == "ID" and header_key(header[populated[0]]) == "施設番号":
                building_numbers.add(index)
            else:
                supplemented.add(index)
    if building_numbers:
        groups = {}
        place = ("名称", "所在地_連結表記", "所在地_全国地方公共団体コード", "所在地_都道府県",
                 "所在地_市区町村", "所在地_町字", "所在地_番地以下")
        for i, record in enumerate(records):
            # Buildings of one facility can differ in their phone number or notes.
            key = tuple(normalize(record.get(n, "")) for n in place)
            if not any(key):
                key = tuple(v for n, v in record.items() if n != "ID")
            groups.setdefault(key, []).append(i)
        for group in groups.values():
            ids = {records[i]["ID"].strip() for i in group if records[i]["ID"].strip()}
            for i in building_numbers.intersection(group):
                if len(ids) > 1:
                    records[i]["ID"] = ""
                else:
                    supplemented.add(i)
    return supplemented


def _summary_rows(body: list[list[str]], found: dict[str, int]) -> set[int]:
    """A separate count table may put its breakdown under the source address column."""
    result = set()
    identifying = [found[n] for n in ("名称", "ID", "名称_通称") if n in found]
    start = None
    for i, row in enumerate(body):
        if any(j < len(row) and row[j].strip() for j in identifying):
            start = None
            continue
        if start is None:
            fields = [header_key(v) for v in row]
            if {"指定区分", "件数", "内訳"} <= set(fields):
                group, count = fields.index("指定区分"), fields.index("件数")
                start = i
        elif (max(group, count) < len(row) and TOTAL_NAMES.fullmatch(normalize(row[group]))
              and normalize(row[count]).isdigit()):
            result.update(range(start, i + 1))
            start = None
    return result


def _capacity_column(header: list[str], body: list[list[str]], aliases: dict[str, str], index: int) -> int:
    # Use one measure for the whole file. Some tables leave the standard
    # column blank alongside a populated evacuation site column.
    def populated(i: int) -> bool:
        return any(i < len(row) and row[i].strip() not in ("", "-") for row in body)

    if populated(index):
        return index
    for alias, name in aliases.items():
        if name == CAPACITY:
            for i, heading in enumerate(header):
                if header_key(heading) == header_key(alias) and populated(i):
                    return i
    return index


def check_digit(code5: str) -> str:
    total = sum(int(d) * w for d, w in zip(code5, (6, 5, 4, 3, 2)))
    return code5 + str((11 - total % 11) % 10)


def valid_lg_code(value: str) -> bool:
    return bool(re.fullmatch(r"\d{6}", value)) and check_digit(value[:5]) == value


def _fix_lg_code(value: str, publisher: str, *, location: bool, city: str = "", prefecture: str = "") -> str:
    v = unicodedata.normalize("NFKC", value).strip()
    if not location and publisher and not valid_lg_code(v):
        return publisher
    if location and re.fullmatch(r"[0-9]{5}", v):
        # A spreadsheet may have lost a leading zero, or the file may omit the check digit.
        codes = ownership.code_candidates(v)
        if len(codes) > 1:
            codes = {code for code in codes if code[:2] == publisher[:2]}
        # Do not confirm a code contradicted by an explicit municipality in the source.
        places = ownership.name_codes(city, prefecture)
        if len(codes) != 1 or (places and codes.isdisjoint(places)):
            return value
        return next(iter(codes))
    return v


def _fix_date(value: str) -> str:
    normalized = unicodedata.normalize("NFKC", value).strip()
    date_value = normalized.removesuffix(" 00:00:00")
    if date_value != normalized and DATE.fullmatch(date_value):
        return date_value
    m = LOOSE_DATE.match(normalized)
    return f"{int(m[1]):04d}-{int(m[2]):02d}-{int(m[3]):02d}" if m else value


def _float(value: str) -> float | None:
    try:
        return float(unicodedata.normalize("NFKC", value))
    except ValueError:
        return None


def _in_japan_bounds(lat: str, lng: str) -> bool:
    a, b = _float(lat), _float(lng)
    return a is not None and b is not None and 20 <= a <= 46 and 122 <= b <= 154


def _swapped(lat: str, lng: str) -> bool:
    return _in_japan_bounds(lng, lat)


def _is_example_row(record: dict[str, str], row_name: str) -> bool:
    """Return True if a row is a masked sample row or a template description row."""
    name = normalize(record.get(row_name, ""))
    if MASK.match(name) and any(MASK.search(record.get(col, "")) for col in EXAMPLE_ADDRESS_COLUMNS):
        return True
    if DESCRIPTION_CELL.search(name):
        return sum(bool(DESCRIPTION_CELL.search(normalize(value))) for value in record.values()) >= 2
    return False


def _continue_names(records: list[dict], row_name: str) -> set[tuple]:
    """Fill an empty name from the row above it. Returns the filled rows."""
    filled = set()
    name = ""
    for r in records:
        if r.get(row_name, "").strip():
            name = r[row_name]
        elif name:
            r[row_name] = name
            filled.add(tuple(r.items()))
    return filled


def _select(item, records, header, body, found, present, issues):
    row_name = item["row_name"]
    totals = {i for i, r in enumerate(records) if TOTAL_NAMES.match(normalize(r.get(row_name, "")))}
    for rule in item.get("summary_rows", []):
        if not rule or not any(rule.values()) or any(header.count(h) != 1 for h in rule):
            raise ValueError("Expected unambiguous source columns for a summary row")
        conditions = [(header.index(h), value) for h, value in rule.items()]
        totals.update(i for i, raw in enumerate(body)
                      if all(j < len(raw) and raw[j].strip() == v for j, v in conditions))
    # Both the name and the address: a real name alone may be masked (○○家住宅)
    examples = [r for r in records if _is_example_row(r, row_name)]
    indices = [i for i, r in enumerate(records) if i not in totals and r not in examples]
    # A version stands alone, next to the title of the list at most
    title = {found[n] for n in (row_name, "投票区名") if n in found}
    versions = {i for i in indices if VERSION.fullmatch(normalize(records[i].get(row_name, "")))
                and not any(v.strip() for j, v in enumerate(body[i]) if j not in title)}
    indices = [i for i in indices if i not in versions]
    # Page headings can differ outside the required columns. Count them and
    # section/continuation rows before identical records are collapsed.
    required_headers = {found[n] for n in present}
    separators = set()
    if len(required_headers) >= 2:
        headings = [(j, header_key(header[j])) for j in required_headers]
        separators.update(i for i in indices if all(
            j < len(body[i]) and header_key(body[i][j]) == heading for j, heading in headings
        ))
    if item.get("id") == "cultural_property" and row_name in present:
        separators.update(_summary_rows(body, found))
        # Keep unnamed records with other identifying details, such as coordinates.
        identifying = (row_name, "名称_通称", "名称_カナ", "名称_英語", "ID", "場所名称", "緯度", "経度",
                       "所在地_連結表記", "所在地_町字", "所在地_番地以下",
                       "員数（数）", "員数（単位）", "概要", "説明")
        separators.update(i for i in indices if not any(records[i].get(n, "").strip() for n in identifying))
    if separators:
        indices = [i for i in indices if i not in separators]
    empty = 0
    if row_name.endswith("名称") and row_name in present and {"所在地_連結表記", "連結表記"}.intersection(present):
        fields = present + [n for n in ("名称_通称", "施設通称") if n in found]
        facilities = [i for i in indices if any(records[i][n].strip() for n in fields)]
        empty = len(indices) - len(facilities)
        indices = facilities

    if totals:
        issues.append(Issue("total_row", column=row_name, count=len(totals), fixed=True))
    if examples:
        issues.append(Issue("example_row", column=row_name, count=len(examples), fixed=True))
    if versions:
        issues.append(Issue("version_row", column=row_name, count=len(versions), fixed=True))
    if separators:
        issues.append(Issue("separator_row", count=len(separators), fixed=True))
    if empty:
        issues.append(Issue("empty_facility_row", count=empty, fixed=True))
    return indices


def judge(item: dict, columns: list[dict], aliases: dict[str, str], rows: list[list[str]],
          publisher: str, modified: str, today: date, *, inspect_inventory=None) -> Result:
    names = [c["name"] for c in columns]
    header_at = find_header(rows, columns, aliases, item=item)
    header = rows[header_at] if rows else []
    found = map_columns(header, columns, aliases)
    stale = (
        [Issue("stale", original=modified)]
        if modified and (today - date.fromisoformat(modified)).days > STALE_DAYS
        else []
    )
    required = [c["name"] for c in columns if c["requirement"] == "必須"]
    body = [r for r in rows[header_at + 1:] if any(v.strip() for v in r)]
    if header[:1] == ["#property"]:
        # LinkData spreadsheets put the RDF schema immediately below the column names.
        body = [row for row in body if row[0] not in ("#object_type_xsd", "#property_context")]
    metadata = {i for i, h in enumerate(header) if h in item.get("empty_row_metadata", ())}
    lines = len(body)
    if metadata:
        body = [row for row in body if any(v.strip() for i, v in enumerate(row) if i not in metadata)]
    primary = found.copy()
    extra = _alternatives(item, aliases, _heading_targets(columns, aliases, item), header, found, body)
    present = [n for n in required if n in found or n in extra]
    # A file in another layout altogether gets one label instead of one per column
    if len(present) * 2 < len(required):
        return Result([Issue("other_format", count=len(required), original=str(len(present)))] + stale,
                      names, [])
    records = [{n: (r[i] if i < len(r) else "") for n, i in found.items()} for r in body]

    # Project the first matching source column for each heading without filling
    # its blanks, combining fields or changing the source's unit of observation.
    source_found = {n: js[0] for n, js in extra.items()} | found
    variants = [n for n, i in found.items() if primary.get(n) != i]
    supplemented = _supplement(records, body, extra, header, found)
    for n in variants:
        supplemented.update(i for i, r in enumerate(records) if r[n].strip())
    # Reviewed layouts that write a further venue below its event, leaving the name empty.
    # Dates and times stay empty: the file does not say they are the same at each venue.
    continued = _continue_names(records, item["row_name"]) if item.get("continued_names") else set()
    row_issues: list[Issue] = []
    indices = _select(item, records, header, body, found, present, row_issues)
    capacity = None
    if item.get("id") == "evacuation_space" and CAPACITY in found:
        index = _capacity_column(header, [body[i] for i in indices], aliases, found[CAPACITY])
        if index != found[CAPACITY]:
            capacity = header[index]
            found[CAPACITY] = index
            for i in indices:
                value = body[i][index] if index < len(body[i]) else ""
                records[i][CAPACITY] = value
                if value.strip() not in ("", "-"):
                    supplemented.add(i)

    separate = bool(extra) or capacity is not None
    if separate:
        raw = [{n: r[i] if i < len(r) else "" for n, i in source_found.items()} for r in body]
        if continued:
            _continue_names(raw, item["row_name"])
        row_issues = []
        selected = _select(item, raw, header, body, source_found, present, row_issues)
        source = list({tuple(raw[i].values()): raw[i] for i in selected}.values())

    issues: list[Issue] = []
    if header_at:
        issues.append(Issue("rows_before_header", count=header_at, fixed=True))
    issues += [
        Issue("renamed_column", column=n, original=header[i], fixed=True)
        for n, i in source_found.items()
        if header[i] != n
    ]
    issues += [Issue("missing_column", column=n) for n in required if n not in source_found]

    if len(body) < lines:
        issues.append(Issue("metadata_only_row", count=lines - len(body), fixed=True))
    issues += row_issues
    kept = [records[i] for i in indices]
    # Deduplicate on the data alone. Any contributing row may have supplied the correction.
    supplemented_keys = {tuple(records[i].values()) for i in indices if i in supplemented}
    unique = list({tuple(r.values()): r for r in kept}.values())
    if not separate:
        source = unique
        selected = indices
    if len(source) < len(selected):
        issues.append(Issue("duplicate_row", count=len(selected) - len(source), fixed=True))

    # A legacy inventory may have valid license information even if it cannot be
    # published as the current standard. Inspect only deduplicated source rows.
    if inspect_inventory and item.get("id") == "open_data_list" and source:
        keys = list(source_found)
        if "データセット_URL" in source_found and header_key(header[source_found["データセット_URL"]]) == "URL":
            keys.append("URL")
        inspect_inventory(keys, source)

    if continued:
        issues.append(Issue("continued_row", column=item["row_name"], count=len(continued), fixed=True))

    fixed = [dict(r, _fixes=[*(["continued_row"] if tuple(r.items()) in continued else []),
                            *(["supplemented_column"] if tuple(r.values()) in supplemented_keys else [])])
             for r in unique]
    if supplemented_keys:
        issues.append(Issue("supplemented_column", column=CAPACITY if capacity else "", original=capacity or "",
                            count=len(supplemented_keys), fixed=True))

    if separate:
        # Report only what the original columns contained. Apply fixes separately to the output.
        _check_values(item, columns, source_found, header, [dict(r, _fixes=[]) for r in source], publisher, issues)
        _check_values(item, columns, found, header, fixed, publisher, [])
    else:
        _check_values(item, columns, found, header, fixed, publisher, issues)

    issues += stale

    missing = set(required) - found.keys()
    complete = not missing
    # Standard event sheets may supply the address only as four components.
    # Keep the missing-column issue and never fabricate a venue from a city alone.
    if item.get("id") == "event" and missing == {"所在地_連結表記"}:
        parts = ("所在地_都道府県", "所在地_市区町村", "所在地_町字", "所在地_番地以下")
        if all(n in found for n in parts):
            count = 0
            for row in fixed:
                if all(row[n].strip() for n in parts[:3]):
                    row["所在地_連結表記"] = "".join(row[n].strip() for n in parts)
                    if "supplemented_column" not in row["_fixes"]:
                        row["_fixes"].append("supplemented_column")
                    count += 1
            if count:
                issues.append(Issue("supplemented_column", column="所在地_連結表記", count=count, fixed=True))
                complete = True
    # Keep the address absent (and its missing_column issue) for reviewed
    # polling-place layouts that publish the exact site as coordinates.
    if item.get("id") == "polling_place" and item.get("polling_coordinates") and missing == {"連結表記"}:
        fixed = [r for r in fixed if r["名称"].strip() and _in_japan_bounds(r.get("緯度", ""), r.get("経度", ""))]
        complete = True
    # Earlier inventory formats list datasets without file metadata. Preserve
    # the source's missing-column checks; never copy dataset IDs or dates into file fields.
    if item.get("id") == "open_data_list" and missing and missing <= {
        "ファイル_ID", "ファイル_タイトル", "ファイル_最終更新日"
    }:
        fixed = [r for r in fixed if r.get("データセット_ID", "").strip() and r.get("データセット_タイトル", "").strip()]
        complete = True
    return Result(issues, names, [{n: r.get(n, "") for n in names} | {"_fixes": r["_fixes"]}
                                   for r in fixed] if complete else [])


def _names_publisher(row: dict, found: dict[str, int], header: list[str], publisher: str) -> bool:
    """Whether the row names the publisher, whatever its code column says."""
    if "地方公共団体名" in found:
        column = "地方公共団体名"
    elif header_key(header[found["全国地方公共団体コード"]]) in map(header_key, LEGACY_CODES):
        column = next((n for n, i in found.items() if header[i].strip() in LEGACY_NAMES), "")
    else:
        return False  # 市区町村 beside the current code column is where the facility stands
    prefecture = next((row[n] for n in ("所在地_都道府県", "都道府県") if row.get(n, "").strip()), "")
    return ownership.name_codes(row.get(column, ""), normalize(prefecture)) == {publisher}


def _check_values(item, columns, found, header, fixed, publisher, issues):
    names = [c["name"] for c in columns]
    # The definition's rules for each value (shacl/), on columns the other labels do not already cover
    checked = [c for c in columns if c["name"] in found and "全国地方公共団体コード" not in c["name"]
               and not c["format"].startswith(("日付", "数値"))]
    values = [f for f in shacl.findings(item, checked, fixed) if f.kind != "empty" or f.column not in ("緯度", "経度")]
    counts = Counter((VALUE_LABELS[f.kind], f.column, f.fix is not None) for f in values)
    issues += [Issue(label, column=col, count=n, fixed=fix) for (label, col, fix), n in counts.items()]
    for f in [f for f in values if f.fix is not None]:
        fixed[f.row][f.column] = f.fix
        fixed[f.row]["_fixes"].append("value_format")

    if item.get("id") == "evacuation_space" and CAPACITY in found:
        unknown = [r for r in fixed if r[CAPACITY].strip() == "-"]
        if unknown:
            issues.append(Issue("capacity_unknown", column=CAPACITY, original="-",
                                count=len(unknown), fixed=True))
        for r in unknown:
            r[CAPACITY] = ""
            r["_fixes"].append("capacity_unknown")

    # An identifier column left out of the file; only the publisher's own code can be filled in
    for col in [c for c in item["identifiers"] if c in names and c not in found]:
        fill = col == "全国地方公共団体コード" and bool(publisher)
        issues.append(Issue("missing_code", column=col, fixed=fill))
        for r in fixed if fill else []:
            r[col] = publisher
            r["_fixes"].append("missing_code")

    for col in ("全国地方公共団体コード", "所在地_全国地方公共団体コード"):
        if col not in found:
            continue
        empty = sum(r[col].strip() == "" for r in fixed)
        # The publisher's own code is known; a facility's location code is not
        if empty:
            issues.append(Issue("empty_code", column=col, count=empty,
                                fixed=col == "全国地方公共団体コード"))
        location = col == "所在地_全国地方公共団体コード"
        invalid = Counter()
        for r in fixed:
            old = r[col].strip()
            if not old and location:
                continue
            new = _fix_lg_code(r[col], publisher, location=location,
                               city=r.get("所在地_市区町村", ""), prefecture=r.get("所在地_都道府県", ""))
            wrong = not location and (old in item.get("wrong_codes", ()) or (
                valid_lg_code(old) and publisher and not registry.is_prefecture(publisher)
                and old[2] not in "89"  # An association of municipalities (118788) may manage it
                and publisher not in (old, ownership.ward_city(old))
                and _names_publisher(r, found, header, publisher)))
            if wrong:
                new = publisher
            if wrong or (old and not valid_lg_code(old)):
                invalid[valid_lg_code(new)] += 1
            if new != r[col]:
                r["_fixes"].append("invalid_lg_code" if old else "empty_code")
                r[col] = new
        issues += [Issue("invalid_lg_code", column=col, count=n, fixed=ok) for ok, n in invalid.items()]

    for col in [c for c in item["identifiers"] if c in ("緯度", "経度") and c in found]:
        empty = sum(r[col].strip() == "" for r in fixed)
        if empty:
            issues.append(Issue("empty_code", column=col, count=empty))
    if "緯度" in found and "経度" in found:
        swapped = [r for r in fixed if _swapped(r["緯度"], r["経度"])]
        if swapped:
            issues.append(Issue("latlng_swapped", count=len(swapped), fixed=True))
        for r in swapped:
            r["緯度"], r["経度"] = r["経度"], r["緯度"]
            r["_fixes"].append("latlng_swapped")

    for col in [c["name"] for c in columns if c["format"].startswith("日付") and c["name"] in found]:
        loose = [r for r in fixed if r[col].strip() and not DATE.match(r[col].strip())]
        if loose:
            issues.append(Issue("date_format", column=col, count=len(loose), fixed=True))
        for r in loose:
            new = _fix_date(r[col])
            if new != r[col]:
                r[col] = new
                r["_fixes"].append("date_format")

    for col in [c["name"] for c in columns if c["format"].startswith("数値") and c["name"] in found]:
        commas = [r for r in fixed if GROUPED_NUMBER.fullmatch(r[col].strip())]
        if commas:
            issues.append(Issue("number_format", column=col, count=len(commas), fixed=True))
        for r in commas:
            r[col] = r[col].replace(",", "").strip()
            r["_fixes"].append("number_format")


def stage(found: bool, issues: list[Issue], labels: dict[str, dict]) -> int:
    """0 not published, 1 has issues, 2 as the definition says, 3 with every identifier filled.

    Judged on the file as published, so an issue counts whether Queria fixed it or not.
    stale is shown on the map and does not lower the stage.
    """
    if not found:
        return 0
    kinds = {
        labels[i.label]["requirement"] for i in issues
        if i.label != "stale" and labels[i.label].get("affects_stage", True)
    }
    if kinds - {"共通コード"}:
        return 1
    return 2 if "共通コード" in kinds else 3
