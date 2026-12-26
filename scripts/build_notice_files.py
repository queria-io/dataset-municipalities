"""Build municipal_notice_files (notice_files/): the files of bid results on governments' websites, kept as retrieved.

Run by shared/scripts/build-fdl.sh in notice_files/ (its main.py runs this).

1. Read the URLs of the files of bid results from the notices table of municipal_notices
   (NOTICES_CATALOG changes where it is read)
2. For each government with a new URL, and for every government once a month, ask for its files, one
   request every two seconds per website, and write the new contents to data/assets/ (municipalities/notice_files.py)
3. Replace the rows of the government in _source.files (shared/ingest.py) and build the table with dbt

The rows and their files are saved together. After every NOTICE_FILES_SAVE_FILES files asked for, the
rows fetched so far are committed with their files and pushed to the apply branch, so a build that fails
later does not ask the websites for them again. sha256 of _source.files is declared an asset column: fdl
push refuses rows whose files are not in the dataset. When the cloned version does not declare it, its
rows were pushed without their files: those not in the published files.files are deleted before anything
is asked for, and their governments are asked again. One row without its file would make every push fail.

A run stops asking after NOTICE_FILES_MAX_MINUTES and leaves the remaining governments for the next run.
NOTICES_CODES (space separated local government codes) limits the run, for a local trial.
"""

import json
import logging
import os
import subprocess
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
MAX_MINUTES = int(os.environ.get("NOTICE_FILES_MAX_MINUTES", "240"))
WORKERS = 30
# The rows and files fetched are saved to the apply branch after this many files asked for
SAVE_FILES = int(os.environ.get("NOTICE_FILES_SAVE_FILES", "3000"))
SAVE_TRIES = 3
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


def drop_rows_without_files(con, rows: dict[str, list[dict]], with_file: set[tuple[str, str]]) -> dict[str, list[dict]]:
    """Delete the rows whose files are not in the dataset and return the rows left, by local government code.

    The version of their governments is cleared, so that they are asked again, in the next run too when
    they do not answer in this one."""
    left = {code: [r for r in group if (r["url"], r["sha256"]) in with_file] for code, group in rows.items()}
    units = {code: group for code, group in left.items() if len(group) < len(rows[code])}
    if not units:
        return left
    lost = [(code, r["url"], r["sha256"]) for code in units for r in rows[code] if (r["url"], r["sha256"]) not in with_file]
    con.execute("BEGIN")
    try:
        con.execute(
            f"DELETE FROM {TABLE} USING (SELECT unnest(?::VARCHAR[]) AS code, unnest(?::VARCHAR[]) AS url, "
            "unnest(?::VARCHAR[]) AS sha256) l "
            "WHERE local_government_code = l.code AND files.url = l.url AND files.sha256 = l.sha256",
            [list(column) for column in zip(*lost)],
        )
        con.execute(
            f"UPDATE {CATALOG}._source._units SET version = NULL, rows = l.rows "
            "FROM (SELECT unnest(?::VARCHAR[]) AS unit, unnest(?::BIGINT[]) AS rows) l WHERE _units.unit = l.unit",
            [list(units), [len(group) for group in units.values()]],
        )
        con.execute("COMMIT")
    except BaseException:
        con.execute("ROLLBACK")
        raise
    log.info("deleted %d rows of %d governments with no file in the dataset: they are asked again", len(lost), len(units))
    return left


def exists(con) -> bool:
    try:
        con.execute(f"SELECT 1 FROM {TABLE} LIMIT 0")
    except duckdb.CatalogException:
        return False
    return True


def fdl(*args: str) -> bool:
    return subprocess.run(["fdl", *args]).returncode == 0


def saves() -> bool:
    """Whether the build runs on a working catalog of fdl with a dataset to push to (shared/scripts/build-fdl.sh)."""
    return bool(os.environ.get("FDL_WORKING") and os.environ.get("FDL_REMOTE"))


def pushed_with_files() -> bool:
    """Whether the cloned version declares sha256 of _source.files an asset column: its rows have their files."""
    if not saves():
        return False
    got = subprocess.run(["fdl", "table", os.environ["FDL_WORKING"], "--json"], capture_output=True, text=True)
    return got.returncode == 0 and "sha256" in json.loads(got.stdout)["assets"].get(SOURCE, [])


def declare() -> bool:
    return fdl("table", os.environ["FDL_WORKING"], SOURCE, "--assets", "sha256")


def save() -> None:
    """Commit the rows fetched so far with their files and push them to apply. Call with the catalog closed.

    The files pushed are removed from data/assets: the dataset holds them. When the save fails the
    build goes on, and the commit at the end of the build takes the files."""
    working = os.environ["FDL_WORKING"]
    author = ["--author", os.environ["FDL_AUTHOR"]] if os.environ.get("FDL_AUTHOR") else []
    saved = (
        declare()
        and fdl("commit", working, "-m", "Save the fetched files", *author, "--assets", str(ASSETS))
        and any(fdl("push", working, "--no-profile") for _ in range(SAVE_TRIES))
    )
    if not saved:
        log.warning("the fetched files were not saved: the build goes on")
        return
    for file in ASSETS.iterdir():
        file.unlink()
    log.info("saved the files fetched so far")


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
    trusted = pushed_with_files()
    with working_catalog(CATALOG) as con:
        previous = kept(con)
        if not trusted:
            previous = drop_rows_without_files(con, previous, published(con))
    # Governments with fewer files first: ingest takes the results in this order, so one with
    # thousands of files at the head would hold back the others
    units = {code: version([f["url"] for f in wanted_files], month)
             for code, wanted_files in sorted(files.items(), key=lambda item: len(item[1]))}

    def fetch(code: str, out: Path) -> None:
        fetched = retrieve(files[code], previous.get(code, []), ASSETS)
        if fetched:
            write_parquet(out / "rows.parquet", COLUMNS, [[r[c] for c in COLUMNS] for r in fetched])

    deadline = time.monotonic() + MAX_MINUTES * 60
    loaded, failed, remaining = [], [], []
    for batch in batches(units, files, SAVE_FILES):
        minutes = (deadline - time.monotonic()) / 60
        if minutes <= 0:
            remaining += batch
            continue
        with working_catalog(CATALOG) as con:
            # ingest saves rows only, without their files, so its saves are off; failures are counted over all batches
            result = ingest(TABLE, batch, fetch, max_minutes=minutes, workers=WORKERS, save_minutes=None,
                            max_failed=1, con=con)
            has_rows = exists(con)
        loaded, failed, remaining = loaded + result.loaded, failed + result.failed, remaining + result.remaining
        if len(failed) > MAX_FAILED * len(units):
            raise SystemExit(f"{len(failed)} of {len(units)} governments do not answer")
        if saves() and has_rows and result.loaded:
            save()
    log.info("%d governments with %d files: %d asked, %d not answering, %d left for the next run",
             len(units), sum(map(len, files.values())), len(loaded), len(failed), len(remaining))
    if not dbtRunner().invoke(["build"]).success:
        raise SystemExit("dbt build failed")
    # The commit at the end of the build starts from these declarations
    if saves() and not declare():
        raise SystemExit("fdl table failed")


if __name__ == "__main__":
    main()
