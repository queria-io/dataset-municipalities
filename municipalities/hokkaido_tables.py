"""Read selected rows of shared Hokkaido workbooks without inferring a missing address."""

import re
from io import BytesIO
from urllib.parse import urlsplit

from municipalities import catalog, judge, read, site


def care_source(page):
    end, html = site.get(page, html_only=True, same_origin=True)
    links = {url for url, title in site.anchors(end, html)
             if title.startswith("全事業所一覧") and urlsplit(url).path.lower().endswith(".xlsx")
             and site.origin(url) == site.origin(page)}
    if end != page or len(links) != 1 or not re.search(r">CC-BY</a>", html):
        raise ValueError("Check the Hokkaido care directory link and license")
    return catalog.Source("介護保険事業所・老人福祉施設等一覧（北海道）", "全事業所一覧", links.pop(), "XLSX", "", page,
                          "CC-BY", license_origin="page")


def care_table(data, municipality):
    import openpyxl

    # The service area and the operator's name can both mention another municipality.
    header = ["サービス", "申請者名称", "事業所名称", "事業所番号", "事業所所在地", "事業所電話番号", "事業所FAX番号"]
    rows = [header]
    book = openpyxl.load_workbook(BytesIO(data), read_only=True, data_only=True)
    try:
        for sheet in book:
            values = sheet.values
            first = next(values, ())
            if not all(first.count(c) == 1 for c in header):
                raise ValueError(f"Check care directory columns on sheet {sheet.title}")
            columns = [first.index(c) for c in header]
            for row in values:
                location = judge.normalize(str(row[columns[4]] or "")).removeprefix("北海道")
                if location.startswith(municipality):
                    rows.append([str(row[i]) if row[i] is not None else "" for i in columns])
    finally:
        book.close()
    if len(rows) == 1:
        raise ValueError("No matching care service addresses")
    return read.Table(rows, "")


def select(rows, layout):
    # Scope these filters to reviewed layouts. Never ingest car parks, unrelated
    # municipalities or shelter-only records when the identifying columns move.
    if layout == "sorachi_aed":
        positions = [n for n, row in enumerate(rows[:20]) if row.count("市町村名") == 1 and "振興局" in row]
        if len(positions) != 1:
            raise ValueError("Check Sorachi AED header")
        rows = rows[positions[0]:]
        rules = {"市町村名": lambda v: v == "滝川市"}
    elif layout == "eniwa_bicycles":
        rules = {"名称": lambda v: "自転車" in v or "駐輪場" in v}
    elif layout == "nemuro_evacuation":
        rules = dict.fromkeys(("公開可否", "指定緊急避難場所フラグ"), lambda v: v == "○")
    else:
        raise ValueError(f"Unknown Hokkaido layout {layout}")
    header = [judge.normalize(c) for c in rows[0]]
    if any(header.count(c) != 1 for c in rules):
        raise ValueError(f"Check {layout} columns")
    tests = [(header.index(c), test) for c, test in rules.items()]
    body = [r for r in rows[1:] if all(i < len(r) and test(r[i].strip()) for i, test in tests)]
    if not body:
        raise ValueError(f"No matching rows for {layout}")
    return [rows[0], *body]
