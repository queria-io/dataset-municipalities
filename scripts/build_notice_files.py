"""Build municipal_notice_files (notice_files/): the files of bid results on governments' websites, kept as retrieved.

Run by shared/scripts/build-fdl.sh in notice_files/ (its main.py runs this).

1. Read the URLs of the files of bid results from the notices table of municipal_notices
   (NOTICES_CATALOG changes where it is read)
2. For each government with a new URL, and for every government once a month, ask for its files, one
   request every two seconds per website, and write the new contents to data/assets/ (municipalities/notice_files.py)
3. Replace the rows of the government in _source.files (shared/ingest.py) and build the table with dbt

The rows and their files are published together, by the commit at the end of the build: the fetched
governments are not saved to the apply branch on the way. A row of _source.files that is not in the
published files.files has no file in the dataset (a build that stopped before its commit), so it is
dropped and its government is asked again.

A run stops asking after NOTICE_FILES_MAX_MINUTES and leaves the remaining governments for the next run.
NOTICES_CODES (space separated local government codes) limits the run, for a local trial.
"""

import logging
import os
import sys
from datetime import date
from itertools import groupby
from pathlib import Path

import duckdb
from dbt.cli.main import dbtRunner

logging.basicConfig(level=logging.INFO, format="%(message)s", force=True)
log = logging.getLogger(__name__)

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from municipalities.notice_files import COLUMNS, is_file, retrieve, version  # noqa: E402
from municipalities.notices import write_parquet  # noqa: E402
from shared.ingest import ingest, working_catalog  # noqa: E402

TABLE = "municipal_notice_files._source.files"
ASSETS = Path("data/assets")
NOTICES_CATALOG = os.environ.get(
    "NOTICES_CATALOG", "ducklake:https://data.queria.io/datasets/queria/municipal_notices/metadata.db"
)
KINDS = ("tender_result",)
CODES = os.environ.get("NOTICES_CODES", "").split()
# The workflow's timeout (360) less the time of dbt build, fdl commit and the upload of the files
MAX_MINUTES = int(os.environ.get("NOTICE_FILES_MAX_MINUTES", "240"))
WORKERS = 30


def wanted() -> dict[str, list[dict]]:
    """The files to keep, by local government code. A URL listed more than once is taken once."""
    con = duckdb.connect()
    con.execute("INSTALL ducklake; LOAD ducklake; INSTALL httpfs; LOAD httpfs; INSTALL sqlite; LOAD sqlite")
    con.execute(f"ATTACH '{NOTICES_CATALOG}' AS municipal_notices (READ_ONLY)")
    kinds = ", ".join(f"'{k}'" for k in KINDS)
    rows = con.execute(
        "SELECT local_government_code, kind, url, any_value(title ORDER BY crawled_at DESC), "
        "any_value(page_url ORDER BY crawled_at DESC) "
        f"FROM municipal_notices.notices.notices WHERE kind IN ({kinds}) GROUP BY ALL ORDER BY ALL"
    ).fetchall()
    names = ("local_government_code", "kind", "url", "title", "page_url")
    files = [dict(zip(names, ("" if v is None else v for v in r))) for r in rows if is_file(r[2])]
    by_code = groupby((f for f in files if not CODES or f["local_government_code"] in CODES),
                      key=lambda f: f["local_government_code"])
    return {code: list({f["url"]: f for f in group}.values()) for code, group in by_code}


def kept(con) -> dict[str, list[dict]]:
    """The rows already in _source.files, by local government code."""
    try:
        rows = con.execute(f"SELECT {', '.join(COLUMNS)} FROM {TABLE} ORDER BY local_government_code").fetchall()
    except duckdb.CatalogException:
        return {}
    return {code: [dict(zip(COLUMNS, r)) for r in group] for code, group in groupby(rows, key=lambda r: r[0])}


def published(con) -> set[tuple[str, str]]:
    """The URL and SHA-256 of the rows of files.files, whose files are in the dataset."""
    try:
        return set(con.execute("SELECT url, sha256 FROM municipal_notice_files.files.files").fetchall())
    except duckdb.CatalogException:
        return set()


def main() -> None:
    ASSETS.mkdir(parents=True, exist_ok=True)
    files = wanted()
    if not files:
        raise SystemExit("no files of bid results in municipal_notices")
    month = date.today().isoformat()[:7]
    with working_catalog("municipal_notice_files") as con:
        rows, files_in_dataset = kept(con), published(con)
        previous = {code: [r for r in group if (r["url"], r["sha256"]) in files_in_dataset] for code, group in rows.items()}
        without_file = {code for code, group in rows.items() if len(previous[code]) < len(group)}
        if without_file:
            log.info("%d governments have rows in _source.files with no file in the dataset: they are asked again",
                     len(without_file))
        # Governments with fewer files first: ingest takes the results in this order, so one with
        # thousands of files at the head would hold back the others
        units = {code: None if code in without_file else version([f["url"] for f in wanted_files], month)
                 for code, wanted_files in sorted(files.items(), key=lambda item: len(item[1]))}

        def fetch(code: str, out: Path) -> None:
            fetched = retrieve(files[code], previous.get(code, []), ASSETS)
            if fetched:
                write_parquet(out / "rows.parquet", COLUMNS, [[r[c] for c in COLUMNS] for r in fetched])

        result = ingest(
            TABLE, units, fetch, max_minutes=MAX_MINUTES, workers=WORKERS, save_minutes=None,
            min_rows=0 if without_file else 0.5, con=con,
        )
    log.info("%d governments with %d files: %d asked, %d not answering, %d left for the next run",
             len(units), sum(map(len, files.values())), len(result.loaded), len(result.failed), len(result.remaining))
    if not dbtRunner().invoke(["build"]).success:
        raise SystemExit("dbt build failed")


if __name__ == "__main__":
    main()
