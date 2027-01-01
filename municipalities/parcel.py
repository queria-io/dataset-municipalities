"""Read and judge a parcel map (地番参考図): every parcel's shape and 地番, as GIS data.

There is no national definition of the file, so the judgement is whether the file is
GIS data (Shapefile or GeoJSON), whether its terms allow use, and whether it has the
columns of the town and the 地番. Shapes are returned as WKT in longitude and latitude.
"""

import csv
import hashlib
import io
import itertools
import json
import math
import re
import struct
import tempfile
import unicodedata
import zipfile
from dataclasses import replace
from itertools import islice
from pathlib import Path, PureWindowsPath

from municipalities.judge import Issue, Result

VECTOR = ("ZIP", "7Z", "SHP", "GEOJSON")
# Column names publishers use, in the order they are tried
TOWN = ["町字", "町字名", "AZANAME", "大字名", "町丁目名", "町名", "ooaza", "azastring", "大字コード"]
CHIBAN = ["地番", "表示地番", "表示文字列", "Chiban", "CHIBAN", "chibanstring", "chibanstri", "TXTCD"]
DASHES = re.compile(r"[‐‑‒–—―−－ｰ]")
# The plane rectangular zone most of each prefecture uses (Hokkaido spans three: not guessed)
ZONE = {"02": 10, "03": 10, "04": 10, "05": 10, "06": 10, "07": 9, "08": 9, "09": 9, "10": 9,
        "11": 9, "12": 9, "13": 9, "14": 9, "15": 8, "16": 7, "17": 7, "18": 6, "19": 8, "20": 8,
        "21": 7, "22": 8, "23": 7, "24": 6, "25": 6, "26": 6, "27": 6, "28": 5, "29": 6, "30": 6,
        "31": 5, "32": 3, "33": 5, "34": 3, "35": 3, "36": 4, "37": 4, "38": 4, "39": 4, "40": 2,
        "41": 2, "42": 1, "43": 2, "44": 2, "45": 2, "46": 2, "47": 15}


def zone_crs(lg_code: str) -> str:
    """JGD2011's plane rectangular zone of the prefecture, as an EPSG code ('' when unknown)."""
    zone = ZONE.get(lg_code[:2])
    return f"EPSG:{6668 + zone}" if zone else ""


def license_issue(license: str) -> Issue | None:
    """An issue when the catalog's license does not let the rows be gathered into a CC BY dataset:
    share-alike, non-commercial or no-derivatives terms, or no license given."""
    key = re.sub(r"[\s_.\-]", "", unicodedata.normalize("NFKC", license)).lower()
    if key in ("", "none", "notspecified", "other"):
        return Issue("license_unknown", original="記載なし")
    if any(t in key.removeprefix("ccby") for t in ("sa", "nc", "nd")) and key.startswith("ccby"):
        return Issue("license_restricted", original=license)
    if key.startswith(("ccby", "cc0", "odcby", "pdl", "公共データ利用規約")):
        return None
    return Issue("license_unknown", original=license)


def normalize_chiban(value: str) -> str:
    return DASHES.sub("-", re.sub(r"\s", "", unicodedata.normalize("NFKC", value)))


def _column(names: list[str], candidates: list[str]) -> str | None:
    by_normal = {unicodedata.normalize("NFKC", n).lower(): n for n in names}
    return next((by_normal[c.lower()] for c in candidates if c.lower() in by_normal), None)


def _shape_geometry(shape, skip_invalid_geometry: bool) -> dict | None:
    if shape is None or not shape.points:
        return None
    # A polygon made only of one-point parts has no boundary and pyshp cannot
    # orient its rings. Keep its attributes so numbered rows can be audited.
    if (skip_invalid_geometry and len(shape.parts) == len(shape.points)
            and shape.shapeTypeName.startswith("POLYGON")):
        return None
    return shape.__geo_interface__


def _indexed_shape_records(path: Path, reader, skip_invalid_geometry: bool) -> list[tuple[list, dict | None]]:
    """Read indexed records when pyshp rejects a polygon with zero parts and points."""
    import shapefile

    index = path.with_suffix(".shx").read_bytes()
    rows = []
    with path.open("rb") as shp:
        for record in reader.iterRecords():
            try:
                geometry = reader.shape(record.oid)
            except shapefile.ShapefileException:
                # SHX entries are 8 bytes: offset and record length, both in 16-bit words.
                position = 100 + 8 * record.oid
                offset, length = struct.unpack_from(">II", index, position)
                shp.seek(2 * offset)
                header = shp.read(8)
                body = shp.read(44)
                if (len(header) != 8 or len(body) != 44 or length != 22
                        or struct.unpack(">II", header)[1] != length
                        or struct.unpack_from("<I", body)[0] != shapefile.POLYGON
                        or struct.unpack_from("<II", body, 36) != (0, 0)):
                    raise
                geometry = None
            rows.append((list(record), _shape_geometry(geometry, skip_invalid_geometry)))
    return rows


def _records_shp(path: Path, skip_invalid_geometry: bool = False) -> tuple[list[str], list[tuple[list, dict | None]], str]:
    """Fields, (record, geometry) pairs and the .prj text of a Shapefile."""
    import shapefile

    for encoding in ("utf-8", "cp932"):
        try:
            with shapefile.Reader(str(path), encoding=encoding) as r:
                names = [f[0] for f in r.fields[1:]]
                try:
                    rows = [
                        (list(sr.record), _shape_geometry(sr.shape, skip_invalid_geometry))
                        for sr in r.iterShapeRecords()
                    ]
                except shapefile.ShapefileException:
                    if not path.with_suffix(".shx").is_file():
                        raise
                    rows = _indexed_shape_records(path, r, skip_invalid_geometry)
            break
        except (UnicodeDecodeError, shapefile.ShapefileException):
            if encoding == "cp932":
                raise
    return names, rows, _shapefile_projection(path)


def _shapefile_projection(path: Path) -> str:
    prj_file = path.with_suffix(".prj")
    if not prj_file.is_file():
        prj_file = path.with_suffix(".PRJ")
    projection = ""
    if prj_file.exists():
        raw_projection = prj_file.read_bytes()
        for encoding in ("utf-8-sig", "cp932"):
            try:
                projection = raw_projection.decode(encoding)
                break
            except UnicodeDecodeError:
                continue
        else:
            projection = raw_projection.decode("utf-8", errors="replace")
    return projection


def _records_geojson(data: bytes) -> tuple[list[str], list[tuple[list, dict]], str]:
    doc = json.loads(data)
    features = doc.get("features") or []
    names = list(dict.fromkeys(k for f in features for k in (f.get("properties") or {})))
    rows = [([(f.get("properties") or {}).get(n) for n in names], f.get("geometry")) for f in features]
    crs = ((doc.get("crs") or {}).get("properties") or {}).get("name", "")
    return names, rows, crs or "EPSG:4326"


def _layers(data: bytes, format: str, workdir: Path, layer: str = "", *,
            skip_invalid_geometry: bool = False) -> list[tuple[list[str], list, str]]:
    """Every layer of the file: a GeoJSON, a Shapefile, or a ZIP of them."""
    if format == "GEOJSON" and data[:2] != b"PK":
        return [_records_geojson(data)]
    return [_records_shp(p, skip_invalid_geometry) if p.suffix.lower() == ".shp" else _records_geojson(p.read_bytes())
            for p in _extract_layers(data, format, workdir, layer)]


