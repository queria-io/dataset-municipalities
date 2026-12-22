"""Replace the names of people in the places a published file gives.

An AED is sometimes kept at someone's home, and a hydrant is often located by the house beside it
(見本宅南側). The name is replaced by 個人宅 and the rest of the place, with its address and
coordinates, stays. The build of a dataset uses the functions on rows and the builds that read
published tables use the SQL expressions, both from the same patterns.
"""

import re

LABEL = "private_home"
ITEMS = frozenset({"aed", "evacuation_space", "fire_hydrant"})
HOME = "個人宅"

# 宅 in words and place names that are not someone's home, or that name no one, is set aside as KEPT.
# 旧〇〇宅 is a historic building.
KEPT = "\ue000"
_BREAK = r"\s　()（）「」『』［］\[\]【】、。，．,./／・:：;；\-－−ー~〜0-9０-９'" + KEPT
_STEPS = (
    (rf"(旧[^{_BREAK}]*?|個人|自|住|社|在|帰|居|三|安|大|神)宅", rf"\1{KEPT}"),
    (r"([A-Za-zＡ-Ｚａ-ｚ](?:様|氏|さん)?)宅", rf"\1{KEPT}"),
    (r"宅(地(?:[^先]|$)|老|配|急)", rf"{KEPT}\1"),
    # A family name apart from the given name (見本　太郎宅) goes with it. An initial (Y宅) names no one.
    (rf"(^|[{_BREAK}A-Za-zＡ-Ｚａ-ｚ])(?:[一-龥々]{{1,3}}[ 　])?[^{_BREAK}A-Za-zＡ-Ｚａ-ｚ]+[ 　]?宅"
     r"($|[\s　()（）「」、。・／/0-9０-９\-－']|前|手前|裏|奥|横|脇|隣|向|先|角|上|下|内|付近|周辺|近く|入口|敷地|跡|側|庭|畑|地先|ガレージ|駐車|倉庫|車庫"
     r"|屋上|の|へ|より|から|と|[東西南北]{1,2}(?:側|角|広|隣|隅|方|道|へ|約|の|$|[\s　()（）、0-9０-９]))",
     rf"\1{HOME}\2"),
    (KEPT, "宅"),
)
# An AED at someone's home may give the person's name as the place's name
_AT_HOME = r"(?:個人宅|個人邸|自宅)(?:$|[前内の玄　])"
_IS_HOME = r"個人宅|個人邸|自宅"
NAMES = ("名称_カナ", "名称_英字")
COLUMNS = ("名称", "所在地_連結表記", "所在地_町字", "所在地_番地以下", "建物名等(方書)", "設置位置", "備考")


def redact(value: str) -> str:
    """The text with the names of the people whose homes it mentions replaced."""
    for pattern, replacement in _STEPS:
        value = re.sub(pattern, replacement, value)
    return value


def hide(item: str, row: dict) -> dict:
    """The row of a table without the names of people."""
    if item not in ITEMS:
        return row
    new = row | {column: redact(row[column]) for column in COLUMNS if row.get(column)}
    if re.search(_AT_HOME, new.get("設置位置") or "") and not re.search(_IS_HOME, new.get("名称") or ""):
        new["名称"] = HOME
    if new.get("名称") != row.get("名称"):
        new |= {column: "" for column in NAMES if column in row}
    return row if new == row else new | {"_fixes": [*row.get("_fixes", []), LABEL]}


def hide_cells(item: str, cells: list[str]) -> list[str]:
    """A row of the file as it was read, without the names of people. Which cell holds the name of the
    owner of an AED is not known, so the other cells of a row at a home are emptied."""
    if item not in ITEMS:
        return cells
    new = [redact(cell) for cell in cells]
    if item == "aed" and any(re.search(_AT_HOME, cell) for cell in new):
        return [HOME] + [""] * (len(cells) - 1)
    return new


def _sql(value: str) -> str:
    return "'" + value.replace("'", "''") + "'"


def _name(column: str) -> str:
    return '"' + column.replace('"', '""') + '"'


def redact_sql(expression: str) -> str:
    """redact for a SQL expression."""
    for pattern, replacement in _STEPS:
        expression = f"regexp_replace({expression}, {_sql(pattern)}, {_sql(replacement)}, 'g')"
    return expression


def hide_sql(item: str, query: str, columns: list[str]) -> str:
    """hide for the rows of a query with a corrections column."""
    present = [column for column in COLUMNS if column in columns]
    if item not in ITEMS or not present:
        return query
    new = {column: redact_sql(_name(column)) for column in present}
    if {"名称", "設置位置"} <= new.keys():
        new["名称"] = (
            f"CASE WHEN regexp_matches({new['設置位置']}, '{_AT_HOME}')"
            f" AND NOT coalesce(regexp_matches({new['名称']}, '{_IS_HOME}'), false)"
            f" THEN '{HOME}' ELSE {new['名称']} END"
        )
    changed = " OR ".join(f"{_name(column)} IS DISTINCT FROM {value}" for column, value in new.items())
    if "名称" in new:
        renamed = f"{_name('名称')} IS DISTINCT FROM {new['名称']}"
        new |= {column: f"CASE WHEN {renamed} THEN '' ELSE {_name(column)} END"
                for column in NAMES if column in columns}
    if "corrections" in columns:
        new["corrections"] = (f"CASE WHEN {changed} THEN list_append(coalesce(corrections, []), '{LABEL}')"
                              " ELSE corrections END")
    replaced = ", ".join(f"{value} AS {_name(column)}" for column, value in new.items())
    return f"SELECT * REPLACE ({replaced}) FROM ({query})"


def _items_sql() -> str:
    return "item IN (" + ", ".join(map(_sql, sorted(ITEMS))) + ")"


def hide_cells_sql(query: str) -> str:
    """hide_cells for the rows of checks.original_rows."""
    new = f"list_transform(cells, lambda cell: {redact_sql('cell')})"
    at_home = f"len(list_filter({new}, lambda cell: regexp_matches(cell, '{_AT_HOME}'))) > 0"
    return (
        f"SELECT * REPLACE (CASE WHEN NOT ({_items_sql()}) THEN cells WHEN item = 'aed' AND {at_home} "
        f"THEN list_concat(['{HOME}'], list_transform(cells[2:], lambda cell: '')) ELSE {new} END AS cells) "
        f"FROM ({query})"
    )


def hide_quoted(item: str, description: str) -> str:
    """The description of a cell, which may quote its value."""
    return redact(description) if item in ITEMS else description


def hide_quoted_sql(query: str) -> str:
    """hide_quoted for the rows of checks.readability_violation."""
    return (
        f"SELECT * REPLACE (CASE WHEN {_items_sql()} THEN {redact_sql('description')} ELSE description END"
        f" AS description) FROM ({query})"
    )
