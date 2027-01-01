"""東京都生計分析調査「都民のくらしむき」年報の第19表（世帯主年齢階層別の収入と用途別生計支出、勤労者世帯）のダウンロード。

第19表は、勤労者世帯の1世帯当たり年平均1か月間の収入・生計支出・税と社会保険料・可処分所得・黒字を、
都平均と世帯主の年齢階層で持つ。年齢階層は2011年の年報まで30歳未満から5歳刻みで、2012年の年報から35歳未満に変わる。
CSV の形は年間収入階級別の第3表（pipelines/household_budget_by_income.py）と同じで、
1行 = 項目、列 = 階層 × 指標（「35歳未満／実数（円）」「35歳未満／構成比（％）」）。

階層0の「現物総額」と「黒字」は、続く階層1の項目（「食料」「金融資産純増」など）の親なので、名前の先頭に付ける。
「受取」「支払」（2006年は「収入総額」「支出総額」）は年で名前が違うので、項目の名前に付けない。
2018年までの年報は「現物総額」の行を収入の内訳と支出の内訳の前に1回ずつ、同じ値で2回載せるので、1回にまとめる。

各年報のページは最新年の年報ページのリンクから解決し、CSV は各ページのリンクのうち
ファイル名が 1900.csv で終わるものから決める。表題の行で世帯主年齢階層別の勤労者世帯の表であることを確かめる。

出典: 東京都の統計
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
from pipelines.household_budget_by_income import _annual_pages, _parse
from shared.fetch import replacing

logger = logging.getLogger("pipelines")

_CSV_LINK_RE = re.compile(r'href="([^"]+1900\.csv)"', re.IGNORECASE)
# 「第１９表　世帯主年齢階層別１世帯当たり年平均１か月間の収入と用途別生計支出　―勤労者世帯―」。
# 年によって「―」の前後に全角空白が入る
_TITLE_RE = re.compile(
    r"^第(?:19|１９)表\s*世帯主年齢階層別.*収入と用途別生計支出\s*―\s*勤\s*労\s*者\s*世\s*帯\s*―"
)
_ROOT_ITEMS = frozenset({"現物総額", "黒字"})

_SOURCE_FILENAME = "source.ndjson"
_OUTPUT_FILENAME = "household_budget_workers_by_age.ndjson"


def _is_target(rows: list[list[str]]) -> bool:
    """CSV の末尾に置かれた表題の行が世帯主年齢階層別の勤労者世帯の表であること。"""
    return any(row and _TITLE_RE.match(row[0].strip()) for row in rows)


def _merge_repeated(records: list[dict]) -> list[dict]:
    """同じ階層・項目が同じ値で2回載る行を1回にする。値が違うときはエラーにする。"""
    merged: dict[tuple[str, str], dict] = {}
    for record in records:
        key = (record["age_class"], record["item"])
        if merged.setdefault(key, record) != record:
            raise ValueError(f"同じ項目の値が違います: {merged[key]} {record}")
    return list(merged.values())


def download_household_budget_workers_by_age(dest_dir: str) -> None:
    """各年報から第19表を取得し、年 × 年齢階層 × 項目の行を NDJSON に出力する。"""
    dest = Path(dest_dir)
    dest.mkdir(parents=True, exist_ok=True)

    latest_year, latest_url = _latest_annual_page(_get(INDEX_URL))
    pages = _annual_pages(_get(latest_url))
    if not pages or pages[-1][0] != latest_year:
        raise RuntimeError(f"年報のページを見つけられません: {latest_url}")

    records = []
    sources = []
    retrieved_at = datetime.now(UTC).isoformat()
    for report_year, page_url in pages:
        links = sorted(set(_CSV_LINK_RE.findall(_get(page_url))))
        if len(links) != 1:
            raise RuntimeError(f"第19表の CSV を1つに決められません: {page_url} {links}")
        url = urljoin(page_url, links[0])
        text = _get(url)
        if not _is_target(csv_rows(text)):
            raise RuntimeError(
                f"第19表が世帯主年齢階層別の勤労者世帯の表ではありません: {url}"
            )
        parsed = _merge_repeated(
            _parse(
                text, report_year, class_field="age_class", root_items=_ROOT_ITEMS
            )
        )
        for record in parsed:
            del record["growth_rate"]  # 第19表に対前年増加率の列は無い
        if not parsed:
            raise RuntimeError(f"{report_year}年の表から行を取り出せません: {url}")
        records.extend(parsed)
        sources.append(
            {
                "report_year": str(report_year),
                "url": url,
                "retrieved_at": retrieved_at,
                "row_count": len(parsed),
            }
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
        f"  household_budget_workers_by_age: {len(records)} rows"
        f" / {sources[0]['report_year']}-{sources[-1]['report_year']}"
    )