def _extract_layers(data: bytes, format: str, workdir: Path, layer: str) -> list[Path]:
    if format == "7Z":
        import py7zr

        extensions = {".shp", ".shx", ".dbf", ".prj", ".cpg", ".geojson", ".json"}
        with py7zr.SevenZipFile(io.BytesIO(data)) as archive:
            members = [
                entry.filename
                for entry in archive.list()
                if entry.is_file and not entry.is_symlink
                and Path(entry.filename).suffix.lower() in extensions
                and (not layer or Path(entry.filename).stem == layer)
            ]
            archive.extract(workdir, targets=members)
    else:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            # Some archives store the member path with Windows separators.
            members = ([name for name in archive.namelist() if PureWindowsPath(name).stem == layer]
                       if layer else None)
            archive.extractall(workdir, members)
        if members == [] and not layer.isascii():
            # Some Japanese publishers put CP932 member names in ZIPs without the UTF-8 flag.
            with zipfile.ZipFile(io.BytesIO(data), metadata_encoding="cp932") as archive:
                members = [name for name in archive.namelist() if PureWindowsPath(name).stem == layer]
                archive.extractall(workdir, members)
    return sorted(p for p in workdir.rglob("*") if p.suffix.lower() in (".shp", ".geojson", ".json"))


def _repair_self_touching_rings(shapes: list) -> dict[int, object]:
    """Split self-touching rings into a shell and holes when their boundary and area agree."""
    import shapely

    repairs = {}
    for i, reason in enumerate(shapely.is_valid_reason(shapes)):
        if not reason or not reason.startswith("Ring Self-intersection"):
            continue
        geometry = shapes[i]
        if geometry.geom_type != "Polygon":
            continue
        candidate = shapely.make_valid(geometry)
        if (candidate.geom_type == "Polygon" and candidate.is_valid
                and candidate.boundary.equals(geometry.boundary)
                and math.isclose(candidate.area, geometry.area, rel_tol=1e-12)):
            repairs[i] = candidate
    return repairs


def _repair_nested_shells(shapes: list) -> dict[int, object]:
    """Interpret enclosed shells as holes when every original edge is preserved."""
    import shapely

    repairs = {}
    for i, reason in enumerate(shapely.is_valid_reason(shapes)):
        if not reason or not reason.startswith("Nested shells"):
            continue
        geometry = shapes[i]
        candidate = shapely.build_area(geometry.boundary)
        if (candidate.geom_type in ("Polygon", "MultiPolygon") and not candidate.is_empty
                and candidate.is_valid and candidate.boundary.equals(geometry.boundary)):
            repairs[i] = candidate
    return repairs


def _remove_degenerate_holes(shapes: list) -> dict[int, object]:
    """Remove only interior rings with fewer than three distinct vertices."""
    from shapely.geometry import Polygon

    repairs = {}
    for i, geometry in enumerate(shapes):
        if geometry is None or geometry.geom_type != "Polygon" or not geometry.interiors:
            continue
        retained = [ring for ring in geometry.interiors if len(set(ring.coords)) >= 3]
        if len(retained) == len(geometry.interiors):
            continue
        candidate = Polygon(geometry.exterior, retained)
        if candidate.is_valid and math.isclose(candidate.area, geometry.area, rel_tol=1e-12):
            repairs[i] = candidate
    return repairs


def _to_wgs84(geometries: list[dict | None], crs: str, layout: dict) -> tuple[list[str], dict[int, str]]:
    import numpy as np
    import pyproj
    import shapely
    from shapely.geometry import shape

    shapes = [shape(g) if g and g.get("coordinates") else None for g in geometries]
    if grid_size := layout.get("source_coordinate_grid"):
        shapes = shapely.set_precision(shapes, grid_size, mode="pointwise")
    source = pyproj.CRS.from_user_input(crs)
    target = pyproj.CRS.from_epsg(4326)
    transform = (None if source.equals(target, ignore_axis_order=True)
                 else pyproj.Transformer.from_crs(source, target, always_xy=True).transform)
    parameters = layout.get("patchjgd_parameters")
    if parameters:
        from municipalities import patchjgd

        transform = patchjgd.transformer(source, parameters)
    precision = layout.get("wkt_precision", 7)

    def convert(coordinates):
        return np.column_stack(transform(coordinates[:, 0], coordinates[:, 1]))

    def to_wkt(geometry):
        if geometry is None:
            return ""
        if transform is not None:
            geometry = shapely.transform(geometry, convert)
        return shapely.to_wkt(geometry, rounding_precision=precision)

    if parameters:
        transformed = shapely.transform(shapes, convert)
        wkt = [value or "" for value in shapely.to_wkt(transformed, rounding_precision=precision)]
    else:
        wkt = [to_wkt(geometry) for geometry in shapes]
    repaired = {}
    repairs = []
    if layout.get("repair_self_touching_rings"):
        repairs.append(("parcel_ring_repaired", _repair_self_touching_rings(shapes)))
    if layout.get("repair_nested_shells"):
        repairs.append(("parcel_nested_shell_repaired", _repair_nested_shells(shapes)))
    if layout.get("remove_degenerate_holes"):
        repairs.append(("parcel_degenerate_hole_removed", _remove_degenerate_holes(shapes)))
    for label, candidates in repairs:
        for i, candidate in candidates.items():
            fixed_wkt = to_wkt(candidate)
            if shapely.from_wkt(fixed_wkt).is_valid:
                wkt[i] = fixed_wkt
                repaired[i] = label
    if layout.get("require_valid_source_geometry"):
        for i in np.flatnonzero(~shapely.is_valid(shapes)):
            if i not in repaired:
                wkt[i] = ""
    return wkt, repaired


def _degrees(geometries: list[dict]) -> bool:
    """Whether the coordinates look like longitude and latitude rather than metres."""
    from shapely.geometry import shape

    sample = [shape(g).centroid for g in geometries[:100] if g and g.get("coordinates")]
    return bool(sample) and all(abs(p.x) <= 180 and abs(p.y) <= 90 for p in sample)


def _polygons(rows: list[tuple[list, dict]]) -> bool:
    return any((g or {}).get("type") in ("Polygon", "MultiPolygon") for _, g in rows[:100])


def _text(value) -> str:
    if isinstance(value, float) and value.is_integer():
        value = int(value)
    return "" if value is None else str(value).strip()


def _code(value) -> str:
    return unicodedata.normalize("NFKC", _text(value))


def _town_key(row: list, indexes: list[int], code_width: int = 0) -> str | tuple[str, ...]:
    parts = tuple(_code(row[index]) for index in indexes)
    if code_width:
        parts = tuple(value.zfill(code_width) if value.isdecimal() else value for value in parts)
    return parts[0] if len(parts) == 1 else parts


def _chiban_text(
    record: list, indexes: list[int], keep_empty_components: bool = False, empty_value: str = "",
) -> str:
    parts = [_text(record[i]) for i in indexes]
    if keep_empty_components:
        parts = ["" if part == empty_value else part for part in parts]
        end = max((i for i, part in enumerate(parts, 1) if part), default=0)
        return "-".join(parts[:end])
    return "-".join(p for p in parts if p not in ("", "0")) if len(parts) > 1 else parts[0]


def _main_number(value: str, reference: object) -> str:
    """The leading number of the reference, for a parcel number that starts at its branch number."""
    match = re.match(r"\d+", normalize_chiban(_text(reference))) if value.startswith("-") else None
    return match[0] if match else ""


def _has_parcel_number(value: str, non_parcel_prefixes: tuple[str, ...]) -> bool:
    return bool(re.search(r"\d", value)) and not value.startswith(non_parcel_prefixes)


def _join_parcel_labels_by_key(
    parcel_fields: list[str], parcel_rows: list, label_fields: list[str], label_rows: list, layout: dict
) -> list[tuple[list, dict | None]]:
    """Use the publisher's parcel key where annotation points can be displaced."""
    key_column = layout["point_join_key"]
    parcel_index = parcel_fields.index(key_column)
    label_index = label_fields.index(key_column)
    town = layout.get("town_code") or _column(label_fields, TOWN)
    town_columns = [town] if isinstance(town, str) else town or []
    value_indexes = [label_fields.index(field) for field in town_columns + layout["chiban"]]
    parcel_keys = [_code(record[parcel_index]) for record, _ in parcel_rows]
    needed = set(parcel_keys)
    if "" in needed:
        raise ValueError("A parcel has no join key")

    labels = {}
    for record, _ in label_rows:
        key = _code(record[label_index])
        if key not in needed:
            continue
        values = tuple(_code(record[i]) for i in value_indexes)
        existing_values, _ = labels.setdefault(key, (values, record))
        if existing_values != values:
            raise ValueError(f"Conflicting town or parcel numbers for key {key}")
    if missing := needed - labels.keys():
        raise ValueError(f"No parcel label for {len(missing)} distinct keys")
    return [(labels[key][1], geometry) for key, (_, geometry) in zip(parcel_keys, parcel_rows)]


