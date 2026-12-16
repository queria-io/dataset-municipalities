"""つくば市公式サイト（HP）のオープンデータのページからファイルを取得する。

市は各課のページの下にオープンデータのファイルを置き、一覧（OPEN_DATA_LIST）にページを並べている。
ファイル名は更新のたびに日付が変わるので、ビルドのたびにページを読んでそのときのリンクを拾う。
リンクは /material/files/ の下を指し、リンクの文字は「表題 (Excelファイル: 19.2KB)」の形。
"""

from __future__ import annotations

import html
import logging
import re
from urllib.parse import urljoin

from pipelines.ckan import Resource, _get

logger = logging.getLogger("pipelines.hp")

OPEN_DATA_LIST = "https://www.city.tsukuba.lg.jp/opendata/10060.html"

_LINK = re.compile(r'<a[^>]+href="([^"]*/material/files/[^"]+)"[^>]*>(.*?)</a>', re.S)
_EXT = {"CSV": (".csv",), "XLSX": (".xlsx",)}


def page_resources(page_url: str, fmt: str, pattern: str = "") -> list[Resource]:
    """ページ `page_url` に置かれた `fmt` 形式のファイルのうち、ファイル名が `pattern` に合うものを返す。

    同じファイルが 1 ページに 2 度リンクされていることがあるので、URL で重複を除く。
    """
    text = _get(page_url).decode("utf-8", errors="replace")
    resources: list[Resource] = []
    seen: set[str] = set()
    for href, label in _LINK.findall(text):
        url = urljoin(page_url, html.unescape(href))
        name = url.rsplit("/", 1)[-1]
        if url in seen or not name.lower().endswith(_EXT[fmt.upper()]) or not re.search(pattern, name):
            continue
        seen.add(url)
        title = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", "", html.unescape(label))).strip()
        resources.append(Resource(dataset_title=title, name=name, fmt=fmt.upper(), url=url, page_url=page_url))
    logger.info("hp: %s に %s が %d 件", page_url, fmt.upper(), len(resources))
    return resources
