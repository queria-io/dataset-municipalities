"""Encrypted, short-lived inputs to the standard municipal models."""

import hashlib
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
from time import time
from zipfile import ZipFile

import duckdb
import pyrage

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from scripts import build_city, build_theme, prepare_city  # noqa: E402


def apply_head(dataset: str) -> str:
    store = build_theme.open_store(f"{build_theme.PUBLIC_DATASETS}/{dataset}/")
    head = build_theme.repo.head(store, "refs/heads/apply")
    if not head:
        raise ValueError("no apply parent")
    return head.id


def sha256(file: Path) -> str:
    with file.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def items(dataset: str) -> list[dict]:
    code = build_city.municipality(dataset)["lg_code"]
    return [item for item in build_city.load_items() if build_city.registry.applies(item, code)]


def filenames(dataset: str) -> list[str]:
    tables = ["checks_source", "checks_issue", "checks_coverage", "checks_readability",
              "checks_readability_rule", "checks_readability_violation", "checks_original_rows",
              "notices_notice"]
    tables.extend("ods_" + item["id"] for item in items(dataset))
    return sorted(name + ".parquet" for name in tables)


def inventory(directory: Path, dataset: str, expected_rows: int) -> dict:
    files = {}
    total = 0
    with duckdb.connect() as con:
        for name in filenames(dataset):
            file = directory / name
            if file.is_symlink() or not file.is_file():
                raise ValueError("missing table")
            rows = con.execute("SELECT count(*) FROM read_parquet(?)", [str(file)]).fetchone()[0]
            if name.startswith("ods_"):
                total += rows
            if name in ("checks_source.parquet", "checks_coverage.parquet") and not rows:
                raise ValueError("empty checks")
            files[name] = {"sha256": sha256(file), "rows": rows}
    if not total or total != expected_rows:
        raise ValueError("unexpected ODS count")
    return files


def save(output: Path, path: str, parent: str, apply: str, started: int, count: int) -> None:
    # The plaintext zip lives only inside prepare_city's private temporary directory.
    files = inventory(build_city.BUILD, Path(path).name, count)
    manifest = dict(path=path, parent=parent, apply=apply, started=started, rows=count,
                    sha=os.environ["GITHUB_SHA"], run=int(os.environ["GITHUB_RUN_ID"]), files=files)
    with ZipFile("inputs.zip", "x") as archive:
        archive.writestr("manifest.json", json.dumps(manifest))
        for name in files:
            archive.write(build_city.BUILD / name, name)
    key = pyrage.x25519.Recipient.from_str(os.environ["CITY_RECIPIENT"])
    pyrage.encrypt_file("inputs.zip", str(output), [key])


def validate(directory: Path, path: str, sha: str, run: int) -> dict:
    info = json.loads((directory / "manifest.json").read_text())
    if (info["path"], info["sha"], info["run"]) != (path, sha, run) or not prepare_city.eligible(path):
        raise ValueError("wrong municipality or revision")
    if not 0 <= time() - info["started"] < 86400:
        raise ValueError("invalid preparation time")
    dataset = Path(path).name
    if inventory(directory, dataset, info["rows"]) != info["files"]:
        raise ValueError("table mismatch")
    if not info["parent"] or apply_head(dataset) != info["apply"]:
        raise ValueError("apply moved")
    build_theme.public_source(dataset, info["parent"])
    return info


def restore(directory: Path, identity: str, path: str, sha: str, run: int) -> dict:
    key = pyrage.x25519.Identity.from_str(identity)
    pyrage.decrypt_file(str(directory / "city.age"), str(directory / "inputs.zip"), [key])
    names = ["manifest.json", *filenames(Path(path).name)]
    with ZipFile(directory / "inputs.zip") as archive:
        if archive.namelist() != names:
            raise ValueError("unexpected archive entries")
        for name in names:
            with archive.open(name) as source, (directory / name).open("xb") as target:
                shutil.copyfileobj(source, target)
    return validate(directory, path, sha, run)


def build(directory: Path, sha: str, run: int) -> None:
    """Called by build-fdl.sh after cloning apply. Never go through main.py or collect()."""
    path = Path.cwd().relative_to(ROOT).as_posix()
    dataset = Path(path).name
    info = validate(directory, path, sha, run)
    status = json.loads(subprocess.check_output(["fdl", "status", os.environ["FDL_WORKING"], "--json"]))
    if (status["base"], status["ref"], status["remote"].rstrip("/")) != (
        info["apply"], "refs/heads/apply", f"{build_theme.PUBLIC_DATASETS}/{dataset}"
    ):
        raise ValueError("wrong working catalog")
    # Keep the same ID comparison against the actual working catalog as a fresh build.
    results = []
    with duckdb.connect() as con:
        for item in items(dataset):
            if build_city.national_keys.id_fields(item):
                table = directory / f"ods_{item['id']}.parquet"
                rows = con.execute("SELECT * FROM read_parquet(?)", [str(table)])
                columns = [d[0] for d in rows.description]
                result = build_city.judge.Result([], columns, [dict(zip(columns, row)) for row in rows.fetchall()])
                results.append((item, None, result))
    build_city.audit_previous_ids(dataset, results)
    build_city.BUILD.symlink_to(directory, target_is_directory=True)
    try:
        build_city.build_models()
    finally:
        build_city.BUILD.unlink()
    build_theme.public_source(dataset, info["parent"])
    if apply_head(dataset) != info["apply"]:
        raise ValueError("apply moved during build")


if __name__ == "__main__":
    build(Path(sys.argv[1]), sys.argv[2], int(sys.argv[3]))