def _join_parcel_table(data: bytes, format: str, workdir: Path, layout: dict) -> tuple[list[str], list, str]:
    """Join each official lot label to its polygon, including multiple labels on one polygon."""
    from municipalities import read

    table = layout["parcel_label_table"]
    [(fields, shape_rows, crs)] = _layers(data, format, workdir, layout["layer"])
    shape_key_column = fields.index(table["key"])
    geometries = {}
    for row, geometry in shape_rows:
        key = _code(row[shape_key_column])
        if not key or key in geometries:
            raise ValueError(f"Empty or duplicate parcel shape key: {key!r}")
        geometries[key] = geometry

    data = zip_member(data, table["member"])
    header, *records = read.read(data, "CSV", quotechar=table.get("quotechar", '"')).rows
    town_column, number_column = layout["town_code"], layout["chiban"][0]
    key_index, town_index, number_index = (header.index(field) for field in (table["key"], town_column, number_column))
    seen = set()
    used_keys = set()
    rows = []
    for record in records:
        key = _code(record[key_index])
        number = record[number_index]
        town = record[town_index]
        if not layout.get("town_code_prefix_width"):
            town, separator, suffix = town.partition("-")
            if not separator or suffix != number:
                raise ValueError(f"Invalid parcel label for shape key {key!r}")
        if key not in geometries or not town:
            raise ValueError(f"Invalid parcel label for shape key {key!r}")
        label_key = (key, town, number)
        if label_key in seen:
            raise ValueError(f"Duplicate parcel label for shape key {key!r}")
        seen.add(label_key)
        used_keys.add(key)
        rows.append(([town, number], geometries[key]))
    if missing := geometries.keys() - used_keys:
        raise ValueError(f"No parcel label for {len(missing)} distinct keys")
    return [town_column, number_column], rows, crs


def _join_parcel_access_table(
    data: bytes, format: str, workdir: Path, layout: dict
) -> tuple[list[str], list, str]:
    """Use the publisher's parcel IDs to attach the Access table's lot labels."""
    from access_parser import AccessParser

    table = layout["parcel_access_table"]
    [(fields, shape_rows, crs)] = _layers(data, format, workdir, layout["layer"])
    key_name = table["key"]
    key_index = fields.index(key_name)
    geometries = {}
    for record, geometry in shape_rows:
        key = _code(record[key_index])
        if not key or key in geometries:
            raise ValueError(f"Empty or duplicate parcel shape key: {key!r}")
        geometries[key] = geometry

    database = workdir / "labels.mdb"
    database.write_bytes(zip_member(data, table["member"]))
    attrs = AccessParser(str(database)).parse_table(table["table"])
    label_fields = [*layout["town_code"], *layout["chiban"]]
    joined, used_keys, seen = [], set(), set()
    for raw_key, *values in zip(*(attrs[name] for name in [key_name, *label_fields]), strict=True):
        key = _code(raw_key)
        if key not in geometries:
            raise ValueError(f"Parcel attribute has no polygon: {key!r}")
        used_keys.add(key)
        label = (key, *values)
        if label in seen:
            continue
        seen.add(label)
        joined.append((values, geometries[key]))
    if missing := geometries.keys() - used_keys:
        raise ValueError(f"No parcel attributes for {len(missing)} distinct keys")
    return label_fields, joined, crs


def _join_parcel_points(
    data: bytes, format: str, workdir: Path, layout: dict
) -> tuple[list[str], list[tuple[list, dict]], str]:
    """Attach numbered point records to the polygons that uniquely contain them."""
    import pyproj
    from shapely import STRtree
    from shapely.geometry import shape

    [(parcel_fields, parcel_rows, parcel_prj)] = _layers(data, format, workdir / "parcels", layout["layer"])
    [(fields, point_rows, point_prj)] = _layers(data, format, workdir / "points", layout["point_layer"])
    if not parcel_prj or not point_prj or not pyproj.CRS(parcel_prj).equals(pyproj.CRS(point_prj)):
        raise ValueError("Parcel and point layers must declare the same coordinate system")
    if not _polygons(parcel_rows):
        raise ValueError("Parcel layer has no polygons")
    if layout.get("point_join_key"):
        rows = _join_parcel_labels_by_key(parcel_fields, parcel_rows, fields, point_rows, layout)
        return fields, rows, parcel_prj

    indexes = [fields.index(column) for column in layout["chiban"]]
    prefixes = tuple(layout.get("non_parcel_prefixes", ()))
    labels = [
        (record, shape(geometry))
        for record, geometry in point_rows
        if _has_parcel_number(normalize_chiban(_chiban_text(record, indexes)), prefixes)
    ]
    if not labels or any(point.geom_type != "Point" or point.is_empty for _, point in labels):
        raise ValueError("Numbered parcel labels must be nonempty points")

    geometries = [geometry for _, geometry in parcel_rows]
    tree = STRtree([shape(g) if g and g.get("coordinates") else None for g in geometries])
    point_indexes, parcel_indexes = tree.query([point for _, point in labels], predicate="within")
    if len(set(point_indexes)) != len(labels) or len(point_indexes) != len(labels):
        raise ValueError("A numbered point does not lie strictly within exactly one parcel")
    if len(set(parcel_indexes)) != len(parcel_indexes):
        raise ValueError("Multiple numbered points lie in the same parcel")
    return fields, [(labels[i][0], geometries[j]) for i, j in zip(point_indexes, parcel_indexes)], parcel_prj


