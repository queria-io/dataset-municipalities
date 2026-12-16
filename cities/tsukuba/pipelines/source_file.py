"""取得したファイルの記録（source_file）と、市の HP から取ったファイルの保存（アセット）。

1 行が 1 つの取得ファイル。shared.fetch.fetch_file が返す行（URL・sha256・ETag など）に、
掲載ページの URL（page_url）と、そのファイルから作った手元のファイル（paths）を足す。
dbt の raw が paths と行の元のファイル名を突き合わせ、各行に source_sha256 を付ける。

市の HP は更新のたびに別の名前のファイルに差し替え、前のファイルを消す。前の時点を
取得し直せないので、HP から取ったファイルは data/assets/<sha256>.<拡張子> に置き、
fdl push でリポジトリの assets/<sha256> に上げる（同じ中身は 1 度しか上がらない）。
"""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import duckdb

from shared.fetch import fetch_file

ASSETS = Path("data/assets")

COLUMNS = {
    "url": "VARCHAR",
    "page_url": "VARCHAR",
    "sha256": "VARCHAR",
    "bytes": "BIGINT",
    "media_type": "VARCHAR",
    "retrieved_at": "VARCHAR",
    "etag": "VARCHAR",
    "last_modified": "VARCHAR",
    "paths": "VARCHAR[]",
}

RECORDS: list[dict] = []


def fetch(url: str, path: Path, *, page_url: str, user_agent: str) -> dict:
    """url を path に取得して記録する。掲載ページがある（HP の）ファイルはアセットにも置く。"""
    row = {**fetch_file(url, path, user_agent=user_agent), "page_url": page_url or None, "paths": [str(path)]}
    if page_url:
        ASSETS.mkdir(parents=True, exist_ok=True)
        asset = ASSETS / f"{row['sha256']}{path.suffix.lower()}"
        if not asset.exists():
            shutil.copyfile(path, asset)
    RECORDS.append(row)
    return row


def derive(source: Path, out: Path) -> None:
    """source から作った out を、source の行の paths に足す。"""
    for row in RECORDS:
        if str(source) in row["paths"]:
            row["paths"].append(str(out))


def write(path: Path) -> None:
    """記録した行を path（Parquet）に書き、記録を空にする。"""
    path.parent.mkdir(parents=True, exist_ok=True)
    lines = path.with_suffix(".jsonl")
    lines.write_text("".join(json.dumps({c: r.get(c) for c in COLUMNS}, ensure_ascii=False) + "\n" for r in RECORDS))
    con = duckdb.connect()
    con.execute(
        f"copy (select * from read_json('{lines}', format = 'newline_delimited', columns = {COLUMNS})"
        f" order by url) to '{path}'"
    )
    con.close()
    lines.unlink()
    RECORDS.clear()
