"""Read simple tables explicitly selected by their full header, including repeated sections."""

from html.parser import HTMLParser


class _Tables(HTMLParser):
    def __init__(self, header: list[str]):
        super().__init__()
        self.header = header
        self.rows = [header]
        self.table: list[list[str]] | None = None
        self.row: list[str] | None = None
        self.cell: list[str] | None = None
        self.merged = False

    def handle_starttag(self, tag, attrs):
        if tag == "table":
            if self.table is not None:
                raise ValueError("Nested HTML tables are not supported")
            self.table = []
            self.merged = False
        elif self.table is not None and tag == "tr":
            if self.row is not None:
                raise ValueError("Unclosed HTML row")
            self.row = []
        elif self.row is not None and tag in ("th", "td"):
            if self.cell is not None:
                raise ValueError("Unclosed HTML cell")
            self.cell = []
            if any(k in ("rowspan", "colspan") and v != "1" for k, v in attrs):
                self.merged = True
        elif self.cell is not None and tag == "br":
            self.cell.append(" ")

    def handle_data(self, data):
        if self.cell is not None:
            self.cell.append(data)

    def handle_endtag(self, tag):
        if self.table is None:
            return
        if tag in ("th", "td") and self.cell is not None:
            self.row.append(" ".join("".join(self.cell).split()))
            self.cell = None
        elif tag == "tr" and self.row is not None:
            if self.cell is not None:
                raise ValueError("Unclosed HTML cell")
            self.table.append(self.row)
            self.row = None
        elif tag == "table":
            if self.row is not None:
                raise ValueError("Unclosed HTML row")
            if self.table and self.table[0] == self.header:
                if self.merged or any(len(r) != len(self.header) for r in self.table):
                    raise ValueError("Expected a rectangular HTML table without merged cells")
                self.rows.extend(self.table[1:])
            elif self.table and len(set(self.header).intersection(self.table[0])) >= 2:
                # A changed section among otherwise matching tables must not silently disappear.
                raise ValueError("Partial HTML header match")
            self.table = None


def rows(page: str, header: list[str]) -> list[list[str]]:
    if not header:
        raise ValueError("A configured HTML header is required")
    parser = _Tables(header)
    parser.feed(page)
    parser.close()
    if parser.table is not None or len(parser.rows) == 1:
        raise ValueError("Incomplete HTML page or no data rows matching the configured header")
    return parser.rows
