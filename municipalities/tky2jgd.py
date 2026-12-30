"""Convert the old Japanese datum (Tokyo Datum) to JGD2000 with the Geospatial Information
Authority's TKY2JGD parameters: a shift on each third-level mesh node, interpolated between nodes."""

from collections.abc import Sequence

import numpy as np
from pyproj import Transformer

from municipalities import judge
from municipalities.patchjgd import _interpolate, _read_shifts


def transformer(source, parameters: bytes):
    """From plane or geographic coordinates on Tokyo Datum to longitude and latitude."""
    shifts = _read_shifts(parameters)
    source_to_tokyo = Transformer.from_crs(source, 4301, always_xy=True)

    def transform(x, y):
        return _interpolate(shifts, *source_to_tokyo.transform(x, y))

    return transform


def convert_rows(rows: list[dict], parameters: bytes, name: str = "名称",
                 unconverted: Sequence[str] = (), only: Sequence[str] = ()) -> tuple[list[dict], list[judge.Issue]]:
    """Rows whose 緯度 and 経度 are on Tokyo Datum, with both converted to JGD2000.
    A point the parameters do not cover is outside the municipality, so its coordinates are blanked.
    unconverted lists the values of the name column whose rows keep the published coordinates, and only
    lists the ones to convert when most of the file is already on the current datum. A listed
    name that is no longer in the file means the file was revised, so the list has to be checked again."""
    if missing := {*unconverted, *only} - {row.get(name) for row in rows}:
        raise ValueError(f"No row for the listed names: {', '.join(sorted(missing))}")
    convert = transformer("EPSG:4301", parameters)

    def converted(row):
        if not row["緯度"] or not row["経度"] or row.get(name) in unconverted or (only and row.get(name) not in only):
            return row
        try:
            longitude, latitude = convert(np.array([float(row["経度"])]), np.array([float(row["緯度"])]))
        except ValueError:
            return row | {"緯度": "", "経度": "", "_fixes": [*row["_fixes"], "coordinate_outside_area"]}
        return row | {"緯度": f"{latitude[0]:.8f}", "経度": f"{longitude[0]:.8f}",
                      "_fixes": [*row["_fixes"], "tokyo_datum"]}

    result = [converted(row) for row in rows]
    counts = {label: sum(label in row["_fixes"] for row in result)
              for label in ("tokyo_datum", "coordinate_outside_area")}
    return result, [judge.Issue(label, "緯度・経度", count=count, fixed=True) for label, count in counts.items() if count]
