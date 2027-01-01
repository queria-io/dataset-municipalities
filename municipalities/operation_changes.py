"""Compare adjacent results for one publisher and one item. Return only aggregate signals."""

import csv
import re
import unicodedata
from collections import Counter
from datetime import date
from decimal import Decimal
from functools import cache

from municipalities import id_history, judge, national_keys, private_home, private_owner, registry

# A statistical symbol is not evidence that a numeric column has become text.
MARKERS = frozenset(("", "-", "−", "―", "‐", "—", "...", "・", "X", "x", "*", "**", "***", "秘匿",
                     "非公表", "非公開", "不詳", "該当なし", "未調査"))
POPULATION = {
    "population": ("調査年月日", "地域名", "地域コード"),
    "town_population": ("reference_date", "area_name", "source_area_code"),
}
GROUPED = re.compile(r"-?[0-9]{1,3}(?:,[0-9]{3})+(?:\.[0-9]+)?")


@cache
def _columns(item_id):
    # registry.items() does not include the column declarations when replaying history.
    with (registry.ROOT / "items" / f"{item_id}.columns.csv").open(encoding="utf-8") as source:
        return list(csv.DictReader(source))


def _value(text, kind):
    text = unicodedata.normalize("NFKC", text).strip()
    if text in MARKERS:
        return text
    if kind == "日付":
        fixed = judge._fix_date(text)
        if judge.DATE.fullmatch(fixed):
            try:
                return date.fromisoformat(fixed)
            except ValueError:
                pass
    if kind in ("数値", "ID"):
        if GROUPED.fullmatch(text):
            text = text.replace(",", "")
        if judge.NUMBER.fullmatch(text):
            return Decimal(text)
    return text


def _profile(item, rows, columns, same_url):
    """Track the observable shape of the standardized table, not the file's storage type."""
    content = Counter()
    typed, incompatible = set(), set()
    latest = None
    by_area = {}
    population = POPULATION.get(item["id"])
    numbers = [name for name, kind in columns.items() if kind == "数値"]
    for row in rows:
        if same_url and item["id"] in private_home.ITEMS:
            row = private_home.hide(item["id"], row)
        elif same_url and item["id"] == private_owner.ITEM:
            row = private_owner.hide(item["id"], row)
        values = {}
        for name, kind in columns.items():
            value = _value(id_history.value(row, name), kind)
            values[name] = value
            if kind in ("日付", "数値") and value not in MARKERS:
                (incompatible if isinstance(value, str) else typed).add(name)
        if same_url:
            # Compare a multiset, preserving duplicate counts but ignoring row order,
            # generated keys, correction labels and presentation-only changes.
            if "緯度" in values and "経度" in values and judge._swapped(str(values["緯度"]), str(values["経度"])):
                values["緯度"], values["経度"] = values["経度"], values["緯度"]
            content[tuple(values.values())] += 1
        if not population:
            continue
        day = values.get(population[0])
        if isinstance(day, date):
            latest = max(latest, day) if latest else day
            name, code = (values.get(col, "") for col in population[1:])
            if name and not judge.MASK.search(name) and not judge.TOTAL_NAMES.match(name):
                key = day, name, code
                # A repeated area in the same period cannot be matched one-to-one.
                by_area[key] = None if key in by_area else tuple(values[n] for n in numbers)
    return content, typed, incompatible, latest, by_area


def _changed_areas(old, new):
    comparable = changed = 0
    for key in old.keys() & new.keys():
        if old[key] is None or new[key] is None:
            continue
        pairs = [(a, b) for a, b in zip(old[key], new[key], strict=True)
                 if isinstance(a, Decimal) and isinstance(b, Decimal)]
        if pairs:
            comparable += 1
            changed += any(a != b for a, b in pairs)
    return {"OP-21": changed} if comparable else {}


def check(item: dict, before: list[dict], after: list[dict], *, after_url=None) -> dict[str, int]:
    """Absent keys mean unassessed. A signal alone does not establish a publisher error."""
    if not before or ("ods_no" not in item and item["id"] != "town_population"):
        return {}
    # Never attribute a change to a publisher if the stored provenance disagrees.
    publishers = {key.split(":", 1)[0] for rows in (before, after) for row in rows
                  if ":" in (key := id_history.value(row, "national_key"))}
    if len(publishers) > 1:
        return {}
    old_urls = {id_history.source_url(row) for row in before}
    new_urls = {id_history.source_url(row, after_url) for row in after}
    if not after:
        return {"OP-08": 1}
    if not id_history.same_series(old_urls, new_urls):
        # A return to an older dated file is evidence of a rollback, not a
        # correction to the current version. Unrelated sources are incomparable.
        return {"OP-17": 1} if id_history.same_series(new_urls, old_urls) else {}

    checks = {"OP-08": int(len(after) < len(before))}
    same_url = old_urls == new_urls
    if not same_url:
        checks["OP-17"] = 0
    ids = national_keys.id_fields(item)
    declarations = item.get("columns") or _columns(item["id"])
    columns = {}
    removed = False
    for col in declarations:
        name = col["name"]
        # Publisher codes may be backfilled by the importer. OP-05 checks them
        # separately, and the caller already groups rows by publishing body.
        if name in ("全国地方公共団体コード", "local_government_code") or name not in before[0]:
            continue
        if name not in after[0]:
            removed = True
            continue
        kind = col.get("format", "")[:2]
        if name in ("緯度", "経度"):
            kind = "数値"
        elif (name in ids or name == "source_area_code") and kind != "日付":
            kind = "ID"
        columns[name] = kind
    if removed:
        checks["OP-10"] = 1
    if not columns:
        return checks
    old_content, old_typed, old_invalid, old_day, old_areas = _profile(item, before, columns, same_url)
    new_content, _, new_invalid, new_day, new_areas = _profile(item, after, columns, same_url)
    # Only declare a type transition for a previously parseable, populated column.
    checks["OP-10"] = int(removed or bool((old_typed - old_invalid) & new_invalid))
    if same_url and not removed:
        checks["OP-20"] = int(old_content != new_content)
    if old_day and new_day:
        checks["OP-17"] = int(new_day < old_day)
        if new_day >= old_day:
            checks.update(_changed_areas(old_areas, new_areas))
    return checks
