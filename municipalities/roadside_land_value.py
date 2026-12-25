"""Road lines with a fixed asset tax roadside value (固定資産税路線価), as municipalities publish them.

Each source is a ZIP of Shapefiles or GeoJSON. items.yml names the layers and the price
column, and states the fiscal year and the price survey date, which the files do not hold.
"""

import hashlib
import io
import json
import zipfile
from pathlib import Path

from municipalities import judge, tky2jgd

ITEMS = Path(__file__).resolve().parent.parent / "items"


def _shapefile_features(archive: zipfile.ZipFile, member: str):
    import shapefile

    by_lower = {name.lower(): name for name in archive.namelist()}
    parts = {ext: io.BytesIO(archive.read(by_lower[member.lower()[:-3] + ext])) for ext in ("shp", "dbf", "shx")}
    with shapefile.Reader(**parts, encoding="cp932") as reader:
        for item in reader.iterShapeRecords():
            yield item.record.as_dict(), item.shape.__geo_interface__


def _geojson_features(archive: zipfile.ZipFile, member: str):
    for feature in json.loads(archive.read(member))["features"]:
        yield feature["properties"], feature["geometry"]


def _text(value) -> str | None:
    return str(value).strip() or None if value is not None else None


def _price(value, scale: int) -> int | None:
    text = (_text(value) or "").replace(",", "")
    return int(text) * scale if text else None


def _lines(geometries: list[dict], crs: str, tky2jgd_parameters: str = "") -> list[str]:
    """Shapes as WKT in longitude and latitude. tky2jgd_parameters names the file in items/
    that converts a source on the old Japanese datum."""
    import numpy as np
    import pyproj
    import shapely
    from shapely.geometry import shape

    shapes = [shape(g) for g in geometries]
    if any(s.geom_type not in ("LineString", "MultiLineString") or not s.length > 0 for s in shapes):
        raise ValueError("A roadside value shape is not a line with length")
    source, target = pyproj.CRS.from_user_input(crs), pyproj.CRS.from_epsg(4326)
    if tky2jgd_parameters or not source.equals(target, ignore_axis_order=True):
        to_degrees = (tky2jgd.transformer(source, (ITEMS / tky2jgd_parameters).read_bytes()) if tky2jgd_parameters
                      else pyproj.Transformer.from_crs(source, target, always_xy=True).transform)
        shapes = shapely.transform(shapes, lambda c: np.column_stack(to_degrees(c[:, 0], c[:, 1])))
    return list(shapely.to_wkt(shapes, rounding_precision=7))


def records(entry: dict, data: bytes, names: list[str]) -> judge.Result:
    if hashlib.sha256(data).hexdigest() != entry["sha256"]:
        raise ValueError(f"Roadside value source checksum changed: {entry['url']}")
    found = []
    with zipfile.ZipFile(io.BytesIO(data), metadata_encoding="cp932") as archive:
        for layer in entry["layers"]:
            members = [n for n in archive.namelist() if n.lower().endswith(layer["member"].lower())]
            if len(members) != 1:
                raise ValueError(f"Expected one {layer['member']} in {entry['url']}")
            read = _geojson_features if members[0].lower().endswith(".geojson") else _shapefile_features
            found.extend((layer, *feature) for feature in read(archive, members[0]))
    rows, geometries = [], []
    for layer, record, geometry in found:
        price = _price(record.get(layer["price"]), layer.get("price_scale", 1))
        if price is None and layer.get("skip_unpriced"):
            continue
        if price is None or price <= 0:
            raise ValueError(f"A line without a positive price in {entry['url']}: {record}")
        if "publisher" in layer and any(_text(record.get(k)) != v for k, v in layer["publisher"].items()):
            raise ValueError(f"A line of another publisher in {entry['url']}: {record}")
        line_id = _text(record.get(layer["line_id"])) if "line_id" in layer else None
        flag = layer.get("land_readjustment", False)
        rows.append(dict.fromkeys(names) | {
            "local_government_code": entry["lg_code"],
            "fiscal_year": entry["fiscal_year"],
            "price_survey_date": entry["price_survey_date"],
            "adjustment_date": entry.get("adjustment_date"),
            "road_number": _text(record.get(layer["road_number"])) if "road_number" in layer else None,
            "line_id": layer.get("line_id_prefix", "") + line_id if line_id else None,
            "price": price,
            "is_land_readjustment": _text(record.get(flag)) == "1" if isinstance(flag, str) else flag,
            "source_license": entry["license"],
            "_fixes": [],
        })
        geometries.append(geometry)
    if not rows or len(rows) != entry["expected_rows"]:
        raise ValueError(f"Unexpected roadside value row count ({len(rows)}): {entry['url']}")
    for row, wkt in zip(rows, _lines(geometries, entry["crs"], entry.get("tky2jgd_parameters", ""))):
        row["geometry"] = wkt
    return judge.Result([], names, rows)
