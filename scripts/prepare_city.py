"""Recheck a hosted municipality's catalog files without invoking Apply. Optionally encrypt the verified build inputs."""

import argparse
import hashlib
import json
import logging
import os
import re
import sys
from contextlib import chdir, redirect_stdout
from time import time
from functools import cache
from pathlib import Path
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from scripts import groups  # noqa: E402


@cache
def hosted() -> set[str]:
    return set(groups.hosted_directories())


def eligible(path: str) -> bool:
    if not re.fullmatch(r"(cities|prefectures)/[a-z][a-z0-9_]{1,62}", path) or path not in hosted():
        return False
    directory = ROOT / path
    main = directory / "main.py"
    if main.resolve() != main or not main.is_file() or (directory / "fetch.py").exists():
        return False
    # Accept only the generated entry point with no custom processing. Never execute it.
    return main.read_text().splitlines()[1:] == [
        "", "import runpy", "import sys", "", 'sys.path.insert(0, "../..")',
        'runpy.run_path("../../scripts/build_city.py", run_name="__main__")',
    ]


def previous_sources(dataset: str) -> tuple[str, set[str]]:
    import duckdb
    from scripts import build_theme

    version, catalog, data = build_theme.public_source(dataset, None)
    with duckdb.connect() as con:
        con.execute("INSTALL ducklake; LOAD ducklake; INSTALL httpfs; LOAD httpfs; INSTALL sqlite; LOAD sqlite")
        build_theme.attach_version(con, "previous", catalog, data)
        return version, {row[0] for row in con.execute("SELECT item FROM previous.checks.source").fetchall()}


def prepare(path: str, output: Path | None = None) -> dict:
    if not eligible(path):
        raise ValueError("not a hosted standard catalog target")

    import duckdb
    from scripts import build_city, build_theme

    dataset = Path(path).name
    municipality = build_city.municipality(dataset)
    if build_city.registry.directory(municipality) != Path(path).parent.name:
        raise ValueError("registration mismatch")
    version, previous = previous_sources(dataset)
    if output:
        from scripts import city_bundle
        started = int(time())
        apply = city_bundle.apply_head(dataset)
    digest = hashlib.sha256()
    count = 0
    with TemporaryDirectory() as scratch, chdir(scratch), duckdb.connect() as con:
        results = build_city.collect(dataset, municipality)
        if build_city.source_state(results, previous) != "checked":
            raise ValueError("incomplete catalog check")
        build_city.write_tables(municipality, results)
        for item, source, result in results:
            if not source:
                continue
            name = "ods_" + item["id"]
            file = build_city.BUILD / f"{name}.parquet"
            rows = con.execute("SELECT count(*) FROM read_parquet(?)", [str(file)]).fetchone()[0]
            if not rows or rows != len(result.rows):
                raise ValueError("incomplete intermediate table")
            with file.open("rb") as stream:
                digest.update(name.encode() + b"\0" + hashlib.file_digest(stream, "sha256").digest())
            count += rows
        if output:
            build_city.copy_notices(municipality["lg_code"], required=True)
            if city_bundle.apply_head(dataset) != apply:
                raise ValueError("apply moved")
        build_theme.public_source(dataset, version)
        if output:
            city_bundle.save(output, path, version, apply, started, count)
    return {"rows": count, "parent": version, "sha256": digest.hexdigest()}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("path")
    args = parser.parse_args()
    # Public Actions logs should contain neither source URLs nor row data.
    logging.disable(logging.CRITICAL)
    try:
        with open("/dev/null", "w") as sink, redirect_stdout(sink):
            if os.environ.get("CITY_RECIPIENT"):
                output = Path(os.environ["RUNNER_TEMP"]) / "city.age"
                summary = prepare(args.path, output)
            else:
                summary = prepare(args.path)
    except Exception as error:
        print(f"Catalog preparation incomplete ({type(error).__name__})", file=sys.stderr)
        return 1
    print(json.dumps(summary))
    return 0


if __name__ == "__main__":
    sys.exit(main())
