"""東京都生計分析調査「都民のくらしむき」年報の第3表（年間収入階級別の用途別生計支出、全世帯）のダウンロード。

第3表は、1世帯当たり年平均1か月間の生計支出を用途別に、都平均と年間収入の5階級
（400万円未満から1000万円以上まで）で持つ。年間収入階級別の全世帯の表は2012年の年報からで、
それ以前の年報の第3表は生計支出7分位階層別なので取り込まない。

CSV は 1行 = 項目、列 = 階級 × 指標（「400万円未満／実数（円）」「400万円未満／構成比（％）」、
都平均だけ「都平均／対前年増加率（％）」も持つ）。項目は階層の列（階層・大分類・中分類・小分類）で
親子が決まるので、上位の項目の名前を「／」でつないで項目の名前にする。
年報は年ごとにページがあり、各年の CSV は互いに別の年の値なので、すべての年報の表を取り込む。

各年報のページは最新年の年報ページのリンクから解決し、CSV は各ページのリンクのうち
ファイル名が 0300.csv で終わるものから決める。表題の行で年間収入階級別の全世帯の表であることを確かめる。

データソース: 東京都の統計
https://www.toukei.metro.tokyo.lg.jp/seikei/sb-index.htm
"""

import json
import logging
import re
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import urljoin

from municipalities.read import csv_rows
from pipelines.household_budget import INDEX_URL, _get, _latest_annual_page
from shared.fetch import replacing

logger = logging.getLogger("pipelines")

_PAGE_LINK_RE = re.compile(r'href="(/seikei/(\d{4})/sb\d{2}q00000\.htm)"')
_CSV_LINK_RE = re.compile(r'href="([^"]+0300\.csv)"', re.IGNORECASE)
# 「第３表　年間収入階級別１世帯当たり年平均１か月間の用途別生計支出　―　全世帯　―」。
# 年によって「―」の前後に全角空白が入る
_TITLE_RE = re.compile(
    r"^第[3３]表\s*年間収入階級別.*用途別生計支出\s*―\s*全\s*世\s*帯\s*―"
)
# 「400万円未満／実数（円）」「都平均／対前年増加率（％）」
_VALUE_HEADER_RE = re.compile(r"^(.+?)／(実数|構成比|対前年増加率)（([^（）]+)）$")
_MEASURES = {"実数": "value", "構成比": "share", "対前年増加率": "growth_rate"}
# 項目名の末尾の単位「（万円）」と脚注「1)」
# 括弧と脚注の数字は年によって全角と半角が混ざる
_NAME_UNIT_RE = re.compile(r"[（(]([^（）()]+)[）)]$")
_FOOTNOTE_RE = re.compile(r"[\s\u3000]*[0-9０-９]+[)）]$")
# 項目名に単位が無い項目の単位。ほかは実数の見出しの単位（円）
_UNITS = {
    "世帯数分布": "万分比",
    "調査世帯数": "世帯",
    "世帯人員": "人",
    "有業人員": "人",
    "世帯主平均年齢": "歳",
}
_FIXED_COLUMNS = 6  # 項目, 階層, 大分類, 中分類, 小分類, 項目名
_NAME_COLUMN = 5

_SOURCE_FILENAME = "source.ndjson"
_OUTPUT_FILENAME = "household_budget_by_income.ndjson"


def _annual_pages(page_html: str) -> list[tuple[int, str]]:
    """年報のページのリンクを (年, URL) の昇順で取り出す。"""
    pages = {
        int(year): urljoin(INDEX_URL, path)
        for path, year in _PAGE_LINK_RE.findall(page_html)
    }
    return sorted(pages.items())


def _title(rows: list[list[str]]) -> str | None:
    """CSV の末尾に置かれた表題の行を取り出す。"""
    for row in rows:
        if row and row[0].strip().startswith(("第3表", "第３表")):
            return row[0].strip()
    return None


def _is_target(rows: list[list[str]]) -> bool:
    title = _title(rows)
    return title is not None and _TITLE_RE.match(title) is not None


def _item_name(raw: str) -> tuple[str, str | None]:
    """項目名から脚注を除き、末尾の単位（万円など）があれば分ける。"""
    name = _FOOTNOTE_RE.sub("", raw.strip())
    matched = _NAME_UNIT_RE.search(name)
    if matched and matched.group(1) in {"万円"}:
        return name[: matched.start()], matched.group(1)
    return name, None