def _join_parcel_leaders(
    data: bytes, format: str, workdir: Path, crs: str, layout: dict,
) -> tuple[list[str], list[tuple[list, dict]], str]:
    """Use directed leader endpoints and keep unambiguous parcel labels."""
    from collections import Counter, defaultdict

    import pyproj
    from shapely import STRtree, union_all
    from shapely.geometry import Point, shape

    def read_layer(key: str) -> tuple[list[str], list]:
        [(fields, rows, projection)] = _layers(data, format, workdir / key, layout[key])
        if projection and not pyproj.CRS(projection).equals(pyproj.CRS(crs)):
            raise ValueError(f"Unexpected coordinate system: {layout[key]}")
        return fields, rows

    if not crs:
        raise ValueError("Parcel leaders require an explicitly verified coordinate system")
    _, parcel_rows = read_layer("layer")
    fields, label_rows = read_layer("point_layer")
    _, leader_rows = read_layer("point_leader_layer")
    _, linked_rows = read_layer("point_link_layer")
    town_fields, town_rows = read_layer("parcel_town_layer")

    parcel_shapes = [shape(g) for _, g in parcel_rows]
    points = [shape(g) for _, g in label_rows]
    coordinates = [tuple(point.coords[0]) for point in points]
    annotation_counts = Counter(coordinates)
    anchors = {}
    for _, geometry in leader_rows:
        leader = shape(geometry)
        parcel_end, label_end = tuple(leader.coords[0]), tuple(leader.coords[-1])
        if annotation_counts[label_end] != 1 or label_end in anchors or annotation_counts[parcel_end]:
            raise ValueError("A parcel leader does not have one unambiguous annotation endpoint")
        anchors[label_end] = Point(parcel_end)

    parcel_tree = STRtree(parcel_shapes)
    label_indexes, parcel_indexes = parcel_tree.query(
        [anchors.get(xy, point) for xy, point in zip(coordinates, points, strict=True)], predicate="within",
    )
    if len(label_indexes) != len(points) or len(set(label_indexes)) != len(points):
        raise ValueError("A parcel label or leader origin is not in exactly one parcel")

    linked = set()
    for _, geometry in linked_rows:
        connector = shape(geometry)
        for end in (connector.coords[0], connector.coords[-1]):
            linked.update(int(i) for i in parcel_tree.query(Point(end), predicate="intersects"))

    number_column, = layout["chiban"]
    number_index = fields.index(number_column)
    labels_by_parcel = defaultdict(set)
    for label_index, parcel_index in zip(label_indexes, parcel_indexes, strict=True):
        record, _ = label_rows[label_index]
        labels_by_parcel[int(parcel_index)].add(normalize_chiban(_text(record[number_index])))

    code_column = layout["town_code"]
    code_index = town_fields.index(code_column)
    town_pieces = defaultdict(list)
    for record, geometry in town_rows:
        town_pieces[_code(record[code_index])].append(shape(geometry))
    town_codes = list(town_pieces)
    town_tree = STRtree([union_all(town_pieces[code]) for code in town_codes])
    number_pattern = re.compile(layout["parcel_number_pattern"])
    key_counts = Counter()
    candidates = []
    for parcel_index, labels in sorted(labels_by_parcel.items()):
        numbers = [label for label in labels if number_pattern.fullmatch(label)]
        polygon = parcel_shapes[parcel_index]
        if not numbers or not polygon.is_valid:
            continue
        town_hits = town_tree.query(polygon, predicate="covered_by")
        # A label on a parcel that crosses a town boundary is ambiguous in every town it overlaps.
        possible_towns = town_hits if len(town_hits) == 1 else [
            i for i in town_tree.query(polygon, predicate="intersects")
            if polygon.intersection(town_tree.geometries[i]).area > 0
        ]
        names = {layout["towns"].get(town_codes[i]) for i in possible_towns}
        key_counts.update((name, number) for name in names if name for number in numbers)
        if parcel_index not in linked and len(labels) == 1 and len(town_hits) == 1:
            code = town_codes[town_hits[0]]
            name = layout["towns"].get(code)
            if name:
                candidates.append((code, name, numbers[0], parcel_rows[parcel_index][1]))

    # No sub-town code is associated with these labels.
    unverified = {tuple(pair) for pair in layout.get("unverified_parcel_labels", [])}
    rows = [([code, number], geometry) for code, name, number, geometry in candidates
            if key_counts[name, number] == 1 and (name, number) not in unverified]
    return [code_column, number_column], rows, crs


def _join_parcel_town_polygons(
    data: bytes, format: str, workdir: Path, crs: str, layout: dict,
) -> tuple[list[str], list[tuple[list, dict]], str]:
    """Find the one town that covers each numbered parcel in the source CRS."""
    from collections import defaultdict

    import pyproj
    from shapely import STRtree, union_all
    from shapely.geometry import shape

    expected_epsg = pyproj.CRS(crs).to_epsg() if crs else None
    if expected_epsg is None:
        raise ValueError("Parcel town polygons require a verified EPSG coordinate system")

    def read_layer(layer: str) -> tuple[list[str], list]:
        [(fields, rows, projection)] = _layers(data, format, workdir / layer, layer)
        if not projection or pyproj.CRS(projection).to_epsg() != expected_epsg:
            raise ValueError(f"Unexpected coordinate system: {layer}")
        return fields, rows

    town_spec = layout["parcel_town_polygons"]
    town_fields, town_rows = read_layer(town_spec["layer"])
    code_index = town_fields.index(town_spec["code"])
    name_index = town_fields.index(layout["town_code"])
    town_pieces = defaultdict(list)
    names = {}
    for record, geometry in town_rows:
        code, name = _code(record[code_index]), _text(record[name_index])
        if not code and not name:
            continue
        if not code or not name or names.setdefault(code, name) != name:
            raise ValueError("A town polygon has a missing or conflicting name")
        town_pieces[code].append(shape(geometry))
    town_codes = list(town_pieces)
    town_tree = STRtree([union_all(town_pieces[code]) for code in town_codes])

    fields, parcel_rows = read_layer(layout["layer"])
    number_column, = layout["chiban"]
    number_index = fields.index(number_column)
    id_indexes = [fields.index(name) for name in town_spec["identity"]]
    unnumbered = [(fields.index(key), value) for key, value in town_spec["unnumbered"].items()]
    seen = {}
    output = []
    for record, geometry in parcel_rows:
        if all(_text(record[index]) == sentinel for index, sentinel in unnumbered):
            continue
        number = _text(record[number_index])
        identity = tuple(_text(record[index]) for index in id_indexes)
        polygon = shape(geometry)
        if not number or not all(identity) or not polygon.is_valid or polygon.is_empty:
            raise ValueError(f"A numbered parcel has missing or invalid source data: {identity!r}")
        value = number, polygon.wkb
        if identity in seen:
            if seen[identity] != value:
                raise ValueError(f"A parcel identity points to different source rows: {identity!r}")
            continue
        seen[identity] = value
        hits = town_tree.query(polygon, predicate="covered_by")
        if len(hits) != 1:
            raise ValueError(f"Parcel {identity!r} is not covered by exactly one town")
        output.append(([names[town_codes[hits[0]]], number], geometry))
    return [layout["town_code"], number_column], output, crs


def _offset_annotation_points(label_rows: list, leader_rows: list, distance: int, angle_field: int | None):
    """Recover label anchors and require one exact association per directed leader."""
    from collections import defaultdict
    from math import cos, radians, sin

    from shapely.geometry import Point, shape

    points = []
    by_anchor = defaultdict(list)
    for index, (record, geometry) in enumerate(label_rows):
        x, y = shape(geometry).coords[0]
        angle = radians(record[angle_field]) if angle_field is not None else 0
        anchor = (round(x + distance * sin(angle), 3), round(y - distance * cos(angle), 3))
        points.append(Point(anchor))
        by_anchor[anchor].append(index)
    assigned = set()
    for _, geometry in leader_rows:
        origin, label_end = shape(geometry).coords
        indexes = by_anchor[tuple(round(value, 3) for value in label_end)]
        if len(indexes) != 1 or indexes[0] in assigned:
            raise ValueError("An offset leader must match exactly one previously unassigned label")
        index = indexes[0]
        assigned.add(index)
        points[index] = Point(origin)
    return points


def _unique_point_assignments(points: list, polygons: list) -> dict[int, int]:
    from collections import Counter

    from shapely import STRtree

    positions, areas = STRtree(polygons).query(points, predicate="within")
    counts = Counter(positions)
    return {int(p): int(a) for p, a in zip(positions, areas, strict=True) if counts[p] == 1}


