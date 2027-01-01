"""Build municipal_notice_files (notice_files/): the files of bid results on governments' websites, kept as retrieved.

Run by shared/scripts/build-fdl.sh in notice_files/ (its main.py runs this).

1. Read the URLs of the files of bid results from the notices table of municipal_notices
   (NOTICES_CATALOG changes where it is read)
2. For each government with a new URL, and for every government once a month, ask for its files, one
   request every two seconds per website, and write the new contents to data/assets/ (municipalities/notice_files.py)
3. Replace the rows of the government in _source.files (shared/ingest.py) and build the table with dbt

The native build publishes files.files and its sha256 assets together at the end.
Keep every fetched file locally until that commit succeeds. Rows left by older partial
builds without published files are fetched again.

A run stops asking after NOTICE_FILES_MAX_MINUTES and leaves the remaining governments for the next run.
NOTICES_CODES (space separated local government codes) limits the run, for a local trial.
"""

import logging
import os
import sys
import time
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

CATALOG = "municipal_notice_files"
SOURCE = "_source.files"
TABLE = f"{CATALOG}.{SOURCE}"
ASSETS = Path("data/assets")
NOTICES_CATALOG = os.environ.get(
    "NOTICES_CATALOG", "ducklake:https://data.queria.io/datasets/queria/municipal_notices/metadata.db"
)
KINDS = ("tender_result",)
CODES = os.environ.get("NOTICES_CODES", "").split()
# The workflow's timeout (360) less the time of dbt build, fdl commit and the upload of the files
MAX_MINUTES = int(os.environ.get("NOTICE_FILES_MAX_MINUTES", "300"))
WORKERS = 30
# Number of requests per ingest batch, not a publication boundary
SAVE_FILES = int(os.environ.get("NOTICE_FILES_SAVE_FILES", "3000"))
# The wait between two requests to a website and the time to receive a file
SECONDS_PER_FILE = 2.5
# The build stops when more than this share of the governments do not answer
MAX_FAILED = 0.1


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


def drop_without_file(con) -> None:
    """Drop the rows whose files are not in the dataset and the record that their governments were fetched.

    One such row left makes fdl push refuse every save, so they go before the fetch, also those of a
    government that will not answer."""
    if not exists(con):
        return
    in_dataset = published(con)
    lost = [(code, r["url"], r["sha256"]) for code, group in kept(con).items() for r in group
            if (r["url"], r["sha256"]) not in in_dataset]
    if not lost:
        return
    codes = sorted({code for code, _, _ in lost})
    con.execute("BEGIN")
    con.execute(f"DELETE FROM {TABLE} WHERE (url, sha256) IN (SELECT unnest(?::VARCHAR[]), unnest(?::VARCHAR[]))",
                [[url for _, url, _ in lost], [sha256 for _, _, sha256 in lost]])
    con.execute(f"DELETE FROM {CATALOG}._source._units WHERE list_contains(?::VARCHAR[], unit)", [codes])
    con.execute("COMMIT")
    log.info("dropped %d rows with no file in the dataset: %d governments are asked again", len(lost), len(codes))


def exists(con) -> bool:
    try:
        con.execute(f"SELECT 1 FROM {TABLE} LIMIT 0")
    except duckdb.CatalogException:
        return False
    return True


def batches(units: dict[str, str | None], files: dict[str, list[dict]], size: int) -> list[dict[str, str | None]]:
    """units in order, cut after each run of governments with size files or more."""
    out, count = [{}], 0
    for code, unit_version in units.items():
        out[-1][code] = unit_version
        count += len(files[code])
        if count >= size:
            out, count = [*out, {}], 0
    return [batch for batch in out if batch]


def main() -> None:
    ASSETS.mkdir(parents=True, exist_ok=True)
    files = wanted()
    if not files:
        raise SystemExit("no files of bid results in municipal_notices")
    month = date.today().isoformat()[:7]
    with working_catalog(CATALOG) as con:
        drop_without_file(con)
        previous = kept(con)
    # Governments with fewer files first: ingest takes the results in this order, so one with
    # thousands of files at the head would hold back the others
    units = {code: version([f["url"] for f in rows], month)
             for code, rows in sorted(files.items(), key=lambda item: len(item[1]))}

    def fetch(code: str, out: Path) -> None:
        fetched = retrieve(files[code], previous.get(code, []), ASSETS)
        if fetched:
            write_parquet(out / "rows.parquet", COLUMNS, [[r[c] for c in COLUMNS] for r in fetched])

    deadline = time.monotonic() + MAX_MINUTES * 60
    loaded, failed, remaining = [], [], []
    for batch in batches(units, files, SAVE_FILES):
        minutes = (deadline - time.monotonic()) / 60
        # The government with the most files decides how long a batch takes
        if minutes < max(len(files[code]) for code in batch) * SECONDS_PER_FILE / 60:
            remaining += batch
            continue
        with working_catalog(CATALOG) as con:
            # ingest saves rows only, without their files, so its saves are off; failures are counted over all batches
            result = ingest(TABLE, batch, fetch, max_minutes=minutes, workers=WORKERS, save_minutes=None,
                            max_failed=1, con=con)
        loaded, failed, remaining = loaded + result.loaded, failed + result.failed, remaining + result.remaining
        if len(failed) > MAX_FAILED * len(units):
            raise SystemExit(f"{len(failed)} of {len(units)} governments do not answer")
    log.info("%d governments with %d files: %d asked, %d not answering, %d left for the next run",
             len(units), sum(map(len, files.values())), len(loaded), len(failed), len(remaining))
    if not dbtRunner().invoke(["build"]).success:
        raise SystemExit("dbt build failed")


if __name__ == "__main__":
    main()
