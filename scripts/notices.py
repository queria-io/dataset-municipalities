"""Crawl municipalities' websites for tenders, proposals and subsidies (a trial; no dataset yet).

Usage: uv run python scripts/notices.py official_sites.csv out/ [lg_code ...]

official_sites.csv: lg_code,name,...,url (the official site list). Writes out/notices.csv
(one row per notice) and out/crawls.csv (one row per municipality: pages, seconds, error).
Different websites are crawled in parallel; one website gets one request every two seconds.
"""

import csv
import sys
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, fields
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from municipalities.notices import Notice, crawl  # noqa: E402


def main(official: str, out: str, codes: list[str]) -> None:
    sites = [s for s in csv.DictReader(open(official)) if s["url"] and (not codes or s["lg_code"] in codes)]
    Path(out).mkdir(parents=True, exist_ok=True)
    with (
        open(Path(out) / "notices.csv", "w") as nf,
        open(Path(out) / "crawls.csv", "w") as cf,
        ThreadPoolExecutor(30) as pool,
    ):
        notices = csv.DictWriter(nf, [f.name for f in fields(Notice)])
        crawls = csv.DictWriter(cf, ["lg_code", "top", "pages", "seconds", "error", "notices"])
        notices.writeheader()
        crawls.writeheader()
        for i, c in enumerate(pool.map(lambda s: crawl(s["lg_code"], s["url"]), sites), 1):
            notices.writerows(asdict(n) for n in c.notices)
            crawls.writerow(c.summary())
            print(f"{i}/{len(sites)} {c.lg_code} {len(c.notices)}", file=sys.stderr)


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2], sys.argv[3:])