def judge_parcel_annotation_archives(
    item: dict, data: bytes, annotations: bytes, leaders: bytes,
    publisher: str, crs: str, layout: dict,
) -> Result:
    """Read a polygon archive and two companion archives linked by annotation ID."""
    from collections import defaultdict

    import numpy as np
    import pyproj
    import shapefile
    import shapely
    from shapely.geometry import Point, shape

    def verify_projection(projection: str, layer: str) -> None:
        if not projection or pyproj.CRS(projection).to_epsg() != pyproj.CRS(crs).to_epsg():
            raise ValueError(f"Unexpected coordinate system for {layer}")

    def read_labels(archive: bytes, layer: str) -> tuple[list[str], list]:
        [(fields, rows, projection)] = _layers(archive, "ZIP", workdir / layer, layer)
        verify_projection(projection, layer)
        return fields, rows

    annotation_key = layout["point_leader_key"]
    town_column = layout["town_code"]
    number_column, = layout["chiban"]
    with tempfile.TemporaryDirectory() as tmp:
        workdir = Path(tmp)
        layer = layout["layer"]
        [path] = _extract_layers(data, "ZIP", workdir / layer, layer)
        verify_projection(_shapefile_projection(path), layer)
        # Keep the compact GEOS shapes for the spatial index, without retaining
        # all Python coordinate tuples of the Shapefile at the same time.
        with shapefile.Reader(str(path)) as reader:
            polygons = np.array([
                shape(geometry) if (geometry := _shape_geometry(entry, True)) else None
                for entry in reader.iterShapes()
            ], dtype=object)
        fields, records = read_labels(annotations, layout["point_layer"])
        key_index = fields.index(annotation_key)
        town_index = fields.index(town_column)
        number_index = fields.index(number_column)
        labels = {
            record[key_index]: (shape(geometry), record[town_index], record[number_index])
            for record, geometry in records
        }
        if len(labels) != len(records) or None in labels:
            raise ValueError("Missing or repeated parcel annotation ID")
        del records

        leader_fields, leader_rows = read_labels(leaders, layout["point_leader_layer"])
        leader_index = leader_fields.index(annotation_key)
        directed = {}
        for record, geometry in leader_rows:
            key = record[leader_index]
            if key in directed or key not in labels:
                raise ValueError("Missing or repeated leader annotation ID")
            start, end = shape(geometry).coords
            if Point(end).distance(labels[key][0]) > layout["point_leader_tolerance"]:
                raise ValueError("A leader does not end at its annotation")
            directed[key] = Point(start)

    number_pattern = re.compile(layout["parcel_number_pattern"])
    town_names = layout["towns"]
    points, numbers = [], []
    for key, (point, code, raw_number) in labels.items():
        if not number_pattern.fullmatch(normalize_chiban(_text(raw_number))):
            continue
        if _code(code) not in town_names:
            raise ValueError(f"No town name for parcel town code {code!r}")
        points.append(directed.get(key, point))
        numbers.append([code, raw_number])

    valid = shapely.is_valid(polygons) & ~shapely.is_empty(polygons)
    usable = np.flatnonzero(valid)
    point_indexes, parcel_indexes = shapely.STRtree(polygons[usable]).query(points, predicate="within")
    multiplicity = np.bincount(point_indexes, minlength=len(points))
    parcel_labels = defaultdict(list)
    ambiguous = set()
    for i, j in zip(point_indexes, parcel_indexes, strict=True):
        parcel_index = usable[j]
        if multiplicity[i] == 1:
            parcel_labels[parcel_index].append(numbers[i])
        else:
            ambiguous.add(parcel_index)

    names = [c["name"] for c in item["columns"]]
    out, issues = [], []
    labeled = (
        (records[0], polygons[index].__geo_interface__)
        for index, records in sorted(parcel_labels.items()) if len(records) == 1 and index not in ambiguous
    )
    while batch := list(islice(labeled, 8192)):
        result = _judge_records(names, data, publisher, crs, layout, ([town_column, number_column], batch, crs))
        out.extend(result.rows)
        issues.extend(result.issues)
    combined = {}
    for issue in issues:
        key = (issue.label, issue.column)
        previous = combined.get(key)
        combined[key] = replace(issue, count=previous.count + issue.count) if previous else issue
    return Result(list(combined.values()), names, out)


def _join_offset_parcel_leaders(
    data: bytes, workdir: Path, crs: str, layout: dict,
) -> tuple[list[str], list[tuple[list, dict]], str]:
    """Join separate nested Shapefiles when map labels were displaced for display."""
    from collections import Counter, defaultdict

    import pyproj
    from shapely import STRtree
    from shapely.geometry import shape

    def read_layer(layer: str) -> tuple[list[str], list]:
        member = zip_member(data, f"{layer}.zip")
        [(fields, rows, projection)] = _layers(member, "ZIP", workdir / layer, layer)
        if not projection or pyproj.CRS(projection).to_epsg() != pyproj.CRS(crs).to_epsg():
            raise ValueError(f"Unexpected coordinate system for {layer}")
        return fields, rows

    _, parcel_rows = read_layer(layout["layer"])
    _, town_bounds = read_layer(layout["parcel_town_layer"])
    number_fields, numbers = read_layer(layout["point_layer"])
    _, number_leaders = read_layer(layout["point_leader_layer"])
    town_fields, towns = read_layer(layout["town_name_layer"])
    _, town_leaders = read_layer(layout["town_leader_layer"])
    number_column, = layout["chiban"]
    number_index = number_fields.index(number_column)
    town_column = layout["town_code"]
    town_index = town_fields.index(town_column)

    parcels = [shape(geometry) for _, geometry in parcel_rows]
    bounds = [shape(geometry) for _, geometry in town_bounds]
    parcel_points = _offset_annotation_points(
        numbers, number_leaders, layout["parcel_label_offset"], number_fields.index(layout["point_angle"]),
    )
    plot_matches = _unique_point_assignments(parcel_points, parcels)
    if len(plot_matches) != len(numbers):
        raise ValueError("A corrected annotation does not fall in exactly one parcel")
    town_points = _offset_annotation_points(towns, town_leaders, layout["town_label_offset"], None)
    names_by_town = defaultdict(set)
    for label, bound in _unique_point_assignments(town_points, bounds).items():
        names_by_town[bound].add(_text(towns[label][0][town_index]))

    labels_by_parcel = defaultdict(set)
    for label, parcel_index in plot_matches.items():
        labels_by_parcel[parcel_index].add(normalize_chiban(_text(numbers[label][0][number_index])))
    town_tree = STRtree(bounds)
    keys = Counter()
    candidates = []
    number_pattern = re.compile(layout["parcel_number_pattern"])
    for parcel_index, labels in sorted(labels_by_parcel.items()):
        polygon = parcels[parcel_index]
        town_hits = town_tree.query(polygon, predicate="covered_by")
        possible_towns = town_hits if len(town_hits) == 1 else town_tree.query(polygon, predicate="intersects")
        names = {name for index in possible_towns for name in names_by_town[int(index)] if name}
        numeric = {n for n in labels if number_pattern.fullmatch(n)}
        keys.update((name, number) for name in names for number in numeric)
        if len(town_hits) == len(names) == len(labels) == len(numeric) == 1 and polygon.is_valid:
            candidates.append((next(iter(names)), next(iter(numeric)), parcel_rows[parcel_index][1]))
    rows = [([name, number], geometry) for name, number, geometry in candidates if keys[name, number] == 1]
    return [town_column, number_column], rows, crs


def _polygonize_parcel_lines(
    data: bytes, format: str, workdir: Path, crs: str, layout: dict,
) -> tuple[list[str], list[tuple[list, dict]], str]:
    """Recover closed parcel faces and match unambiguous lot points or entire annotations."""
    from collections import Counter, defaultdict

    import numpy as np
    import shapely
    from shapely.geometry import mapping, shape

    [(_, boundary_rows, projection)] = _layers(data, format, workdir / "boundaries", layout["parcel_boundary_layer"])
    [(fields, label_rows, _)] = _layers(data, format, workdir / "labels", layout["layer"])
    boundaries = [shape(geometry) for _, geometry in boundary_rows]
    network = shapely.union_all(boundaries)
    closed, cuts, dangles, invalid = shapely.polygonize_full(shapely.get_parts(network))
    if not invalid.is_empty:
        raise ValueError("Parcel boundaries form invalid rings")
    faces = shapely.get_parts(closed)
    tree = shapely.STRtree(faces)

    # An unclosed line inside a polygon can be a boundary separating two parcels.
    incomplete = np.concatenate([shapely.get_parts(cuts), shapely.get_parts(dangles)])
    bits, nearby_faces = tree.query(incomplete, predicate="intersects")
    crossing_interior = shapely.relate_pattern(
        faces[nearby_faces], incomplete[bits], "T********",
    )
    incomplete_faces = set(nearby_faces[crossing_interior])

    town_columns = layout["town_code"]
    if isinstance(town_columns, str):
        town_columns = [town_columns]
    lot_columns = layout["chiban"]
    town_indexes = [fields.index(column) for column in town_columns]
    lot_indexes = [fields.index(column) for column in lot_columns]
    keep_empty_components = layout.get("chiban_keep_empty_components", False)
    label_geometries = [shape(geometry) for _, geometry in label_rows]
    label_indices, face_indices = tree.query(label_geometries, predicate="within")
    labels_by_face = defaultdict(set)
    for label_index, face_index in zip(label_indices, face_indices, strict=True):
        record, _ = label_rows[label_index]
        town = tuple(_text(record[index]) for index in town_indexes)
        number = normalize_chiban(_chiban_text(record, lot_indexes, keep_empty_components))
        labels_by_face[face_index].add((*town, number))
    counts = Counter(key for keys in labels_by_face.values() for key in keys)
    unverified = {tuple(key) for key in layout.get("unverified_parcel_labels", [])}
    rows = []
    lot_padding = [""] * (len(lot_columns) - 1)
    for index, keys in sorted(labels_by_face.items()):
        if len(keys) != 1 or index in incomplete_faces:
            continue
        key = next(iter(keys))
        if counts[key] == 1 and key not in unverified:
            rows.append(([*key, *lot_padding], mapping(faces[index])))
    return [*town_columns, *lot_columns], rows, projection or crs


