"""Keeping the files of bid results that the notices crawl found on governments' websites.

A file is kept as it was retrieved, once for each content: a row is one content retrieved from one URL.
A URL retrieved before is asked again with the ETag and Last-Modified of its last row, and a row is
added only when the content differs from that row. Rows are never removed."""

import hashlib
import logging
from collections import Counter
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path

from municipalities import site

log = logging.getLogger(__name__)

# Files, not pages: the suffix of the URL's path decides
SUFFIXES = (".pdf", ".xlsx", ".xls", ".csv", ".docx", ".doc", ".zip")
# A government whose files could not be asked for (the site is down) is left for the next run
MAX_UNANSWERED = 0.5
ANSWERED = ("open", "not_modified", "not_found", "refused", "too_large")

COLUMNS = {
    "local_government_code": "VARCHAR", "kind": "VARCHAR", "url": "VARCHAR", "title": "VARCHAR",
    "page_url": "VARCHAR", "sha256": "VARCHAR", "bytes": "BIGINT", "media_type": "VARCHAR",
    "retrieved_at": "VARCHAR", "etag": "VARCHAR", "last_modified": "VARCHAR",
}


def is_file(url: str) -> bool:
    return Path(site.urllib.parse.urlparse(url).path).suffix.lower() in SUFFIXES


def version(urls: list[str], month: str) -> str:
    """Changes when a URL is added or removed, and every month, so that known URLs are asked again monthly."""
    return hashlib.sha256("\n".join([month, *sorted(urls)]).encode()).hexdigest()[:16]


def latest(rows: list[dict]) -> dict[str, dict]:
    """The last retrieved row of each URL."""
    return {r["url"]: r for r in sorted(rows, key=lambda r: r["retrieved_at"])}


def retrieve(
    wanted: list[dict], previous: list[dict], assets: Path, *, save: Callable[..., dict] = site.save,
    now: Callable[[], str] = lambda: datetime.now(UTC).isoformat(timespec="seconds"),
) -> list[dict]:
    """The rows of a government after asking for every wanted file: the previous rows and the new contents.

    wanted has local_government_code, kind, url, title and page_url. A file whose content is the same as
    the last row of its URL adds nothing. Raises when more than MAX_UNANSWERED of the files got no answer."""
    known = latest(previous)

    def retrieved(file: dict) -> tuple[str, dict | None]:
        last = known.get(file["url"], {})
        got = save(file["url"], assets, etag=last.get("etag") or "", last_modified=last.get("last_modified") or "")
        if got["status"] != "open" or got["sha256"] == last.get("sha256"):
            return got["status"], None
        return "open", {**file, **{k: got[k] for k in ("sha256", "bytes", "media_type", "etag", "last_modified")},
                        "retrieved_at": now()}

    results = [retrieved(file) for file in wanted]
    if wanted:
        counts = Counter(status for status, _ in results)
        log.info("%s: %d new of %d files (%s)", wanted[0]["local_government_code"], sum(row is not None for _, row in results),
                 len(wanted), ", ".join(f"{s} {n}" for s, n in sorted(counts.items())))
    unanswered = sum(status not in ANSWERED for status, _ in results)
    if unanswered > MAX_UNANSWERED * len(wanted):
        raise RuntimeError(f"{unanswered} of {len(wanted)} files got no answer")
    return [*previous, *(row for _, row in results if row)]
