"""東京都生計分析調査「都民のくらしむき」年報の生計支出7分位階層別の表（用途別生計支出、全世帯）のダウンロード。

1世帯当たり年平均1か月間の生計支出を用途別に、都平均と生計支出の7分位階層（第1階層〜第7階層）で持つ。
全世帯を生計支出の少ない方から順に並べて7等分したもので、第1階層が最も少ない。
表の番号は年で違い、2012年の年報からは第2表、2006〜2011年の年報では第3表
（2011年までの第2表は月別の主な支出、2012年からの第3表は年間収入階級別）。
CSV の形は年間収入階級別の第3表（pipelines/household_budget_by_income.py）と同じで、
1行 = 項目、列 = 階層 × 指標（「第1階層／実数（円）」「第1階層／構成比（％）」、
都平均だけ「都平均／対前年増加率（％）」も持つ）。
年報は年ごとにページがあり、各年の CSV は互いに別の年の値なので、すべての年報の表を取り込む。

各年報のページは最新年の年報ページのリンクから解決し、CSV は各ページのリンクのうち
ファイル名が 0200.csv か 0300.csv で終わるものを開いて、表題の行が
生計支出7分位階層別の全世帯の表である1つに決める。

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

_CSV_LINK_RE = re.compile(r'href="([^"]+0[23]00\.csv)"', re.IGNORECASE)
# 「第２表　生計支出７分位階層別１世帯当たり年平均１か月間の用途別生計支出　―全世帯―」。
# 年によって「―」の前後と「全世帯」の字間に全角空白が入る
_TITLE_RE = re.compile(
    r"^第[23２３]表\s*生計支出[7７]分位階層別.*用途別生計支出\s*―\s*全\s*世\s*帯\s*―"
)

_SOURCE_FILENAME = "source.ndjson"
_OUTPUT_FILENAME = "household_budget_by_expenditure_septile.ndjson"


def _is_target(text: str) -> bool:
    """CSV の末尾に置かれた表題の行が生計支出7分位階層別の全世帯の表であること。"""
    return any(
        row and _TITLE_RE.match(row[0].strip()) for row in csv_rows(text)
    )


def download_household_budget_by_expenditure_septile(dest_dir: str) -> None:
    """各年報から対象の表を取得し、年 × 7分位階層 × 項目の行を NDJSON に出力する。"""
    dest = Path(dest_dir)
    dest.mkdir(parents=True, exist_ok=True)

    latest_year, latest_url = _latest_annual_page(_get(INDEX_URL))
    pages = _annual_pages(_get(latest_url))
    if not pages or pages[-1][0] != latest_year:
        raise RuntimeError(f"年報のページを見つけられません: {latest_url}")

    records = []
    sources = []
    fetched_at = datetime.now(UTC).isoformat()
    for report_year, page_url in pages:
        links = sorted(set(_CSV_LINK_RE.findall(_get(page_url))))
        texts = {url: _get(url) for url in (urljoin(page_url, link) for link in links)}
        targets = [url for url, text in texts.items() if _is_target(text)]
        if len(targets) != 1:
            raise RuntimeError(
                f"生計支出7分位階層別の CSV を1つに決められません: {page_url} {targets}"
            )
        url = targets[0]
        parsed = _parse(texts[url], report_year, class_field="expenditure_septile")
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

    with replacing(dest / _OUTPUT_FILENAME) as partial:
        with partial.open("w", encoding="utf-8") as f:
            for record in records:
                f.write(json.dumps(record, ensure_ascii=False) + "\n")

    with replacing(dest / _SOURCE_FILENAME) as partial:
        with partial.open("w", encoding="utf-8") as f:
            for entry in sources:
                f.write(json.dumps(entry, ensure_ascii=False) + "\n")

    logger.info(
        f"  household_budget_by_expenditure_septile: {len(records)} rows"
        f" / {sources[0]['report_year']}-{sources[-1]['report_year']}"
    )