def _repeated_town_columns(rows: list[list], code: str, name: str) -> list[list]:
    """Stack a code table whose headings repeat in side-by-side blocks."""
    header_index = next((i for i, row in enumerate(rows) if code in row and name in row), None)
    if header_index is None:
        raise ValueError("Town code and name headings are missing")
    fields = rows[header_index]
    code_cols = [i for i, col in enumerate(fields) if col == code]
    name_cols = [i for i, col in enumerate(fields) if col == name]
    if len(code_cols) != len(name_cols):
        raise ValueError("Repeated town code and name headings are unpaired")
    return [
        [row[i], row[j]]
        for row in rows[header_index + 1 :]
        for i, j in zip(code_cols, name_cols)
        if max(i, j) < len(row) and _text(row[i]) and _text(row[j])
    ]


def zip_member(data: bytes, name: str) -> bytes:
    """Read one named file by basename without extracting other members."""
    with zipfile.ZipFile(io.BytesIO(data), metadata_encoding="cp932") as archive:
        matches = [entry for entry in archive.infolist()
                   if not entry.is_dir() and Path(entry.filename).name == name]
        if len(matches) != 1:
            raise ValueError(f"Expected one ZIP member named {name}, got {len(matches)}")
        return archive.read(matches[0])


def town_names(data: bytes, format: str, code: str | list[str], name: str | list[str],
               member: str = "", layer: str = "", code_width: int = 0, *,
               sheet: str = "", repeated_columns: bool = False,
               quoted_lines: bool = False, field_names: list[str] | None = None,
               strict_codes: bool = False) -> dict[str | tuple[str, ...], str]:
    """Read a town lookup from a table, optionally stored inside the parcel ZIP."""
    from municipalities import read

    codes = [code] if isinstance(code, str) else code
    names = [name] if isinstance(name, str) else name
    if member:
        data = zip_member(data, member)

    if format in ("ZIP", "SHP"):
        with tempfile.TemporaryDirectory() as tmp:
            layers = _layers(data, format, Path(tmp), layer)
        fields, rows, _ = next(layer for layer in layers if set(codes + names) <= set(layer[0]))
        records = [record for record, _ in rows]
    elif repeated_columns:
        if len(codes) != 1 or len(names) != 1:
            raise ValueError("Repeating town tables support one code and one name column per block")
        fields = [codes[0], names[0]]
        records = _repeated_town_columns(read.read(data, format, sheet=sheet).rows, *fields)
    else:
        table = read.read(data, format, sheet=sheet)
        if quoted_lines:
            # The publisher quoted each entire CSV record as a single field.
            fields, *records = [next(csv.reader([line])) for (line,) in filter(None, table.rows)]
        elif field_names is not None:
            fields, records = field_names, table.rows
        else:
            fields, *records = table.rows
    indexes = [fields.index(column) for column in codes]
    name_indexes = [fields.index(column) for column in names]
    required_index = max(*indexes, *name_indexes)
    result = {}
    for record in records:
        if len(record) <= required_index:
            continue
        key = _town_key(record, indexes, code_width)
        value = "".join(_text(record[index]) for index in name_indexes)
        if key in result and result[key] != value and (strict_codes or len(codes) > 1 or code_width or repeated_columns):
            raise ValueError(f"Conflicting town names for code {key}")
        result[key] = value
    return result


def judge(item: dict, data: bytes, format: str, publisher: str, crs: str = "",
          layout: dict | None = None) -> Result:
    """Judge a published parcel map. crs is the source's coordinate system when its file has none.

    layout is for a map that writes the town as a code or splits the 地番 (items.yml layouts):
    town_code (the parcel layer's column), towns (code -> name), chiban (columns joined by '-').
    point_layer supplies the town and parcel number from points contained in the parcel layer.
    point_join_key uses a shared source attribute instead of containment for point labels.
    parcel_label_table joins source labels to polygons on the parcel identifier.
    town_code_prefix_width reads the first characters of a compound town code column.
    compound_town_code_widths zero-pads separate numeric codes and joins them for lookup.
    parcel_access_table joins a publisher-supplied Access label table on the parcel identifier.
    town_separator joins town name components when the source names them in separate columns.
    town_chome_without_separator omits that separator before a suffix ending in 丁目.
    chiban_zero_padding strips leading zeroes from components stored at a fixed width.
    chiban_prefix prepends a source column to the number without a separator.
    chiban_main_number names the column whose leading number completes a label that starts at the branch number.
    chiban_empty_value marks a source value as blank when preserving empty components.
    chiban_keep_empty_components preserves the separators for blank components before the last nonempty component.
    town_fallback fills blank towns by exact key for a specific source checksum.
    town_name_replacements maps exact source town names to verified spellings.
    town_chiban_separator splits a single field shared by town_code and chiban.
    town_from_chiban splits a town name immediately followed by a numeric parcel number.
    A source with self-touching rings can set repair_self_touching_rings in its layout.
    require_valid_source_geometry excludes unrepaired invalid inputs even if projection makes them valid.
    shapefile_batch_size limits memory for a single explicitly named polygon Shapefile.
    town_code_prefixes prepends a name chosen by a pattern on the town code, such as a former municipality.
    fixed_width_code splits one code column into named parts by width and keeps the rows whose parts match `keep`.
    shapefile_zero_width_text_fields lists empty DBF descriptors to remove in batch mode.
    source_coordinate_grid rounds vertices in the source CRS before validation and projection."""
    layout = layout or {}
    geometry_options = {"skip_invalid_geometry": True} if layout.get("skip_invalid_geometry") else {}
    names = [c["name"] for c in item["columns"]]
    if format not in VECTOR:
        return Result([Issue("not_vector", original=format or "不明")], names, [])
    with tempfile.TemporaryDirectory() as tmp:
        if "shapefile_batch_size" in layout:
            return _judge_shapefile_batches(data, format, Path(tmp), publisher, crs, layout, names)
        if layout.get("parcel_label_table"):
            layers = [_join_parcel_table(data, format, Path(tmp), layout)]
        elif layout.get("parcel_access_table"):
            layers = [_join_parcel_access_table(data, format, Path(tmp), layout)]
        elif layout.get("parcel_boundary_layer"):
            layers = [_polygonize_parcel_lines(data, format, Path(tmp), crs, layout)]
        elif layout.get("parcel_label_offset"):
            layers = [_join_offset_parcel_leaders(data, Path(tmp), crs, layout)]
        elif layout.get("point_leader_layer"):
            layers = [_join_parcel_leaders(data, format, Path(tmp), crs, layout)]
        elif layout.get("point_layer"):
            layers = [_join_parcel_points(data, format, Path(tmp), layout)]
        elif layout.get("parcel_town_polygons"):
            layers = [_join_parcel_town_polygons(data, format, Path(tmp), crs, layout)]
        else:
            layers = _layers(data, format, Path(tmp), layout.get("layer", ""), **geometry_options)
    # The layer of the parcels: has a 地番 column and polygons (not the points of the labels),
    # and the most features among those
    if split := layout.get("fixed_width_code"):
        has_chiban = lambda f: split["column"] in f  # noqa: E731
    elif "chiban" in layout:
        has_chiban = lambda f: set(layout["chiban"]) <= set(f)  # noqa: E731
    else:
        has_chiban = lambda f: _column(f, CHIBAN)  # noqa: E731
    usable = [(fields, rows, prj) for fields, rows, prj in layers if has_chiban(fields)]
    usable = [layer for layer in usable if _polygons(layer[1])] or usable
    if not usable:
        issue = Issue("other_format", count=2, original="0") if layers else Issue("not_vector", original=format)
        return Result([issue], names, [])
    selected = max(usable, key=lambda layer: len(layer[1]))
    return _judge_records(names, data, publisher, crs, layout, selected)


