"""Protect owner cells in file previews and in the checker's quotations of those cells."""

import re
from collections.abc import Iterable
from io import BytesIO

from openpyxl import load_workbook
from openpyxl.utils.cell import column_index_from_string

from municipalities import judge, private_owner

# A preview includes the original headings even when the file could not be aligned.
_HEADING = re.compile(r"(?:文化財|追加情報:)?(?:所有・)?(?:所有者|保持者)(?:(?:[・、/]|及び|兼|又は|または)(?:管理者|保持者|伝承者|管理団体))?"
                      r"(?:等|名)?(?:\(.*\)|※.*)?", re.S)

# One-based heading row -> zero-based owner columns. Tables stacked in one sheet each have a heading
Owners = dict[int, set[int]]


def columns(rows: Iterable[Iterable]) -> Owners:
    result = {}
    for number, row in enumerate(rows, 1):
        found = {i for i, cell in enumerate(row) if cell and _HEADING.fullmatch(judge.normalize(str(cell)))}
        if found:
            result[number] = found
    return result


def sheet_columns(data: bytes, sheets: set[str]) -> dict[str, Owners]:
    """The checker reads all sheets, while the preview represents just one."""
    if not sheets:
        return {}
    book = load_workbook(BytesIO(data), read_only=True, data_only=True)
    try:
        return {name: columns(book[name].iter_rows(values_only=True)) for name in sheets if name in book.sheetnames}
    finally:
        book.close()


def _at(owners: Owners, number: int) -> set[int]:
    """The owner columns of the table a row belongs to: the closest heading above it."""
    return owners[max(above)] if (above := [n for n in owners if n < number]) else set()


def hide_cells(owners: Owners, number: int, cells: list[str]) -> list[str]:
    if number in owners:
        return cells
    hidden = _at(owners, number)
    return [private_owner.mask(cell) if cell and i in hidden else cell for i, cell in enumerate(cells)]


def hide_quoted(owners: Owners, address: str, description: str) -> str:
    """The checker quotes up to 30 or 50 characters, sometimes with line breaks."""
    cell = re.fullmatch(r"([A-Z]{1,3})(\d+)(?::([A-Z]{1,3})(\d+))?", address or "")
    if not cell:
        return description
    start = column_index_from_string(cell[1]) - 1
    end = column_index_from_string(cell[3] or cell[1]) - 1
    first, last = int(cell[2]), int(cell[4] or cell[2])
    hidden = _at(owners, first).union(_at(owners, last), *(found for n, found in owners.items() if first <= n < last))
    if not any(start <= i <= end for i in hidden) or (first == last and first in owners):
        return description
    return re.sub(r"""(['"])(.*?)\1""", lambda m: m[1] + private_owner.mask(m[2]) + m[1], description, flags=re.S)


def hide_published(con) -> None:
    """For city tables published before names were left out. A build of a city covers every sheet;
    here only the previewed sheet's headings are known."""
    headings = {}
    changes = []
    for row_id, code, url, number, cells in con.execute(
        "SELECT rowid, local_government_code, url, row_number, cells FROM original_rows "
        "WHERE item = ? ORDER BY row_number", [private_owner.ITEM]
    ).fetchall():
        owners = headings.setdefault((code, url), {})
        if found := columns([cells]):
            owners[number] = found[1]
        elif (new := hide_cells(owners, number, cells)) != cells:
            changes.append((row_id, new))
    _replace(con, "original_rows", "cells", changes)

    changes = []
    for row_id, code, url, address, description in con.execute(
        "SELECT rowid, local_government_code, url, cell_range, description FROM readability_violation "
        "WHERE item = ? AND description IS NOT NULL", [private_owner.ITEM]
    ).fetchall():
        new = hide_quoted(headings.get((code, url), {}), address, description)
        if new != description:
            changes.append((row_id, new))
    _replace(con, "readability_violation", "description", changes)


def _replace(con, table, column, changes):
    if changes:
        ids, values = zip(*changes)
        con.execute(f"UPDATE {table} SET {column} = edits.new_value "
                    "FROM (SELECT unnest(?) AS id, unnest(?) AS new_value) AS edits WHERE rowid = edits.id",
                    [ids, values])
