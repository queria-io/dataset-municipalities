import csv
import re
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent


def test_registered_files_are_of_the_municipality_they_are_registered_for():
    names = {row["lg_code"] for row in csv.DictReader((ROOT / "names.csv").open(encoding="utf-8"))}
    wrong = [
        (item["id"], source["lg_code"], source["url"])
        for item in yaml.safe_load((ROOT / "items" / "items.yml").read_text(encoding="utf-8"))
        for source in item.get("sources") or []
        # The rows of a shared file are selected by municipality, whoever published it
        if "row_filter" not in source
        if (code := re.match(r"(\d{6})_", source.get("url", "").rsplit("/", 1)[-1]))
        and code[1] in names and code[1] != source["lg_code"]
    ]
    assert wrong == []