def _parse(
    text: str,
    report_year: int,
    class_field: str = "income_class",
    root_items: frozenset[str] = frozenset(),
) -> list[dict]:
    """第3表（と同じ形の表）の CSV を、階級 × 項目の行に分ける。階級の名前は class_field に入れる。

    項目は上位の項目の名前を「／」でつないだもの、値は原典の文字列のまま
    （「-」は該当なし、空欄は原典に無い列）。
    階層0の項目は親にしないが、root_items に渡した名前だけは続く項目の親にする。
    """
    rows = csv_rows(text)
    if not rows:
        raise ValueError("空のファイルです")
    headers = [h.strip() for h in rows[0]]
    if len(headers) <= _FIXED_COLUMNS or headers[_NAME_COLUMN] != "項目名":
        raise ValueError(f"ヘッダーを認識できません: {headers[:7]}")

    columns: dict[str, dict[str, int]] = {}
    for index, header in enumerate(headers[_FIXED_COLUMNS:], start=_FIXED_COLUMNS):
        if not header:
            continue
        matched = _VALUE_HEADER_RE.match(header)
        if not matched:
            raise ValueError(f"ヘッダーを認識できません: {header}")
        columns.setdefault(matched.group(1), {})[_MEASURES[matched.group(2)]] = index
    if "都平均" not in columns or len(columns) < 2:
        raise ValueError(f"階級を認識できません: {headers}")
    if any("value" not in measures for measures in columns.values()):
        raise ValueError(f"実数の列がない階級があります: {headers}")

    last_column = max(i for measures in columns.values() for i in measures.values())
    records = []
    parents: dict[int, str] = {}  # 階層 → 直近の項目の名前
    for row in rows[1:]:
        if not row or not row[0].strip().isdigit():
            continue
        if len(row) <= last_column:
            raise ValueError(f"列の数が見出しと合いません: {row[:6]}")
        level = int(row[1])
        name, name_unit = _item_name(row[_NAME_COLUMN])
        # 階層0は世帯数・平均年間収入などの属性で、支出の項目の親にならない
        upper = [parent for depth, parent in sorted(parents.items()) if depth < level]
        item = "／".join([*upper[-1:], name]) if upper else name
        if level == 0:
            parents.pop(0, None)
        if level > 0 or name in root_items:
            parents[level] = item
            for deeper in [d for d in parents if d > level]:
                del parents[deeper]
        unit = name_unit or _UNITS.get(name) or "円"
        for income_class, measures in columns.items():
            records.append(
                {
                    "report_year": str(report_year),
                    class_field: income_class,
                    "item": item,
                    "unit": unit,
                    "value": row[measures["value"]].strip(),
                    "share": row[measures["share"]].strip()
                    if "share" in measures
                    else "",
                    "growth_rate": (
                        row[measures["growth_rate"]].strip()
                        if "growth_rate" in measures
                        else ""
                    ),
                }
            )
    return records


def download_household_budget_by_income(dest_dir: str) -> None:
    """各年報から第3表を取得し、年 × 階級 × 項目の行を NDJSON に出力する。"""
    dest = Path(dest_dir)
    dest.mkdir(parents=True, exist_ok=True)

    latest_year, latest_url = _latest_annual_page(_get(INDEX_URL))
    pages = _annual_pages(_get(latest_url))
    if not pages or pages[-1][0] != latest_year:
        raise RuntimeError(f"年報のページを見つけられません: {latest_url}")

    records = []
    sources = []
    skipped = []
    fetched_at = datetime.now(UTC).isoformat()
    for report_year, page_url in pages:
        links = sorted(set(_CSV_LINK_RE.findall(_get(page_url))))
        if len(links) != 1:
            raise RuntimeError(f"第3表の CSV を1つに決められません: {page_url} {links}")
        url = urljoin(page_url, links[0])
        text = _get(url)
        if not _is_target(csv_rows(text)):
            skipped.append(report_year)
            continue
        parsed = _parse(text, report_year)
        if not parsed:
            raise RuntimeError(f"{report_year}年の表から行を取り出せません: {url}")
        records.extend(parsed)
        sources.append(
            {
                "report_year": str(report_year),
                "url": url,
                "fetched_at": fetched_at,
                "row_count": len(parsed),
            }
        )
    if latest_year in skipped or not records:
        raise RuntimeError(
            f"最新年の第3表が年間収入階級別の全世帯の表ではありません: {skipped}"
        )

    with replacing(dest / _OUTPUT_FILENAME) as partial:
        with partial.open("w", encoding="utf-8") as f:
            for record in records:
                f.write(json.dumps(record, ensure_ascii=False) + "\n")

    with replacing(dest / _SOURCE_FILENAME) as partial:
        with partial.open("w", encoding="utf-8") as f:
            for entry in sources:
                f.write(json.dumps(entry, ensure_ascii=False) + "\n")

    logger.info(
        f"  household_budget_by_income: {len(records)} rows"
        f" / {sources[0]['report_year']}-{sources[-1]['report_year']}"
        f" / 対象外の年報 {len(skipped)} 件"
    )
