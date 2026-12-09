"""東京都「東京の労働力」四半期平均の第3表（従業上の地位別就業者数）のダウンロード。

四半期平均の第3表は、就業者数を自営業主・家族従業者・雇用者に分け、雇用者のうち
正規の職員・従業員・非正規の職員・従業員（うちパート・アルバイト）・常雇を持つ。
各四半期のページの表には直近の約10年の四半期（2003年7〜9月期の表は1997年からの
年平均と四半期）が載るので、すべてのページの表を取り込み、どの四半期の表から取った値かを
残す。どの表の値を使うかは dbt 側で決める。

CSV は 1行 = 年平均または四半期（「実数／令和７年４～６月」など）、列 = 男女 × 区分
（「男女計／就業者数／雇用者数（千人）」のように見出しを「／」でつないだ文字列）。
年と四半期は行のラベルから読む。年平均の行は取り込まず、対前年・対前年同期増減数の行は
実数の差なので取り込まない。列の有無と並び、区分の見出しの書き方は表で違うので、
列は見出しで読む。2020年1〜3月期から2023年1〜3月期の表は西暦と四半期の列が無く、
2020年1〜3月期の表は男の見出しで「就業者数／」が省かれている（「男／雇用者数（千人）」）。

各四半期のページは一覧ページから、CSV は各ページのリンクのうちファイル名が 0300.csv で
終わるものから解決し、表題の行で第3表であることを確かめる。

データソース: 東京都の統計
https://www.toukei.metro.tokyo.lg.jp/roudou/rd-index.htm
"""

import csv
import json
import logging
import re
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import urljoin

from pipelines.labour_force import INDEX_URL
from pipelines.labour_force_activity_quarterly import (
    _PAREN_YEAR_RE,
    _SEXES,
    _quarter_of,
)
from pipelines.labour_force_quarterly import _get, _quarter_pages
from pipelines.labour_force_unemployment_rate import _normalize, _year
from shared.fetch import replacing

logger = logging.getLogger("pipelines")

_CSV_LINK_RE = re.compile(r'href="([^"]+0300\.csv)"', re.IGNORECASE)
# 表題の行「第３表　従業上の地位別就業者数」
_TITLE_RE = re.compile(r"^第3表\s*従業上の地位別就業者数$")

_SOURCE_FILENAME = "source.ndjson"
_OUTPUT_FILENAME = "labour_force_status_quarterly.ndjson"


def _title_is_table3(rows: list[list[str]]) -> bool:
    """CSV の末尾に置かれた表題の行が第3表であること。"""
    return any(row and _TITLE_RE.match(_normalize(row[0]).strip()) for row in rows)


def _columns(headers: list[str]) -> tuple[int, list[tuple[str, str]]]:
    """値の列の見出しを (男女, 区分) に分け、最初の値の列の位置と一緒に返す。

    区分は原典の見出しから男女と末尾の「（千人）」を除いたもの。値の列は「男女計／」「男／」
    「女／」で始まる見出しの列で、その前の列は西暦と四半期（無い表もある）。
    """
    first_value = next((i for i, h in enumerate(headers) if "／" in h), None)
    if first_value is None or first_value not in (1, 3):
        raise ValueError(f"ヘッダーを認識できません: {headers}")
    columns = []
    for header in headers[first_value:]:
        sex_label, _, item = header.strip().partition("／")
        if sex_label not in _SEXES or not item.endswith("（千人）"):
            raise ValueError(f"ヘッダーを認識できません: {header}")
        columns.append((_SEXES[sex_label], item.removesuffix("（千人）")))
    return first_value, columns


def _parse(text: str, report_year: int, report_quarter: int) -> list[dict]:
    """第3表の CSV から四半期の実数の行を取り出し、男女 × 四半期 × 区分の行に分ける。

    区分は原典の見出しのまま、値は原典の文字列のまま（「…」は該当なし、
    「-」は該当する者がいない区分、空欄は未公表の四半期）。
    """
    rows = list(csv.reader(text.splitlines()))
    if not rows:
        raise ValueError("空のファイルです")
    headers = [h.strip() for h in rows[0]]
    first_value, columns = _columns(headers)

    records = []
    for row in rows[1:]:
        if not row or not row[0].strip().startswith("実数"):
            continue
        label = row[0].strip()
        quarter = _quarter_of(label)
        if quarter is None:
            continue
        year = _year(label)
        paren = _PAREN_YEAR_RE.search(_normalize(label))
        if paren and int(paren.group(1)) != year:
            raise ValueError(f"和暦と西暦が合いません: {label}")
        if first_value == 3:
            if row[1].strip() != str(year) or _quarter_of(f"{row[2]}月") != quarter:
                raise ValueError(f"ラベルと西暦・四半期の列が合いません: {row[:3]}")
        values = row[first_value:]
        if len(values) != len(columns):
            raise ValueError(f"列の数が見出しと合いません: {label}")
        for (sex, item), value in zip(columns, values, strict=True):
            records.append(
                {
                    "report_year": str(report_year),
                    "report_quarter": str(report_quarter),
                    "year": str(year),
                    "quarter": str(quarter),
                    "sex": sex,
                    "item": item,
                    "value": value.strip(),
                }
            )
    return records


def _csv_url(page_url: str, page_html: str) -> str:
    """ページのリンクから第3表の CSV の URL を1つに決める（同じリンクが重なる年がある）。"""
    links = sorted(set(_CSV_LINK_RE.findall(page_html)))
    if len(links) != 1:
        raise RuntimeError(f"第3表の CSV を1つに決められません: {page_url} {links}")
    return urljoin(page_url, links[0])


def download_labour_force_status_quarterly(dest_dir: str) -> None:
    """各四半期平均のページから第3表を取得し、男女 × 四半期 × 区分の行を NDJSON に出力する。"""
    dest = Path(dest_dir)
    dest.mkdir(parents=True, exist_ok=True)

    pages = _quarter_pages(_get(INDEX_URL))
    if not pages:
        raise RuntimeError(f"四半期平均のページを見つけられません: {INDEX_URL}")

    records = []
    sources = []
    fetched_at = datetime.now(UTC).isoformat()
    for report_year, report_quarter, page_url in pages:
        url = _csv_url(page_url, _get(page_url))
        text = _get(url)
        if not _title_is_table3(list(csv.reader(text.splitlines()))):
            raise RuntimeError(f"{url} は第3表ではありません")
        parsed = _parse(text, report_year, report_quarter)
        if not parsed:
            raise RuntimeError(f"{report_year}年{report_quarter}四半期の表から行を取り出せません: {url}")
        records.extend(parsed)
        sources.append(
            {
                "report_year": str(report_year),
                "report_quarter": str(report_quarter),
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

    first, last = pages[0], pages[-1]
    logger.info(
        f"  labour_force_status_quarterly: {len(records)} rows"
        f" / {first[0]}Q{first[1]}-{last[0]}Q{last[1]}"
    )
