"""Exercise recovery on a real municipality without entering the publish command."""

import json
import logging
import os
import subprocess
import sys
from contextlib import ExitStack, chdir
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import duckdb
import pyrage

from scripts import build_city, build_theme, city_bundle, reuse_city

TARGET = "cities/bibai"
DATASET = Path(TARGET).name


def keypair(directory: Path) -> None:
    directory.mkdir(mode=0o700)
    identity = pyrage.x25519.Identity.generate()
    with open(directory / "identity", "x", opener=lambda path, flags: os.open(path, flags, 0o600)) as key:
        key.write(str(identity))
    (directory / "recipient").write_text(str(identity.to_public()))


def receive(directory: Path, artifact_id: int, digest: str) -> None:
    # Do not let the consumer see the local output of the producer.
    original = directory.parent / "city.age"
    expected = city_bundle.sha256(original)
    original.unlink()
    reuse_city.download({"id": artifact_id, "digest": "sha256:" + digest.removeprefix("sha256:")}, directory)
    if city_bundle.sha256(directory / "city.age") != expected:
        raise ValueError("downloaded ciphertext differs")


def clone(work: Path) -> Path:
    remote = f"{build_theme.PUBLIC_DATASETS}/{DATASET}/"
    subprocess.run(["fdl", "clone", remote, str(work), "--branch", "apply"], check=True,
                   stdout=subprocess.DEVNULL)
    status = json.loads(subprocess.check_output(["fdl", "status", str(work), "--json"]))
    data = Path(status["data_path"]).resolve()
    if not data.is_relative_to(work.parent) or data == work.parent:
        raise ValueError("expected isolated local data path")
    return data


def check_rows(work: Path, data: Path, files: dict) -> None:
    with duckdb.connect() as con:
        con.execute("LOAD ducklake; LOAD sqlite; LOAD httpfs")
        con.execute(f"ATTACH {build_theme.literal('ducklake:' + str(work))} AS verified "
                    f"(DATA_PATH {build_theme.literal(str(data) + '/')}, OVERRIDE_DATA_PATH true, "
                    "META_TYPE 'sqlite', READ_ONLY)")
        ods = {item["id"]: build_city.registry.table(item) for item in city_bundle.items(DATASET)}
        for name in city_bundle.filenames(DATASET):
            schema, table = Path(name).stem.split("_", 1)
            if schema == "ods":
                table = ods[table]
            rows = con.execute(f'SELECT count(*) FROM verified."{schema}"."{table}"').fetchone()[0]
            if rows != files[name]["rows"]:
                raise ValueError(f"row count differs for {schema}.{table}")


def verify(directory: Path, sha: str, run: int) -> dict:
    if any(os.getenv(name) for name in ("ACTIONS_ID_TOKEN_REQUEST_URL", "GH_TOKEN", "GITHUB_TOKEN",
                                       "FDL_REMOTE", "FDL_TOKEN", "QUERIA_TOKEN", "QUERIA_API_KEY")):
        raise ValueError("verification requires an unprivileged process")
    identity = directory / "identity"
    key = identity.read_text()
    identity.unlink()
    with TemporaryDirectory() as scratch, ExitStack() as stack:
        local = Path(scratch).resolve()
        for name in ("main", "collect", "find", "judge_item", "copy_notices"):
            stack.enter_context(patch.object(build_city, name, side_effect=RuntimeError("source fetch forbidden")))
        info = city_bundle.restore(directory, key, TARGET, sha, run)
        work = local / "work.sqlite"
        data = clone(work)
        stack.enter_context(patch.dict(os.environ, FDL_WORKING=str(work), FDL_DATA_PATH=str(data) + "/",
                                      DBT_TARGET_PATH=str(local / "target"), DBT_LOG_PATH=str(local / "logs"),
                                      DBT_SEND_ANONYMOUS_USAGE_STATS="false"))
        with chdir(city_bundle.ROOT / TARGET):
            city_bundle.build(directory, sha, run)
        check_rows(work, data, info["files"])
        return {"dataset": DATASET, "tables": len(info["files"]), "ods_rows": info["rows"]}


def main() -> None:
    logging.disable(logging.CRITICAL)
    directory = Path(os.environ["RUNNER_TEMP"]).resolve() / "rehearsal"
    if sys.argv[1] == "keypair":
        keypair(directory)
    elif sys.argv[1] == "receive":
        receive(directory, int(os.environ["ARTIFACT_ID"]), os.environ["ARTIFACT_DIGEST"])
    elif sys.argv[1] == "verify":
        summary = verify(directory, os.environ["GITHUB_SHA"], int(os.environ["GITHUB_RUN_ID"]))
        print(json.dumps(summary))
        with Path(os.environ["GITHUB_STEP_SUMMARY"]).open("a") as output:
            print(json.dumps(summary), file=output)
    else:
        raise ValueError("unknown step")


if __name__ == "__main__":
    main()
