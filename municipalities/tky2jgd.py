"""Convert the old Japanese datum (Tokyo Datum) to JGD2000 with the Geospatial Information
Authority's TKY2JGD parameters: a shift on each third-level mesh node, interpolated between nodes."""

from pyproj import Transformer

from municipalities.patchjgd import _interpolate, _read_shifts


def transformer(source, parameters: bytes):
    """From plane or geographic coordinates on Tokyo Datum to longitude and latitude."""
    shifts = _read_shifts(parameters)
    source_to_tokyo = Transformer.from_crs(source, 4301, always_xy=True)

    def transform(x, y):
        return _interpolate(shifts, *source_to_tokyo.transform(x, y))

    return transform
