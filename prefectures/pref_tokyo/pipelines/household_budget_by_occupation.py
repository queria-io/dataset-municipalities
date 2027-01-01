"""東京都生計分析調査「都民のくらしむき」年報の第9表（職能形態別の用途別生計支出、全世帯）のダウンロード。

第9表は、1世帯当たり年平均1か月間の生計支出を用途別に、都平均と世帯主の職能形態（経営職・管理職・専門職・事務職・
技術職・商工職・技能・労務職・その他）で持つ。2019年の年報から、勤労者世帯のうち正規の職員・従業員の再掲の階層が加わる。
CSV の形は年間収入階級別の第3表（pipelines/household_budget_by_income.py）と同じで、
1行 = 項目、列 = 階層 × 指標（「経営職／実数（円）」「経営職／構成比（％）」）。
都平均の対前年増加率の列は無い。年報は年ごとにページがあり、各年の CSV は互いに別の年の値なので、
すべての年報の表を取り込む。

各年報のページは最新年の年報ページのリンクから解決し、CSV は各ページのリンクのうち
ファイル名が 0900.csv で終わるものから決める。表題の行で職能形態別の全世帯の表であることを確かめる。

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
from pipelines.household_budget_by_income import _annual_pages, _parse
from shared.fetch import replacing

logger = logging.getLogger("pipelines")

_CSV_LINK_RE = re.compile(r'href="([^"]+0900\.csv)"', re.IGNORECASE)
# 「第９表　職能形態別１世帯当たり年平均１か月間の用途別生計支出　―全世帯―」。
# 年によって「―」の前後と「全世帯」の字間に全角空白が入る
_TITLE_RE = re.compile(r"^第[9９]表\s*職能形態別.*用途別生計支出\s*―\s*全\s*世\s*帯\s*―")

_SOURCE_FILENAME = "source.ndjson"
_OUTPUT_FILENAME = "household_budget_by_occupation.ndjson"


def _is_target(rows: list[list[str]]) -> bool:
    """CSV の末尾に置かれた表題の行が職能形態別の全世帯の表であること。"""
    return any(row and _TITLE_RE.match(row[0].strip()) for row in rows)


def download_household_budget_by_occupation(dest_dir: str) -> None:
    """各年報から第9表を取得し、年 × 職能形態 × 項目の行を NDJSON に出力する。"""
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
            raise RuntimeError(f"第9表の CSV を1つに決められません: {page_url} {links}")
        url = urljoin(page_url, links[0])
        text = _get(url)
        if not _is_target(csv_rows(text)):
            skipped.append(report_year)
            continue
        parsed = _parse(text, report_year, class_field="occupation_class")
        for record in parsed:
            del record["growth_rate"]  # 第9表に対前年増加率の列は無い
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
            f"最新年の第9表が職能形態別の全世帯の表ではありません: {skipped}"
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
        f"  household_budget_by_occupation: {len(records)} rows"
        f" / {sources[0]['report_year']}-{sources[-1]['report_year']}"
        f" / 対象外の年報 {len(skipped)} 件"
    )