def _remove_zero_width_dbf_fields(path: Path, names: list[str]) -> None:
    """Remove named, empty descriptors from an extracted DBF, keeping all record bytes."""
    data = path.read_bytes()
    header_size, record_size = struct.unpack_from("<HH", data, 8)
    if not 33 <= header_size <= len(data) or (header_size - 33) % 32 or data[header_size - 1] != 13:
        raise ValueError("Unexpected DBF header")
    keep = []
    for offset in range(32, header_size - 1, 32):
        field = data[offset:offset + 32]
        if field[11] == ord("C") and field[16] == 0:
            name = field[:11].split(b"\0", 1)[0]
            if any(name == expected.encode("cp932") or name == expected.encode("utf-8") for expected in names):
                continue
        keep.append(field)
    if (header_size - 33) // 32 - len(keep) != len(names) or 1 + sum(field[16] for field in keep) != record_size:
        raise ValueError("Unexpected empty fields or record size in DBF")
    header = bytearray(data[:32])
    struct.pack_into("<H", header, 8, 33 + 32 * len(keep))
    path.write_bytes(bytes(header) + b"".join(keep) + data[header_size - 1:])


def _judge_shapefile_batches(data: bytes, format: str, workdir: Path, publisher: str, crs: str,
                              layout: dict, names: list[str]) -> Result:
    import shapefile

    batch_size = layout["shapefile_batch_size"]
    layer = layout.get("layer")
    if (type(batch_size) is not int or batch_size < 1 or not layer or format == "GEOJSON"
            or any(layout.get(key) for key in ("point_layer", "parcel_label_table", "parcel_access_table"))):
        raise ValueError("Shapefile batching requires one named polygon layer without a label join")
    paths = _extract_layers(data, format, workdir, layer)
    if len(paths) != 1 or paths[0].suffix.lower() != ".shp":
        raise ValueError(f"Expected one polygon Shapefile for {layer!r}")
    path = paths[0]
    if empty_fields := layout.get("shapefile_zero_width_text_fields"):
        _remove_zero_width_dbf_fields(path.with_suffix(".dbf"), empty_fields)
    projection = _shapefile_projection(path)
    if not (projection or crs):
        raise ValueError("Shapefile batching requires a declared coordinate system")

    for encoding in ("utf-8", "cp932"):
        try:
            output = []
            issues = {}
            processed = 0
            errors = "replace" if encoding == "cp932" and layout.get("skip_undecodable_dbf") else "strict"
            with shapefile.Reader(str(path), encoding=encoding, encodingErrors=errors) as reader:
                fields = [field[0] for field in reader.fields[1:]]
                has_chiban = (set(layout["chiban"]) <= set(fields) if "chiban" in layout
                              else _column(fields, CHIBAN))
                if reader.shapeType not in (shapefile.POLYGON, shapefile.POLYGONM, shapefile.POLYGONZ):
                    raise ValueError(f"Expected a polygon Shapefile for {layer!r}")
                if not has_chiban:
                    return Result([Issue("other_format", count=2, original="0")], names, [])
                records = zip(reader.iterRecords(), reader.iterShapes(), strict=True)
                while batch := list(islice(records, batch_size)):
                    rows = [(list(record), _shape_geometry(shape, layout.get("skip_invalid_geometry", False)))
                            for record, shape in batch]
                    result = _judge_records(names, data, publisher, crs, layout, (fields, rows, projection))
                    output.extend(result.rows)
                    for issue in result.issues:
                        key = replace(issue, count=0)
                        issues[key] = issues.get(key, 0) + issue.count
                    processed += len(rows)
                if processed != len(reader):
                    raise ValueError(f"Missing Shapefile records or shapes for {layer!r}")
            return Result([replace(issue, count=count) for issue, count in issues.items()], names, output)
        except (UnicodeDecodeError, shapefile.ShapefileException):
            if encoding == "cp932":
                raise


def _split_fixed_width_code(fields: list[str], rows: list, split: dict) -> tuple[list[str], list]:
    """Append the named fixed-width parts of one code column, keeping the rows whose parts match `keep`."""
    index = fields.index(split["column"])
    names, widths = list(split["parts"]), list(split["parts"].values())
    offsets = list(itertools.accumulate(widths, initial=0))
    keep = {names.index(name): frozenset(values) for name, values in split.get("keep", {}).items()}

    def parts(record: list) -> list[str]:
        code = _text(record[index])
        if len(code) != offsets[-1] or not code.isdecimal():
            raise ValueError(f"Unexpected fixed-width code: {code!r}")
        return [code[start:end] for start, end in itertools.pairwise(offsets)]

    split_rows = [([*record, *parts(record)], geometry) for record, geometry in rows]
    kept = [(record, geometry) for record, geometry in split_rows
            if all(record[len(fields) + i] in values for i, values in keep.items())]
    return [*fields, *names], kept


