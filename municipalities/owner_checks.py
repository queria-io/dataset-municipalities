"""Protect owner cells in file previews and in the checker's quotations of those cells."""

import re
from collections.abc import Iterable
from io import BytesIO
from urllib.parse import urlsplit

from openpyxl import load_workbook
from openpyxl.utils.cell import column_index_from_string

from municipalities import judge, private_owner

# A preview includes the original headings even when the file could not be aligned.
_HEADING = re.compile(r"(?:所有者(?:[・及び兼/、]+管理者)?|保持者)(?:等|名)?(?:\(.*\))?")


def columns(rows: Iterable[Iterable]) -> dict[int, int]:
    """Zero-based column -> one-based heading row, including duplicate headings."""
    result = {}
    for number, row in enumerate(rows, 1):
        for index, cell in enumerate(row):
            if _HEADING.fullmatch(judge.normalize(str(cell or ""))):
                result.setdefault(index, number)
        if result:
            break
    return result


def sheet_columns(data: bytes, sheets: set[str], limit: int) -> dict[str, dict[int, int]]:
    """The checker reads all sheets, while the preview can represent just one."""
    if not sheets:
        return {}
    book = load_workbook(BytesIO(data), read_only=True, data_only=True)
    try:
        return {name: columns(book[name].iter_rows(max_row=limit, values_only=True))
                for name in sheets if name in book.sheetnames}
    finally:
        book.close()


def hide_cells(owners: dict[int, int], number: int, cells: list[str]) -> list[str]:
    return [private_owner.mask(cell) if cell and i in owners and number > owners[i] else cell
            for i, cell in enumerate(cells)]


def hide_quoted(owners: dict[int, int] | None, address: str, description: str) -> str:
    """The checker quotes up to 30 or 50 characters, sometimes with line breaks.
    Without a matching preview, protect the quoted value regardless of cell position."""
    if owners is not None:
        cell = re.fullmatch(r"([A-Z]{1,3})(\d+)(?::([A-Z]{1,3})(\d+))?", address or "")
        if not cell:
            return description
        start = column_index_from_string(cell[1]) - 1
        end = column_index_from_string(cell[3] or cell[1]) - 1
        if not any(start <= i <= end and int(cell[4] or cell[2]) > header for i, header in owners.items()):
            return description
    return re.sub(r"""(['"])(.*)\1""", lambda m: m[1] + private_owner.mask(m[2]) + m[1], description, flags=re.S)


def hide_published(con) -> None:
    """Only the small cultural property previews and their citations need to pass through Python."""
    headings = {}
    changes = []
    for row_id, code, url, number, cells in con.execute(
        "SELECT rowid, local_government_code, url, row_number, cells FROM original_rows "
        "WHERE item = ? ORDER BY row_number", [private_owner.ITEM]
    ).fetchall():
        owners = headings.setdefault((code, url), {})
        if not owners:
            owners.update({i: number for i in columns([cells])})
        elif (new := hide_cells(owners, number, cells)) != cells:
            changes.append((row_id, new))
    _replace(con, "original_rows", "cells", changes)

    changes = []
    for row_id, code, url, sheet, address, description in con.execute(
        "SELECT rowid, local_government_code, url, sheet, cell_range, description FROM readability_violation "
        "WHERE item = ? AND description IS NOT NULL", [private_owner.ITEM]
    ).fetchall():
        # original_rows has no sheet name. Only a CSV can unambiguously share its column order.
        owners = None
        if not sheet and urlsplit(url or "").path.lower().endswith(".csv"):
            owners = headings.get((code, url)) or None
        new = hide_quoted(owners, address, description)
        if new != description:
            changes.append((row_id, new))
    _replace(con, "readability_violation", "description", changes)


def _replace(con, table, column, changes):
    if changes:
        ids, values = zip(*changes)
        con.execute(f"UPDATE {table} SET {column} = edits.new_value "
                    "FROM (SELECT unnest(?) AS id, unnest(?) AS new_value) AS edits WHERE rowid = edits.id",
                    [ids, values])
