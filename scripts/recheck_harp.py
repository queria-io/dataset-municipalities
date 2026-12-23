"""Resume a Hokkaido license survey after portal downtime, without downloading files."""
import argparse
import csv
import json
import sys
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from municipalities import catalog, ownership, portal_license  # noqa: E402


def key(row):
    return tuple(row[k] for k in ("code", "item", "page", "file"))


def recheck(rows, output):
    pending = defaultdict(dict)
    done = set()
    if output.exists():
        with output.open(encoding="utf-8") as previous:
            done = {key(json.loads(line)) for line in previous}
    for row in rows:
        page = row["page"]
        if portal_license.harp_source(page) and key(row) not in done:
            pending[page][key(row)] = None

    with output.open("a", encoding="utf-8") as stream:
        for page, group in pending.items():
            publisher, labels = catalog.harp_metadata(page)
            if not labels:
                # A maintenance page or a 403 is not evidence of a missing license.
                return page
            at = datetime.now(timezone.utc).isoformat()
            for code, item, _, file in group:
                belongs = code.startswith("01") and ownership.matches_file(code, file) and (
                    publisher == "北海道" or code in ownership.name_codes(publisher, "北海道")
                )
                token = labels.get(portal_license.resource_key(file), "")
                result = dict(code=code, item=item, page=page, file=file, publisher=publisher, at=at,
                              file_label=token, license=token if belongs else "")
                print(json.dumps(result, ensure_ascii=False), file=stream, flush=True)
    return None


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", type=Path, help="CSV with code,item,page,file columns")
    parser.add_argument("output", type=Path, help="JSON Lines file for this survey")
    args = parser.parse_args()
    with args.input.open(encoding="utf-8-sig", newline="") as source:
        failed = recheck(csv.DictReader(source), args.output)
    if failed:
        sys.exit(f"Could not read {failed}. Run the same command after recovery.")