def _judge_records(names: list[str], data: bytes, publisher: str, crs: str, layout: dict,
                   layer: tuple[list[str], list, str]) -> Result:
    fields, rows, prj = layer
    if split := layout.get("fixed_width_code"):
        fields, rows = _split_fixed_width_code(fields, rows, split)
    town = layout.get("town_code") or _column(fields, TOWN)
    town_columns = [town] if isinstance(town, str) else town or []
    if not all(column in fields for column in town_columns):
        fallback_town = _column(fields, TOWN) if len(town_columns) == 1 else None
        town_columns = [fallback_town] if fallback_town else []
    issues = [] if town_columns else [Issue("missing_column", column="町字")]
    geometries = [g for _, g in rows]
    if prj or crs:
        used = prj or crs
    elif _degrees(geometries):
        used = "EPSG:4326"
    elif zone_crs(publisher):
        used = zone_crs(publisher)
        issues.append(Issue("no_crs", original=used, fixed=True))
    else:
        return Result(issues + [Issue("no_crs")], names, [])
    if not town_columns:
        return Result(issues, names, [])
    wkt, repaired = _to_wgs84(geometries, used, layout)
    i_town = [fields.index(column) for column in town_columns]
    i_chiban = [fields.index(c) for c in layout.get("chiban", [_column(fields, CHIBAN)])]
    towns = layout.get("towns")
    code_width = layout.get("town_code_width", 0)
    town_code_prefix_width = layout.get("town_code_prefix_width", 0)
    compound_widths = layout.get("compound_town_code_widths")
    if compound_widths and (towns is None or len(compound_widths) != len(i_town)
                            or any(type(width) is not int or width < 1 for width in compound_widths)):
        raise ValueError("Compound town code widths must match the town code columns")
    combined_separator = layout.get("town_chiban_separator")
    town_from_chiban = layout.get("town_from_chiban", False)
    combined_index = None
    if combined_separator or town_from_chiban:
        if i_town != i_chiban or len(i_town) != 1 or (combined_separator and towns is None):
            raise ValueError("A combined town and parcel number needs one shared column and a town table")
        combined_index = i_chiban[0]
        i_town, i_chiban = [len(fields)], [len(fields) + 1]
    town_separator = layout.get("town_separator")
    town_chome_without_separator = layout.get("town_chome_without_separator", False)
    town_name_replacements = layout.get("town_name_replacements", {})
    town_code_prefixes = [(re.compile(pattern), prefix)
                          for pattern, prefix in layout.get("town_code_prefixes", {}).items()]
    non_parcel_prefixes = tuple(layout.get("non_parcel_prefixes", ()))
    non_parcel_pattern = re.compile(layout["non_parcel_pattern"]) if "non_parcel_pattern" in layout else None
    parcel_number_pattern = re.compile(layout["parcel_number_pattern"]) if "parcel_number_pattern" in layout else None
    non_parcel_main_numbers = frozenset(layout.get("non_parcel_main_numbers", ()))
    fallback = layout.get("town_fallback")
    if fallback and hashlib.sha256(data).hexdigest() != fallback["sha256"]:
        fallback = None
    fallback_index = fields.index(fallback["field"]) if fallback else None
    keep_empty_components = layout.get("chiban_keep_empty_components", False)
    empty_value = layout.get("chiban_empty_value", "")
    prefix_column = layout.get("chiban_prefix")
    prefix_index = fields.index(prefix_column) if prefix_column else None
    main_number_column = layout.get("chiban_main_number")
    main_number_index = fields.index(main_number_column) if main_number_column else None
    out = []
    unmapped_towns = 0
    invalid_geometries = 0
    undecodable_numbers = 0
    undecodable_towns = 0
    skip_undecodable = layout.get("skip_undecodable_dbf", False)
    valid_geometries = None
    if layout.get("skip_invalid_geometry") or layout.get("require_valid_source_geometry"):
        import numpy as np
        import shapely

        shapes = shapely.from_wkt(np.asarray([value or None for value in wkt], dtype=object))
        shape_types = shapely.get_type_id(shapes)
        polygons = (shape_types == shapely.GeometryType.POLYGON) | (shape_types == shapely.GeometryType.MULTIPOLYGON)
        valid_geometries = polygons & shapely.is_valid(shapes) & ~shapely.is_empty(shapes)
    for i, ((record, _), shape) in enumerate(zip(rows, wkt)):
        normalized_combined = False
        if combined_index is not None:
            combined = _text(record[combined_index])
            if town_from_chiban:
                if not combined:
                    continue
                normalized = normalize_chiban(combined)
                match = re.fullmatch(r"([^0-9]+)([0-9]+(?:-[0-9]+)*)", normalized)
                if not match or not match[1].strip():
                    raise ValueError(f"Cannot split town and parcel number: {combined}")
                town_code, chiban = match.groups()
                normalized_combined = combined != normalized
            else:
                town_code, separator, chiban = combined.partition(combined_separator)
                repeated_separator = combined_separator in chiban and parcel_number_pattern is None
                if not separator or not town_code.strip() or repeated_separator:
                    raise ValueError("Invalid combined town and parcel number")
            record = [*record, town_code, chiban]
        if _code(record[i_chiban[0]]) in non_parcel_main_numbers:
            continue
        prefix = _text(record[prefix_index]) if prefix_index is not None else ""
        original = prefix + _chiban_text(record, i_chiban, keep_empty_components, empty_value)
        if skip_undecodable and "\ufffd" in original:
            undecodable_numbers += 1
            continue
        if layout.get("chiban_zero_padding"):
            parts = [normalize_chiban(_text(record[index])).lstrip("0") for index in i_chiban]
            value = normalize_chiban(prefix) + "-".join(filter(None, parts))
        else:
            value = normalize_chiban(original)
        main_number = _main_number(value, record[main_number_index]) if main_number_index is not None else ""
        value = main_number + value
        if (not _has_parcel_number(value, non_parcel_prefixes)
                or parcel_number_pattern and not parcel_number_pattern.fullmatch(value)
                or non_parcel_pattern and non_parcel_pattern.fullmatch(value)):
            continue
        if valid_geometries is not None and not valid_geometries[i]:
            invalid_geometries += 1
            continue
        if skip_undecodable and any("\ufffd" in _text(record[index]) for index in i_town):
            undecodable_towns += 1
            continue
        if towns is not None:
            if compound_widths:
                codes = [_code(record[index]) for index in i_town]
                if any(not code.isdecimal() or len(code) > width
                       for code, width in zip(codes, compound_widths, strict=True)):
                    raise ValueError(f"Invalid compound town code: {codes!r}")
                town_key = "".join(code.zfill(width) for code, width in zip(codes, compound_widths, strict=True))
            else:
                town_key = _town_key(record, i_town, code_width)
            if town_code_prefix_width:
                if not isinstance(town_key, str):
                    raise ValueError("A town code prefix requires a single town code column")
                town_key = town_key[:town_code_prefix_width]
            name = towns.get(town_key, "")
        elif town_separator is not None:
            components = [_text(record[index]) for index in i_town]
            components = [component for component in components if component]
            if town_chome_without_separator and len(components) == 2 and components[-1].endswith("丁目"):
                name = "".join(components)
            else:
                name = town_separator.join(components)
        else:
            name = _text(record[i_town[0]])
        fixes = ["chiban_format"] if normalized_combined or value != main_number + original else []
        if main_number:
            fixes.append("parcel_main_number_filled")
        if name in town_name_replacements:
            name = town_name_replacements[name]
            fixes.append("parcel_town_name_normalized")
        if name and town_code_prefixes:
            code = _text(record[i_town[0]])
            name = next((prefix + name for pattern, prefix in town_code_prefixes if pattern.fullmatch(code)), "")
        if not name and fallback_index is not None:
            name = fallback["names"].get(_text(record[fallback_index]), "")
            if name:
                fixes.append("parcel_town_filled")
        if not name and combined_index is not None:
            raise ValueError(f"No town name for parcel town code {town_code!r}")
        if not name and layout.get("skip_unmapped_town"):
            unmapped_towns += 1
            continue
        if i in repaired:
            fixes.append(repaired[i])
        out.append({"全国地方公共団体コード": publisher,
                    "町字": name,
                    "地番": value, "形状": shape,
                    "_fixes": fixes})
    if layout.get("point_layer"):
        import numpy as np
        import shapely

        if not all(r["町字"] and r["形状"] for r in out):
            raise ValueError("A numbered parcel has no town or shape")
        # NumPy would otherwise size every string slot for the longest WKT.
        shapes = shapely.from_wkt(np.asarray([r["形状"] for r in out], dtype=object))
        if not shapely.is_valid(shapes).all():
            raise ValueError("A numbered parcel has invalid geometry")
    changed = sum("chiban_format" in r["_fixes"] for r in out)
    if changed:
        issues.append(Issue("chiban_format", column="地番", count=changed, fixed=True))
    completed = sum("parcel_main_number_filled" in r["_fixes"] for r in out)
    if completed:
        issues.append(Issue("parcel_main_number_filled", column="地番", count=completed, fixed=True))
    if unmapped_towns:
        issues.append(Issue("parcel_town_unmapped", column="町字", count=unmapped_towns))
    if undecodable_numbers:
        issues.append(Issue("parcel_dbf_undecodable", column="地番", count=undecodable_numbers))
    if undecodable_towns:
        issues.append(Issue("parcel_dbf_undecodable", column="町字", count=undecodable_towns))
    if invalid_geometries:
        issues.append(Issue("parcel_geometry_invalid", column="形状", count=invalid_geometries))
    normalized = sum("parcel_town_name_normalized" in row["_fixes"] for row in out)
    if normalized:
        issues.append(Issue("parcel_town_name_normalized", column="町字", count=normalized, fixed=True))
    filled = sum("parcel_town_filled" in r["_fixes"] for r in out)
    if filled:
        issues.append(Issue("parcel_town_filled", column="町字", count=filled, fixed=True))
    for label in dict.fromkeys(repaired.values()):
        count = sum(label in row["_fixes"] for row in out)
        if count:
            issues.append(Issue(label, column="形状", count=count, fixed=True))
    return Result(issues, names, out)
