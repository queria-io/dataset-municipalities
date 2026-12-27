"""東京都「住民基本台帳による東京都の世帯と人口（町丁別・年齢別）」の第5表（各年1月1日現在）のダウンロード。

第5表「区市町村、町丁別の世帯数及び男女別人口」の全都1ファイルの CSV を、1995年分から
最新年分まで取り込む。年報の一覧ページから各年のページをたどり、第5表の CSV の URL を
解決する。CSV へのリンクは、1995〜2000年分は年のページに直接あり、2001年分以降は
第5表の一覧ページにある（全都の CSV が先頭のリンク）。

公開済みの年にも訂正が入りうるため、直近 REFRESH_YEARS 年分は毎回取得し直し、
それより古い年は取得済みのファイルを使う。

ここでは表末尾の注記行の除去と列の標準キーへの割り当てまでを行い、型変換は dbt 側で行う。

データソース: 東京都の統計（東京都総務局統計部）
https://www.toukei.metro.tokyo.lg.jp/juukiy/jy-index.htm
"""

import json
import logging
import re
import time
from datetime import UTC, datetime
from html import unescape
from pathlib import Path
from urllib.parse import urljoin
from urllib.request import Request, urlopen

from municipalities.read import csv_rows

logger = logging.getLogger("pipelines")

USER_AGENT = "dataset-metro-tokyo"

INDEX_URL = "https://www.toukei.metro.tokyo.lg.jp/juukiy/jy-index.htm"

# 毎回取得し直す直近の年数
REFRESH_YEARS = 3

# 同一ホストへの連続リクエストの間隔（秒）
REQUEST_INTERVAL = 0.3

# 一覧ページの年のページへのリンク（/juukiy/<西暦4桁>/...htm）
_YEAR_PAGE_RE = re.compile(r'href="(/juukiy/(\d{4})/[^"/]+\.htm)"')

# 年のページで第5表を指すリンク。表番号だけが入ったセルの後ろにある最初のリンク
# （本文の注記にも「第5表」が出てくるので、セルの中身が表番号だけのものに限る）
_TABLE5_RE = re.compile(r">\s*第5表\s*<.*?href=\"([^\"]+\.(?:csv|htm))\"", re.S)

_CSV_LINK_RE = re.compile(r'href="([^"]+\.csv)"')

# 列の並び -> 標準キー。列名は年によって揺れる（1995〜2003年分は町丁の列も「地域」）ので
# 並びで割り当て、_EXPECTED_HEADERS で並びが変わっていないことを確かめる
_POSITION_KEYS = [
    "city_code",
    "city_and_county",
    "area_level",
    "street_address",
    "household_total",
    "population_total",
    "population_male",
    "population_female",
]

# 各列の見出しが含むべき語（括弧と単位を除いた見出しで照合する）
_EXPECTED_HEADERS = ["地域コード", "地域", "階層", "地域", "世帯数", "総数", "男", "女"]

_KEYS = [
    "year",
    "row_order",
    "city_code",
    "city_and_county",
    "area_level",
    "street_address",
    "household_total",
    "population_total",
    "population_male",
    "population_female",
    "source_url",
]

_SOURCE_FILENAME = "source.ndjson"
_OUTPUT_FILENAME = "town_population.ndjson"


def _get(url: str) -> bytes:
    time.sleep(REQUEST_INTERVAL)
    with urlopen(Request(url, headers={"User-Agent": USER_AGENT}), timeout=60) as resp:
        return resp.read()


def _decode(data: bytes) -> str:
    """配布ファイルを文字列にする。年によって UTF-8 と cp932 が混在する。"""
    for encoding in ("utf-8-sig", "cp932"):
        try:
            return data.decode(encoding)
        except UnicodeDecodeError:
            continue
    raise ValueError("UTF-8 でも cp932 でもデコードできません")


def _year_pages(index_html: str) -> dict[int, str]:
    """一覧ページから 年 -> 年のページの URL を返す。"""
    pages = {}
    for path, year in _YEAR_PAGE_RE.findall(index_html):
        pages.setdefault(int(year), urljoin(INDEX_URL, path))
    return pages


