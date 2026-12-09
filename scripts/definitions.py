"""Write items/<item>.columns.csv from the definitions of the 自治体標準オープンデータセット.

    uv run python scripts/definitions.py

Reads デジタル庁「自治体標準オープンデータセット・データ項目定義書」A, B and C (the Excel files in
DEFINITIONS) and writes each item's columns: no, name, requirement (必須・推奨・任意) and format.
Run it when デジタル庁 publishes a new version: change the URLs, run, and look at the diff.
"""

import csv
import io
import sys
import urllib.request
from pathlib import Path

import openpyxl

ROOT = Path(__file__).resolve().parent.parent
BASE = "https://www.digital.go.jp/assets/contents/node/basic_page/field_ref_resources/5345f63e-62aa-4ef5-b979-287b6f343e2a"
DEFINITIONS = {
    "A": f"{BASE}/9ba1a134/20260801_resources_open_data_municipal-standard-open-dataset_table_a.xlsx",
    "B": f"{BASE}/2e47e7a2/20260801_resources_open_data_municipal-standard-open-dataset_table_b.xlsx",
    "C": f"{BASE}/37cd38b5/20250501_resources_open_data_municipal-standard-open-dataset_table_c.xlsx",
}
# The item and the sheet of its columns. A list with metadata has its rows on the second sheet (16-2, 17-2)
SHEETS = {
    "public_facility": ("A", "01.公共施設一覧"),
    "cultural_property": ("A", "02.文化財一覧"),
    "evacuation_space": ("A", "03.指定緊急避難場所一覧"),
    "population": ("A", "04.地域・年齢別人口"),
    "preschool": ("A", "05.子育て施設一覧"),
    "open_data_list": ("A", "06.オープンデータ一覧"),
    "public_wireless_lan": ("A", "07.公衆無線LANアクセスポイント一覧"),
    "aed": ("A", "08.AED設置箇所一覧"),
    "care_service": ("A", "09.介護サービス事業所一覧"),
    "hospital": ("A", "10.医療機関一覧"),
    "tourism": ("A", "11.観光施設一覧"),
    "event": ("A", "12.イベント一覧"),
    "public_toilet": ("A", "13.公衆トイレ一覧"),
    "fire_hydrant": ("A", "14.消防水利施設一覧"),
    "food_business": ("A", "15.食品等営業許可・届出一覧"),
    "school_lunch": ("A", "16-2.学校給食献立情報"),
    "school_district": ("A", "17-2.小中学校通学区域情報"),
    "support_system": ("B", "支援制度情報"),
    "educational_institution": ("C", "24.教育機関一覧"),
    "bicycle_parking": ("C", "26.公営駐輪場一覧"),
    "polling_place": ("C", "27.投票所一覧"),
    "garbage_separation": ("C", "28.ゴミの分別方法一覧"),
}


def requirement(mark: str | None) -> str:
    """◎ 必須、○ 推奨、空白 任意。注のあるもの（注1、必須_個人向け）は条件付き"""
    mark = (mark or "").strip()
    if mark.startswith("◎") or mark == "必須":
        return "必須"
    if mark.startswith(("注", "必須_")):
        return "条件付き"
    return "推奨" if mark in ("○", "〇") else "任意"


def columns(sheet) -> list[dict]:
    """The rows under the header that starts with 項目No; B's sheet has a 分類 column before the name."""
    rows = list(sheet.iter_rows(values_only=True))
    at = next(i for i, r in enumerate(rows) if str(r[0] or "").replace("\n", "").startswith("項目No"))
    header = [str(h or "").replace("\n", "") for h in rows[at]]
    name = header.index("項目名") if "項目名" in header else header.index("項目")
    out = []
    for r in rows[at + 1:]:
        if not isinstance(r[0], int):
            break
        out.append({"no": r[0], "name": str(r[name]).strip(), "requirement": requirement(r[header.index("区分")]),
                    "format": str(r[header.index("形式")] or "").strip()})
    return out


def main() -> None:
    books = {}
    for key, url in DEFINITIONS.items():
        with urllib.request.urlopen(url) as res:
            books[key] = openpyxl.load_workbook(io.BytesIO(res.read()), read_only=True)
    for item, (book, sheet) in SHEETS.items():
        with open(ROOT / f"items/{item}.columns.csv", "w", encoding="utf-8", newline="") as f:
            w = csv.DictWriter(f, ["no", "name", "requirement", "format"], lineterminator="\r\n")
            w.writeheader()
            w.writerows(columns(books[book][sheet]))


if __name__ == "__main__":
    sys.exit(main())
