"""市の HP のオープンデータ一覧（OPEN_DATA_LIST）から全ページを辿り、全ファイルを取得して保管する。

一覧の 1 行は 1 つのデータで、カテゴリ・表題・ライセンス・リリース日・掲載ページの URL を持つ。
各ページの /material/files/ へのリンクがファイル。ファイルは source_file.fetch で取得して
アセットに保管し、取得の記録は source_files に入る。

書くもの（dbt の raw が読む）:
- data/catalog/pages.parquet: 一覧の 1 行ごとに、ページの HTTP ステータス
- data/catalog/files.parquet: ページとファイルの組ごとに、リンクの文字とファイルの URL

1 ページ・1 ファイルの取得の失敗では止めない。ページの失敗はステータスに、ファイルの失敗は
error 列に残す。一覧そのものが読めない、または行が極端に少ないときだけ止める。
"""

from __future__ import annotations

import html
import json
import logging
import re
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import unquote, urljoin, urlparse
from urllib.request import Request, urlopen

import duckdb

from pipelines import source_file
from pipelines.ckan import USER_AGENT
from pipelines.hp import OPEN_DATA_LIST

logger = logging.getLogger("pipelines.catalog")

# 2026-12 時点で 407 行。これを大きく下回るのは一覧のページの作りが変わったとき
MIN_ROWS = 300

_ROW = re.compile(r"<tr[^>]*>(.*?)</tr>", re.S)
_CELL = re.compile(r"<td[^>]*>(.*?)</td>", re.S)
_HREF = re.compile(r'href="([^"]+)"')
_FILE = re.compile(r'<a[^>]+href="([^"]*/material/files/[^"]+)"[^>]*>(.*?)</a>', re.S)

PAGE_COLUMNS = {
    "row_no": "INTEGER",
    "category": "VARCHAR",
    "title": "VARCHAR",
    "license": "VARCHAR",
    "release_date": "VARCHAR",
    "page_url": "VARCHAR",
    "http_status": "INTEGER",
}
FILE_COLUMNS = {
    "page_url": "VARCHAR",
    "file_url": "VARCHAR",
    "link_text": "VARCHAR",
    "sha256": "VARCHAR",
    "error": "VARCHAR",
}


def _text(fragment: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", "", html.unescape(fragment))).strip()


def _fetch_page(url: str) -> tuple[int, str]:
    try:
        with urlopen(Request(url, headers={"User-Agent": USER_AGENT}), timeout=60) as res:
            return res.status, res.read().decode("utf-8", errors="replace")
    except HTTPError as e:
        return e.code, ""
    except URLError:
        return 0, ""


def list_rows() -> list[dict]:
    """一覧のページの表を読み、1 行 1 データの dict にする。"""
    status, text = _fetch_page(OPEN_DATA_LIST)
    if status != 200:
        raise RuntimeError(f"catalog: 一覧 {OPEN_DATA_LIST} が {status}")
    rows = []
    for tr in _ROW.findall(text):
        cells = _CELL.findall(tr)
        href = _HREF.search(tr)
        if len(cells) < 5 or not href:
            continue
        rows.append({
            "row_no": len(rows) + 1,
            "category": _text(cells[0]),
            "title": _text(cells[1]),
            "license": _text(cells[2]),
            "release_date": _text(cells[3]),
            "page_url": urljoin(OPEN_DATA_LIST, html.unescape(href.group(1))),
        })
    if len(rows) < MIN_ROWS:
        raise RuntimeError(f"catalog: 一覧の行が {len(rows)} 行 ({MIN_ROWS} 行以上のはず)。一覧のページの作りが変わった")
    return rows


def _local_path(root: Path, url: str) -> Path:
    """/material/files/ より後ろのパスを手元のパスにする（group ごとに同じ名前があるため）。"""
    tail = unquote(urlparse(url).path).split("/material/files/", 1)[-1]
    return root / tail


def crawl(root: str) -> None:
    """一覧の全ページを辿って全ファイルを取得し、pages・files を root に書く。"""
    out = Path(root)
    rows = list_rows()
    urls = list(dict.fromkeys(r["page_url"] for r in rows))
    with ThreadPoolExecutor(4) as pool:
        pages = dict(zip(urls, pool.map(_fetch_page, urls)))
    for r in rows:
        r["http_status"] = pages[r["page_url"]][0]
    broken = sum(1 for r in rows if r["http_status"] != 200)
    logger.info("catalog: 一覧 %d 行・%d ページ、開けないページの行 %d", len(rows), len(pages), broken)

    fetched = {rec["url"]: rec["sha256"] for rec in source_file.RECORDS}
    files = []
    for page_url, (status, text) in pages.items():
        if status != 200:
            continue
        seen = set()
        for href, label in _FILE.findall(text):
            url = urljoin(page_url, html.unescape(href))
            if url not in seen:
                seen.add(url)
                files.append({"page_url": page_url, "file_url": url, "link_text": _text(label), "sha256": None, "error": None})

    def get(item: tuple[str, str]) -> tuple[str, str | None, str | None]:
        url, page_url = item
        path = _local_path(out / "files", url)
        path.parent.mkdir(parents=True, exist_ok=True)
        try:
            return url, source_file.fetch(url, path, page_url=page_url, user_agent=USER_AGENT)["sha256"], None
        except Exception as e:  # 1 ファイルの失敗では止めず、行に残す
            return url, None, f"{type(e).__name__}: {e}"[:500]

    todo = {f["file_url"]: f["page_url"] for f in files if f["file_url"] not in fetched}
    errors = {}
    with ThreadPoolExecutor(4) as pool:
        for url, sha, err in pool.map(get, todo.items()):
            fetched[url] = sha
            if err:
                errors[url] = err
    for f in files:
        f["sha256"] = fetched.get(f["file_url"])
        f["error"] = errors.get(f["file_url"])
    failed = sum(1 for f in files if f["sha256"] is None)
    logger.info("catalog: ファイル %d 件、取得できなかったもの %d", len(files), failed)

    _write(out / "pages.parquet", rows, PAGE_COLUMNS)
    _write(out / "files.parquet", files, FILE_COLUMNS)


def _write(path: Path, rows: list[dict], columns: dict[str, str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    lines = path.with_suffix(".jsonl")
    lines.write_text("".join(json.dumps({c: r.get(c) for c in columns}, ensure_ascii=False) + "\n" for r in rows))
    con = duckdb.connect()
    con.execute(f"copy (select * from read_json('{lines}', format = 'newline_delimited', columns = {columns})) to '{path}'")
    con.close()
    lines.unlink()
