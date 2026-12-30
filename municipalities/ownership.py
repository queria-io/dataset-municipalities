"""Verify publisher evidence before choosing a file or filling municipality codes."""

import functools
import re
from collections import defaultdict
from urllib.parse import unquote

from municipalities import judge, registry


SAMPLE = "011002"  # 札幌市, the municipality in the examples of the definition


@functools.cache
def _index():
    by_name = defaultdict(set)
    prefectures = {}
    for row in registry.names():
        code, prefecture, name = row["lg_code"], row["prefecture"], row["name"]
        prefectures[code] = prefecture
        by_name[name].add(code)
        by_name[prefecture + name].add(code)
    return by_name, prefectures


@functools.lru_cache(maxsize=8192)
def name_codes(name: str, prefecture: str = "") -> frozenset[str]:
    """Exact administrative names, including county-qualified towns. Never suffix matching."""
    by_name, prefs = _index()
    name = judge.normalize(name)
    codes = by_name.get(name, set())
    if not codes and "郡" in name:
        county = re.fullmatch(r"(北海道|東京都|京都府|大阪府|.{2,3}県)?[^郡]+郡(.+[町村])", name)
        if county:
            codes = by_name.get((county[1] or "") + county[2], set())
    if len(codes) > 1 and prefecture:
        return frozenset(c for c in codes if prefs[c] == prefecture)
    return frozenset(codes)


@functools.lru_cache(maxsize=4096)
def code_candidates(value: str) -> frozenset[str]:
    """Five digits can mean a missing check digit or a lost initial zero."""
    value = judge.normalize(value).removesuffix(".0")
    if not re.fullmatch("[0-9]{4,6}", value):
        return frozenset()
    candidates = {value.zfill(6)}
    if len(value) <= 5:
        candidates.add(judge.check_digit(value.zfill(5)))
    return frozenset(c for c in candidates if c in _index()[1])


def ward_city(code: str) -> str:
    """The designated city of a ward's code, "" for any other code.

    Cities take the first code of a block from 100 on and their wards the following ones
    (141003 横浜市, 141011 鶴見区). The registry has no wards. Tokyo's 23 are municipalities.
    """
    if not re.fullmatch("[0-9]{2}1[0-9]{3}", code) or code[:2] == "13" or code in _index()[1]:
        return ""
    return max((c for c in _index()[1] if c[:3] == code[:3] and c < code), default="")


def _municipalities(codes: frozenset[str]) -> set[str]:
    """A prefecture in a municipality's column (such as cells shifted by one) names no other municipality."""
    return {c for c in codes if not registry.is_prefecture(c)}


def _file_code(url: str) -> str:
    # CKAN package slugs and the standard file names encode the issuing body.
    name = unquote(url.partition("?")[0].partition("#")[0].rsplit("/", 1)[-1])
    owner = re.match(r"^(?:c)?([0-9]{6})(?:[_-]|[a-zA-Z])", name)
    return owner[1] if owner and owner[1] in _index()[1] else ""


def matches_file(code: str, url: str) -> bool:
    return _file_code(url) in ("", code)


def names_neighbour(code: str, url: str) -> bool:
    """The file is named with the code of another municipality of the same prefecture. A code of
    another prefecture may be the specification's sample (011002) left in the name."""
    owner = _file_code(url)
    return owner not in ("", code) and owner[:2] == code[:2] and not registry.is_prefecture(owner)


def matches_label(code: str, label: str) -> bool:
    # Do not use names occurring inside titles, e.g. 高原町 in 久万高原町.
    leading = re.match(r"^[【\[]([^】\]]+)[】\]]|^([^\s　]+)[\s　]", label.strip())
    name = (leading[1] or leading[2]) if leading else label
    codes = name_codes(name)
    return not codes or code in codes


