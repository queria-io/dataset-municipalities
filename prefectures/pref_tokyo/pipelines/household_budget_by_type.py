"""東京都生計分析調査「都民のくらしむき」年報の第7表（世帯類型別の用途別生計支出、全世帯）のダウンロード。

第7表は、1世帯当たり年平均1か月間の生計支出を用途別に、都平均と世帯類型で持つ。
世帯類型の区分は2011年の年報までが「世帯形態別」（共働き世帯・母子世帯・高齢者世帯・普通世帯）、
2012年の年報からが「世帯類型別」（夫婦のみの世帯・夫婦と未婚の子供から成る世帯・一人親と未婚の子供から成る世帯・
その他の4区分と、重なる列として一人親の内訳（母親と20歳未満の子供のみの世帯）・再掲の夫婦共働き世帯）。
両者の4区分は互いに重ならないが、年報の前後で区分が違う。
CSV の形は年間収入階級別の第3表（pipelines/household_budget_by_income.py）と同じで、
1行 = 項目、列 = 階層 × 指標（「2人／実数（円）」「2人／構成比（％）」）。
都平均の対前年増加率の列は無い。年報は年ごとにページがあり、各年の CSV は互いに別の年の値なので、
すべての年報の表を取り込む。

各年報のページは最新年の年報ページのリンクから解決し、CSV は各ページのリンクのうち
ファイル名が 0700.csv で終わるものから決める。表題の行で世帯形態別・世帯類型別の全世帯の表であることを確かめる。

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

_CSV_LINK_RE = re.compile(r'href="([^"]+0700\.csv)"', re.IGNORECASE)
# 「第７表　世帯類型別１世帯当たり年平均１か月間の用途別生計支出　―全世帯―」（2011年までは「世帯形態別」）。
# 年によって「―」の前後と「全世帯」の字間に全角空白が入る
_TITLE_RE = re.compile(r"^第[7７]表\s*世帯(?:形態|類型)別.*用途別生計支出\s*―\s*全\s*世\s*帯\s*―")

_SOURCE_FILENAME = "source.ndjson"
_OUTPUT_FILENAME = "household_budget_by_type.ndjson"


def _is_target(rows: list[list[str]]) -> bool:
    """CSV の末尾に置かれた表題の行が世帯形態別・世帯類型別の全世帯の表であること。"""
    return any(row and _TITLE_RE.match(row[0].strip()) for row in rows)


def download_household_budget_by_type(dest_dir: str) -> None:
    """各年報から第7表を取得し、年 × 世帯類型 × 項目の行を NDJSON に出力する。"""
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
            raise RuntimeError(f"第7表の CSV を1つに決められません: {page_url} {links}")
        url = urljoin(page_url, links[0])
        text = _get(url)
        if not _is_target(csv_rows(text)):
            skipped.append(report_year)
            continue
        parsed = _parse(text, report_year, class_field="household_type")
        for record in parsed:
            del record["growth_rate"]  # 第7表に対前年増加率の列は無い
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
            f"最新年の第7表が世帯類型別の全世帯の表ではありません: {skipped}"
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
        f"  household_budget_by_type: {len(records)} rows"
        f" / {sources[0]['report_year']}-{sources[-1]['report_year']}"
        f" / 対象外の年報 {len(skipped)} 件"
    )
