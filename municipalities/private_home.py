"""Leave out what identifies a private home named as a place in a published file.

AEDs, evacuation sites and hydrants are sometimes kept at, or located by, someone's home. The row
stays, with its codes and other values; its name, address, coordinates and contact are left empty.
The build of a dataset uses the functions on rows and the builds that read published tables use the
SQL expressions, both from the same patterns.
"""

import re

LABEL = "private_home"
ITEMS = frozenset({"aed", "evacuation_space", "fire_hydrant"})

# Words and place names holding 宅 that are not someone's home. 旧〇〇宅 is a historic building.
_NOT_HOMES = (r"住宅|社宅|在宅|帰宅|居宅|旧[^\s　]*?宅|三宅|安宅|大宅|神宅|宅地|宅老|宅配|宅急|古民家|民家園")
_HOME = (r"個人宅|個人邸|自宅|民家|様宅|"
         r".宅(?:$|[\s　()（）、。「」']|前|裏|横|脇|隣|上|下|付近|周辺|近く|入口|敷地|跡|側|庭|駐車|倉庫|屋上|の|への"
         r"|[東西南北]{1,2}(?:側|広|$|[\s　()（）]))")
_QUOTED = r"'[^']*'"

HIDDEN = "（個人宅のため非表示）"
# The place itself: any of these naming a home empties all of COLUMNS
PLACE = ("名称", "所在地_連結表記", "所在地_町字", "所在地_番地以下", "建物名等(方書)", "設置位置")
COLUMNS = PLACE + (
    "名称_カナ", "名称_英字", "町字ID", "緯度", "経度", "電話番号", "内線番号", "連絡先メールアドレス",
    "連絡先FormURL", "連絡先備考（その他、SNSなど）", "郵便番号", "法人番号", "団体名", "備考",
)


def is_home(value: str) -> bool:
    return bool(re.search(_HOME, re.sub(_NOT_HOMES, "", value)))


def hide(item: str, row: dict) -> dict:
    """The row with the place emptied when it is a private home."""
    if item not in ITEMS:
        return row
    if any(is_home(row.get(column) or "") for column in PLACE):
        emptied = {column: "" for column in COLUMNS if column in row}
        return row | emptied | {"_fixes": [*row.get("_fixes", []), LABEL]}
    if is_home(row.get("備考") or ""):
        return row | {"備考": "", "_fixes": [*row.get("_fixes", []), LABEL]}
    return row


def hide_cells(item: str, cells: list[str]) -> list[str]:
    """A row of the file as it was read, with every cell emptied when one names a private home."""
    if item not in ITEMS or not any(map(is_home, cells)):
        return cells
    return [HIDDEN] + [""] * (len(cells) - 1)


def hide_quoted(item: str, description: str) -> str:
    """A description of a cell, without the value it quotes when that names a private home."""
    return re.sub(_QUOTED, HIDDEN, description) if item in ITEMS and is_home(description) else description


def _sql(value: str) -> str:
    return "'" + value.replace("'", "''") + "'"


def _name(column: str) -> str:
    return '"' + column.replace('"', '""') + '"'


def home_sql(expression: str) -> str:
    """is_home for a SQL expression."""
    cleaned = f"regexp_replace(coalesce({expression}, ''), {_sql(_NOT_HOMES)}, '', 'g')"
    return f"regexp_matches({cleaned}, {_sql(_HOME)})"


def hide_sql(item: str, query: str, columns: list[str]) -> str:
    """hide for the rows of a query with a corrections column."""
    place = [column for column in PLACE if column in columns]
    if item not in ITEMS or not place:
        return query
    at_home = "(" + " OR ".join(home_sql(_name(column)) for column in place) + ")"
    noted = home_sql(_name("備考")) if "備考" in columns else "false"
    replaced = [
        f"CASE WHEN {at_home}{f' OR {noted}' if column == '備考' else ''} THEN '' ELSE {_name(column)} END"
        f" AS {_name(column)}"
        for column in COLUMNS if column in columns
    ]
    if "corrections" in columns:
        replaced.append(
            f"CASE WHEN {at_home} OR {noted} THEN list_append(coalesce(corrections, []), '{LABEL}')"
            " ELSE corrections END AS corrections"
        )
    return f"SELECT * REPLACE ({', '.join(replaced)}) FROM ({query})"


def _items_sql() -> str:
    return "item IN (" + ", ".join(map(_sql, sorted(ITEMS))) + ")"


def hide_cells_sql(query: str) -> str:
    """hide_cells for the rows of checks.original_rows."""
    at_home = home_sql("cell")
    return (
        "SELECT * REPLACE (CASE WHEN "
        f"{_items_sql()} AND len(list_filter(cells, lambda cell: {at_home})) > 0 "
        f"THEN list_concat([{_sql(HIDDEN)}], list_transform(cells[2:], lambda cell: '')) ELSE cells END AS cells) "
        f"FROM ({query})"
    )


def hide_quoted_sql(query: str) -> str:
    """hide_quoted for the rows of checks.readability_violation."""
    return (
        f"SELECT * REPLACE (CASE WHEN {_items_sql()} AND {home_sql('description')} "
        f"THEN regexp_replace(description, {_sql(_QUOTED)}, {_sql(HIDDEN)}, 'g') ELSE description END AS description) "
        f"FROM ({query})"
    )