def select_rows(code: str, rows: list[list[str]], header_at: int, aliases: dict[str, str],
                *, require_match: bool = False) -> list[list[str]]:
    """Keep a single publisher's rows. An empty result signals an unrelated file.

    Use the uncorrected header and cells. Location is secondary evidence only:
    a facility outside the city may still be managed by it.
    """
    if not rows or registry.is_prefecture(code):
        return [] if require_match else rows
    fields = {judge.normalize(h): i for i, h in enumerate(rows[header_at])}
    for old, new in aliases.items():
        if judge.normalize(old) in fields:
            fields.setdefault(new, fields[judge.normalize(old)])
    # A heading with other punctuation or form instructions counts only without an exact one.
    variants = {judge.header_key(h): i for i, h in enumerate(rows[header_at])}
    for old, new in aliases.items():
        if judge.header_key(old) in variants:
            variants.setdefault(judge.header_key(new), variants[judge.header_key(old)])

    def indices(*names):
        found = [fields.get(n, variants.get(judge.header_key(n))) for n in names]
        return [i for i in found if i is not None]

    publishers = indices("地方公共団体名", "情報の管理主体_地方公共団体名")
    identifiers = indices("全国地方公共団体コード", "情報の管理主体_全国地方公共団体コード",
                          "都道府県コード又は市区町村コード", "市区町村コード", "市町村コード", "団体コード")
    legacy = indices("市区町村名", "市町村名", "市町村")
    locations = indices("所在地_市区町村", "学校所在地_市区町村名", "教育機関_学校所在地_市区町村",
                        "施設所在地_市区町村", "市区町村")
    location_ids = indices("所在地_全国地方公共団体コード", "学校所在地_全国地方公共団体コード")
    prefectures = indices("都道府県名", "所在地_都道府県", "学校所在地_都道府県名")
    if not (publishers or identifiers or legacy or locations or location_ids):
        return [] if require_match else rows

    def without_sample(codes):
        """The definition's examples are Sapporo's. Left in a file from outside Hokkaido, they name nobody."""
        return codes if code[:2] == SAMPLE[:2] else codes - {SAMPLE}

    def belongs(row):
        def first(columns):
            return next((row[i].strip() for i in columns if i < len(row) and row[i].strip()), "")

        # The publisher's own code settles the row, even when the name column holds a slip
        # or the place of the facility.
        ids = without_sample(code_candidates(first(identifiers)))
        if ids == {code}:
            return True
        # Five digits that also spell another municipality's code prove neither of them
        ambiguous = len(ids) > 1 and code in ids
        # Prefer the publisher's explicit name even if its published code needs
        # review. Legacy tables use 市区町村名 alongside the old code column.
        pref = first(prefectures)
        names = without_sample(_municipalities(name_codes(first(publishers), pref)))
        if not first(publishers):
            names = _municipalities(name_codes(first(legacy), pref))
        if names and code not in names:
            return False
        if len(names) == 1:
            return True
        if ids and not ambiguous:
            return False
        if names:
            return None
        places = _municipalities(name_codes(first(locations), pref) or code_candidates(first(location_ids)))
        if ambiguous:
            # The place chooses between the candidates. A facility elsewhere may still be managed by either.
            places = places & ids or {c for c in ids if pref and _index()[1][c] == judge.normalize(pref)}
        if places and code not in places:
            return False
        # A town name that other prefectures also have does not say whose row it is
        return True if len(places) == 1 else None

    body = rows[header_at + 1:]
    choices = [belongs(row) for row in body]
    if False not in choices and not require_match:
        return rows
    # When a file names no publisher column and only locates facilities by address,
    # an own-municipality list whose majority sits inside the city can still manage
    # a few facilities outside (e.g. seaside special-needs schools).
    if not (publishers or identifiers or legacy) and not require_match and choices.count(True) > choices.count(False):
        return rows
    # In a mixed table never fill in an unidentifiable row with the target code.
    kept = [row for row, ours in zip(body, choices, strict=True) if ours]
    if kept and len(kept) == len(body):
        return rows
    return rows[:header_at + 1] + kept if kept else []
