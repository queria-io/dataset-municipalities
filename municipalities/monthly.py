"""Monthly additions. Rebuild from a complete manifest of current editions."""

from datetime import date


def previous_urls(entry: dict) -> list[str]:
    """One edition per consecutive calendar month, newest first."""
    urls = [entry["url"]]
    current = date.fromisoformat(entry["month"] + "-01")
    for part in entry["previous_months"]:
        month = date.fromisoformat(part["month"] + "-01")
        if (current.year - month.year) * 12 + current.month - month.month != 1:
            raise ValueError("Expected consecutive months, newest first")
        if part["url"] in urls:
            raise ValueError("Repeated monthly URL")
        urls.append(part["url"])
        current = month
    return urls[1:]


def distinct_rows(rows: list[dict], header: list[str]) -> list[dict]:
    """Prefer the latest source for an identical record. A monthly ID alone is not a key."""
    seen = set()
    result = []
    for row in rows:
        key = tuple(row[name] for name in header)
        if key not in seen:
            seen.add(key)
            result.append(row)
    return result
