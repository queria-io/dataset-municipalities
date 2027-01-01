"""Read coordinates written as degrees, minutes and seconds in one number: 34.504342 is 34°50'43.42"."""

import csv
import functools
import re
from pathlib import Path

from municipalities import judge, registry
from municipalities.tky2jgd import CODE

AREAS = Path(__file__).parent.parent / "items" / "municipality_areas.csv"
MARGIN = 0.005  # The old Japanese datum moves a point by about 450 m, so one near the border can fall outside.
NUMBER = re.compile(r"(\d{2,3})\.(\d+)")


@functools.lru_cache(maxsize=1)
def areas() -> dict[str, tuple[float, float, float, float]]:
    """South, west, north and east of each municipality, by the first five digits of its code."""
    with AREAS.open(encoding="utf-8") as f:
        return {row["code"]: tuple(float(row[side]) for side in ("south", "west", "north", "east"))
                for row in csv.DictReader(f)}


def degrees(value: str) -> float | None:
    """The degrees of a DDD.MMSSss value, or None when it cannot be one."""
    match = NUMBER.fullmatch(value.strip())
    if not match:
        return None
    digits = match[2].ljust(4, "0")
    minutes, seconds = int(digits[:2]), float(f"{digits[2:4]}.{digits[4:] or 0}")
    return int(match[1]) + minutes / 60 + seconds / 3600 if minutes < 60 and seconds < 60 else None


def _inside(area: tuple[float, float, float, float], latitude: float, longitude: float, margin: float = 0) -> bool:
    south, west, north, east = area
    return south - margin <= latitude <= north + margin and west - margin <= longitude <= east + margin


def _readings(row: dict, publisher: str) -> frozenset[str]:
    """The notations that put the point in the municipality: degrees, dms, both or neither."""
    code = row.get(CODE) or publisher
    area = areas().get(code[:5])
    published = [(row.get(column) or "").strip() for column in ("緯度", "経度")]
    if registry.is_prefecture(code) or area is None or not all(NUMBER.fullmatch(value) for value in published):
        return frozenset()
    converted = [degrees(value) for value in published]
    return frozenset(
        (["degrees"] if _inside(area, *map(float, published)) else [])
        + (["dms"] if None not in converted and _inside(area, *converted, MARGIN) else []))


def _converted(row: dict) -> dict:
    return row | {column: f"{degrees(row[column]):.8f}" for column in ("緯度", "経度")} | {
        "_fixes": [*row["_fixes"], "coordinate_dms"]}


def convert_rows(rows: list[dict], publisher: str) -> tuple[list[dict], list[judge.Issue]]:
    """Rows whose point is outside the municipality as degrees and inside it as degrees, minutes and
    seconds, with 緯度 and 経度 in degrees. A point inside it in both readings follows the rest of the
    file: it is converted when the file has such rows and none that only degrees put in the municipality.
    Any other row keeps the published coordinates."""
    readings = [_readings(row, publisher) for row in rows]
    whole = {"dms"} in readings and {"degrees"} not in readings
    result = [_converted(row) if reading == {"dms"} or (whole and "dms" in reading) else row
              for row, reading in zip(rows, readings, strict=True)]
    count = sum("coordinate_dms" in row["_fixes"] for row in result)
    return result, [judge.Issue("coordinate_dms", "緯度・経度", count=count, fixed=True)] if count else []
