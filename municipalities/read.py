"""Download a file and read it into rows of strings, as the publisher wrote them."""

import csv
import io
import urllib.request
from dataclasses import dataclass

from municipalities.catalog import USER_AGENT


@dataclass(frozen=True)
class Table:
    rows: list[list[str]]  # every row of the file, the header among them
    encoding: str  # the text encoding of a CSV; empty for a spreadsheet


def download(url: str) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=120) as r:
        return r.read()


def _decode(data: bytes) -> tuple[str, str]:
    for encoding in ("utf-8-sig", "cp932"):
        try:
            return data.decode(encoding), encoding
        except UnicodeDecodeError:
            pass
    return data.decode("utf-8", errors="replace"), "unknown"


def _cell(value) -> str:
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return "" if value is None else str(value)


def _xls(data: bytes) -> list[list[str]]:
    import xlrd

    sheet = xlrd.open_workbook(file_contents=data).sheet_by_index(0)
    return [[_cell(v) for v in sheet.row_values(i)] for i in range(sheet.nrows)]


def _xlsx(data: bytes) -> list[list[str]]:
    import openpyxl

    sheet = openpyxl.load_workbook(io.BytesIO(data), read_only=True, data_only=True).worksheets[0]
    return [[_cell(v) for v in row] for row in sheet.iter_rows(values_only=True)]


def read(data: bytes, format: str) -> Table:
    if format == "XLS":
        return Table(_xls(data), "")
    if format == "XLSX":
        return Table(_xlsx(data), "")
    text, encoding = _decode(data)
    return Table([row for row in csv.reader(io.StringIO(text))], encoding)