def _table5_csv_url(year_url: str, year_html: str) -> str:
    """年のページから第5表の全都の CSV の URL を解決する。"""
    matched = _TABLE5_RE.search(year_html)
    if matched is None:
        raise ValueError(f"第5表のリンクが見つかりません: {year_url}")
    link = urljoin(year_url, unescape(matched.group(1)))
    if link.endswith(".csv"):
        return link
    list_html = _decode(_get(link))
    csv_link = _CSV_LINK_RE.search(list_html)
    if csv_link is None:
        raise ValueError(f"第5表の一覧ページに CSV が見つかりません: {link}")
    return urljoin(link, unescape(csv_link.group(1)))


def _normalize_header(header: str) -> str:
    header = header.replace("\ufeff", "").strip()
    header = re.sub(r"[（(][^）)]*[）)]", "", header)
    return header.replace("/", "／").replace(" ", "").replace("　", "")


def _parse(text: str, year: int, url: str) -> list[dict]:
    """第5表の CSV を標準キーの行に変換する。

    表末尾には空行と注記行（表題・表番号・階層の凡例）が続くため、地域コードが
    5桁の数字である行だけを取り込む。
    """
    rows = csv_rows(text)
    if not rows:
        raise ValueError(f"{year}: 空のファイルです")

    headers = [_normalize_header(h) for h in rows[0]]
    if len(headers) < len(_EXPECTED_HEADERS) or any(
        word not in header for word, header in zip(_EXPECTED_HEADERS, headers)
    ):
        raise ValueError(f"{year}: ヘッダーを認識できません: {headers}")

    records = []
    for row in rows[1:]:
        values = [value.strip() for value in row[: len(_POSITION_KEYS)]]
        if len(values) < len(_POSITION_KEYS) or not re.fullmatch(r"\d{5}", values[0]):
            continue
        record = dict(zip(_POSITION_KEYS, values, strict=True))
        # 島部の町村の区切りは行の並びで決まる（stg_town_population）ので、原典の行順を残す
        records.append(
            {**record, "year": str(year), "row_order": len(records) + 1, "source_url": url}
        )

    return [{key: record[key] for key in _KEYS} for record in records]


def download_town_population(dest_dir: str) -> None:
    """各年の第5表の CSV を取得し、標準キーに正規化した NDJSON を出力する。

    取り込んだ年と取得元 URL は source.ndjson に記録する。
    """
    dest = Path(dest_dir)
    csv_dir = dest / "csv"
    csv_dir.mkdir(parents=True, exist_ok=True)

    pages = _year_pages(_decode(_get(INDEX_URL)))
    if not pages:
        raise RuntimeError(f"年のページが見つかりません: {INDEX_URL}")
    years = sorted(pages)
    refresh_from = years[-REFRESH_YEARS]
    logger.info(f"  years: {years[0]}-{years[-1]}")

    fetched_at = datetime.now(UTC).isoformat()
    entries = []
    records = []

    for year in years:
        path = csv_dir / f"{year}.csv"
        url_path = csv_dir / f"{year}.url"
        if path.exists() and url_path.exists() and year < refresh_from:
            with path.open(encoding="utf-8", newline="") as f:
                text = f.read()
            url = url_path.read_text(encoding="utf-8").strip()
            status = "cached"
        else:
            url = _table5_csv_url(pages[year], _decode(_get(pages[year])))
            text = _decode(_get(url))
            path.write_text(text, encoding="utf-8")
            url_path.write_text(url, encoding="utf-8")
            status = "downloaded"

        parsed = _parse(text, year, url)
        records.extend(parsed)
        entries.append(
            {
                "year": str(year),
                "url": url,
                "fetched_at": fetched_at,
                "status": status,
                "row_count": len(parsed),
            }
        )
        if status == "downloaded":
            logger.info(f"  {year}: {len(parsed)} rows downloaded")

    with (dest / _OUTPUT_FILENAME).open("w", encoding="utf-8") as f:
        for record in records:
            f.write(json.dumps(record, ensure_ascii=False) + "\n")

    with (dest / _SOURCE_FILENAME).open("w", encoding="utf-8") as f:
        for entry in entries:
            f.write(json.dumps(entry, ensure_ascii=False) + "\n")

    logger.info(f"  town_population: {len(records)} rows / {len(entries)} years")
