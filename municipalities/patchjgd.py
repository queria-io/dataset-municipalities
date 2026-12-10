"""Apply the Geospatial Information Authority's PatchJGD shift between JGD2000 and JGD2011."""

import numpy as np
from pyproj import Transformer


def _read_shifts(parameters: bytes) -> dict[int, tuple[float, float]]:
    shifts = {}
    for line in parameters.splitlines():
        columns = line.split()
        if len(columns) == 3 and len(columns[0]) == 8 and columns[0].isdigit():
            mesh, delta_latitude, delta_longitude = columns
            shifts[int(mesh)] = (float(delta_longitude) / 3600, float(delta_latitude) / 3600)
    return shifts


def _interpolate(shifts, longitude: np.ndarray, latitude: np.ndarray):
    """Interpolate angular corrections from the four surrounding third-level mesh nodes."""
    latitude_position = latitude * 120
    longitude_position = (longitude - 100) * 80
    south = np.floor(latitude_position).astype(int)
    west = np.floor(longitude_position).astype(int)
    north_fraction = latitude_position - south
    east_fraction = longitude_position - west

    correction = np.zeros((len(longitude), 2))
    for lat_step, lat_weight in ((0, 1 - north_fraction), (1, north_fraction)):
        for lon_step, lon_weight in ((0, 1 - east_fraction), (1, east_fraction)):
            lat_primary, lat_remainder = np.divmod(south + lat_step, 80)
            lon_primary, lon_remainder = np.divmod(west + lon_step, 80)
            lat_secondary, lat_tertiary = np.divmod(lat_remainder, 10)
            lon_secondary, lon_tertiary = np.divmod(lon_remainder, 10)
            mesh = (lat_primary * 1_000_000 + lon_primary * 10_000
                    + lat_secondary * 1_000 + lon_secondary * 100 + lat_tertiary * 10 + lon_tertiary)
            node_shifts = np.array([shifts.get(int(code), (np.nan, np.nan)) for code in mesh]).reshape(-1, 2)
            if not np.isfinite(node_shifts).all():
                raise ValueError("PatchJGD does not cover every input coordinate")
            correction += node_shifts * (lat_weight * lon_weight)[:, None]
    return longitude + correction[:, 0], latitude + correction[:, 1]


def transformer(source, parameters: bytes):
    shifts = _read_shifts(parameters)
    source_to_jgd2000 = Transformer.from_crs(source, 4612, always_xy=True)
    jgd2011_to_wgs84 = Transformer.from_crs(6668, 4326, always_xy=True)

    def transform(x, y):
        longitude, latitude = source_to_jgd2000.transform(x, y)
        longitude, latitude = _interpolate(shifts, longitude, latitude)
        return jgd2011_to_wgs84.transform(longitude, latitude)

    return transform
