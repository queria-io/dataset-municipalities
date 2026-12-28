import hashlib
import io
import json
import ssl
import struct
import zipfile
from datetime import date
from pathlib import Path
from types import SimpleNamespace
from urllib.error import URLError

import duckdb
import pytest
import shapefile
from openpyxl import Workbook

from municipalities import parcel

ITEM = {"columns": [{"name": n} for n in ("全国地方公共団体コード", "町字", "地番", "形状")]}
SQUARE = [[(-28000, -36000), (-28000, -35990), (-27990, -35990), (-27990, -36000), (-28000, -36000)]]
ZONE9 = ('PROJCS["JGD2011 / Japan Plane Rectangular CS IX",GEOGCS["JGD2011",DATUM["Japanese_Geodetic_Datum_2011",'
         'SPHEROID["GRS 1980",6378137,298.257222101]],PRIMEM["Greenwich",0],UNIT["degree",0.0174532925199433]],'
         'PROJECTION["Transverse_Mercator"],PARAMETER["latitude_of_origin",36],PARAMETER["central_meridian",139.833333333333],'
         'PARAMETER["scale_factor",0.9999],PARAMETER["false_easting",0],PARAMETER["false_northing",0],UNIT["metre",1]]')


def shp_zip(fields, records, prj=ZONE9, labels=False, prj_encoding="utf-8", *, null_rows=(), point_only_rows=(), polygon=SQUARE):
    """A ZIP of a polygon Shapefile (and a point layer of labels when asked), in cp932."""
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        layers = [("fude", shapefile.POLYGON)] + ([("label", shapefile.POINT)] if labels else [])
        for name, kind in layers:
            shp, shx, dbf = io.BytesIO(), io.BytesIO(), io.BytesIO()
            with shapefile.Writer(shp=shp, shx=shx, dbf=dbf, shapeType=kind, encoding="cp932") as w:
                for f in fields:
                    w.field(f, "C", 20)
                for i, r in enumerate(records * 3 if kind == shapefile.POINT else records):
                    if i in null_rows:
                        w.null()
                    elif i in point_only_rows:
                        w.poly([[(-28000, -36000)]])
                    elif kind == shapefile.POINT:
                        w.point(-27995, -35995)
                    else:
                        w.poly(polygon)
                    w.record(*r)
            for ext, buf in (("shp", shp), ("shx", shx), ("dbf", dbf)):
                z.writestr(f"{name}.{ext}", buf.getvalue())
            if prj:
                z.writestr(f"{name}.prj", prj.encode(prj_encoding))
    return out.getvalue()


def test_shapefile_to_wgs84_and_chiban_normalized():
    r = parcel.judge(ITEM, shp_zip(["大字名", "表示地番"], [["東１丁目", "１２－３"]]), "ZIP", "132152")
    assert [i.label for i in r.issues] == ["chiban_format"]
    row = r.rows[0]
    assert (row["町字"], row["地番"], row["_fixes"]) == ("東１丁目", "12-3", ["chiban_format"])
    lng, lat = map(float, row["形状"].split("((")[1].split(",")[0].split())
    assert 139.5 < lng < 139.6 and 35.6 < lat < 35.7


def test_split_chiban_preserves_prefix_and_empty_branch():
    data = shp_zip(
        ["大字名", "記号", "本番", "枝番", "孫番"],
        [["東", "A", "23", "4", "0"], ["東", "", "496", "0", "2"], ["東", "", "23", "0", "0"]],
    )
    result = parcel.judge(ITEM, data, "ZIP", "132152", layout={
        "layer": "fude",
        "chiban": ["本番", "枝番", "孫番"],
        "chiban_prefix": "記号",
        "chiban_keep_empty_components": True,
        "chiban_empty_value": "0",
    })
    assert [row["地番"] for row in result.rows] == ["A23-4", "496--2", "23"]
    assert result.rows[0]["_fixes"] == []


def test_shapefile_batches_keep_record_order_and_sum_normalizations():
    data = shp_zip(["大字名", "表示地番"], [["東", "１２－３"], ["東", "13"], ["西", "１４"]], labels=True)
    exact = parcel.judge(ITEM, data, "ZIP", "132152", layout={"layer": "fude"})
    batched = parcel.judge(ITEM, data, "ZIP", "132152", layout={"layer": "fude", "shapefile_batch_size": 2})
    assert batched == exact
    assert [(issue.label, issue.count) for issue in batched.issues] == [("chiban_format", 2)]


def test_shapefile_batches_drop_only_expected_empty_dbf_fields_and_round_source_coordinates():
    fields = ["大字名", "表示地番"]
    records = [["東", "12"]]
    jittered = [[(x + 0.0000002, y - 0.0000002) for x, y in SQUARE[0]]]
    original = shp_zip(fields, records, polygon=jittered)
    modified = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(original)) as before, zipfile.ZipFile(modified, "w") as after:
        for name in before.namelist():
            data = before.read(name)
            if name.endswith(".dbf"):
                header = bytearray(data[:32])
                header_size, = struct.unpack_from("<H", header, 8)
                struct.pack_into("<H", header, 8, header_size + 32)
                empty = bytearray(32)
                empty[:4] = "小字".encode("cp932")
                empty[11] = ord("C")
                data = bytes(header) + bytes(empty) + data[32:]
            after.writestr(name, data)

    layout = {"layer": "fude", "shapefile_batch_size": 1, "shapefile_zero_width_text_fields": ["小字"],
              "source_coordinate_grid": 0.001, "require_valid_source_geometry": True, "wkt_precision": 10}
    standard = parcel.judge(ITEM, shp_zip(fields, records), "ZIP", "132152", layout={"wkt_precision": 10})
    result = parcel.judge(ITEM, modified.getvalue(), "ZIP", "132152", layout=layout)
    assert result == standard
    with pytest.raises(ValueError, match="Unexpected empty fields"):
        parcel.judge(ITEM, modified.getvalue(), "ZIP", "132152",
                     layout=layout | {"shapefile_zero_width_text_fields": ["合番"]})


def test_boundary_lines_exclude_unclosed_faces_and_repeated_lot_numbers():
    archive = io.BytesIO()
    with zipfile.ZipFile(archive, "w") as z:
        for name, fields in [("boundary", ["type"]), ("label", ["town", "lot"])]:
            shp, shx, dbf = io.BytesIO(), io.BytesIO(), io.BytesIO()
            with shapefile.Writer(shp=shp, shx=shx, dbf=dbf, shapeType=shapefile.POLYLINE) as writer:
                for field in fields:
                    writer.field(field, "C", 20)
                for i, number in enumerate(["12", "13", "14", "14"]):
                    x = -28000 + 20 * i
                    y = -36000
                    if name == "boundary":
                        writer.line([[(x, y), (x + 10, y), (x + 10, y + 10), (x, y + 10), (x, y)]])
                        writer.record("edge")
                        if i == 1:
                            writer.line([[(x, y + 5), (x + 4, y + 5)]])
                            writer.record("open")
                    else:
                        writer.line([[(x + 3, y + 3), (x + 7, y + 3)]])
                        writer.record("東", number)
            for ext, buf in [("shp", shp), ("shx", shx), ("dbf", dbf)]:
                z.writestr(f"{name}.{ext}", buf.getvalue())

    result = parcel.judge(ITEM, archive.getvalue(), "ZIP", "112259", "EPSG:6677", {
        "layer": "label", "parcel_boundary_layer": "boundary", "town_code": "town", "chiban": ["lot"],
    })

    assert [(row["町字"], row["地番"]) for row in result.rows] == [("東", "12")]


def test_boundary_lines_preserve_split_town_and_lot_fields():
    archive = io.BytesIO()
    with zipfile.ZipFile(archive, "w") as z:
        shp, shx, dbf = io.BytesIO(), io.BytesIO(), io.BytesIO()
        with shapefile.Writer(shp=shp, shx=shx, dbf=dbf, shapeType=shapefile.POLYLINE) as writer:
            writer.field("type", "C", 20)
            for dx in (0, 20, 40):
                writer.line([[(x + dx, y) for x, y in SQUARE[0]]])
                writer.record("edge")
        for ext, buf in [("shp", shp), ("shx", shx), ("dbf", dbf)]:
            z.writestr(f"boundary.{ext}", buf.getvalue())
        shp, shx, dbf = io.BytesIO(), io.BytesIO(), io.BytesIO()
        with shapefile.Writer(shp=shp, shx=shx, dbf=dbf, shapeType=shapefile.POINT) as writer:
            for field in ("large", "small", "main", "branch", "sub"):
                writer.field(field, "C", 20)
            for dx, small in [(0, "007"), (20, "008"), (40, "008")]:
                writer.point(-27995 + dx, -35995)
                writer.record("123", small, "42", "5", "2")
        for ext, buf in [("shp", shp), ("shx", shx), ("dbf", dbf)]:
            z.writestr(f"label.{ext}", buf.getvalue())

    result = parcel.judge(ITEM, archive.getvalue(), "ZIP", "082082", "EPSG:6677", {
        "layer": "label", "parcel_boundary_layer": "boundary",
        "town_code": ["large", "small"], "compound_town_code_widths": [3, 3],
        "towns": {"123007": "東", "123008": "西"},
        "chiban": ["main", "branch", "sub"],
    })

    assert [(row["町字"], row["地番"]) for row in result.rows] == [("東", "42-5-2")]


def test_patchjgd_interpolates_latitude_and_longitude_at_third_mesh_nodes():
    import numpy as np
    from pyproj import Transformer

    from municipalities import patchjgd

    grid = b"""MeshCode dLat dLon
53396301 1 2
53396302 3 4
53396311 5 6
53396312 7 8
"""
    longitude, latitude = 139.39375, 35.8375
    to_projected = Transformer.from_crs(4612, 2451, always_xy=True)
    x, y = to_projected.transform(np.array([longitude]), np.array([latitude]))

    result = patchjgd.transformer("EPSG:2451", grid)(x, y)

    assert result[0][0] == pytest.approx(longitude + 5 / 3600, abs=1e-9, rel=0)
    assert result[1][0] == pytest.approx(latitude + 4 / 3600, abs=1e-9, rel=0)
    with pytest.raises(ValueError, match="does not cover"):
        patchjgd.transformer("EPSG:2451", grid.replace(b"53396312", b"53396313"))(x, y)

def test_numbered_parcels_keep_only_valid_polygon_rows_with_a_town():
    towns = parcel.town_names(
        "1010001,日下町\n1010002,向江田町\n".encode("cp932"), "CSV", "字コード", "字名",
        code_width=8, field_names=["字コード", "字名"],
    )
    data = shp_zip(
        ["C1", "C2"], [["01010001", "12-3"], ["01010002", "20"], ["01010001", "21"], ["01010001", "R-5"]],
        null_rows=(1,), point_only_rows=(2,),
    )
    layout = {"town_code": "C1", "chiban": ["C2"], "towns": towns, "town_code_width": 8,
              "parcel_number_pattern": "[0-9]+(?:-[0-9]+)*", "skip_invalid_geometry": True}
    result = parcel.judge(ITEM, data, "ZIP", "342092", layout=layout)
    assert [(row["町字"], row["地番"]) for row in result.rows] == [("日下町", "12-3")]
    assert result.rows[0]["形状"].startswith("POLYGON (")
    assert [(i.label, i.count) for i in result.issues] == [("parcel_geometry_invalid", 2)]


@pytest.mark.parametrize("empty_polygon", [False, True])
def test_numberless_null_shape_does_not_stop_parcel_import(empty_polygon):
    data = shp_zip(
        ["町字名", "地番"], [["東", "1"], ["", ""], ["西", "2"]], null_rows=(1,)
    )
    if empty_polygon:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            shp = bytearray(archive.read("fude.shp"))
            index = bytearray(archive.read("fude.shx"))
            dbf = archive.read("fude.dbf")
        empty_offset = 2 * struct.unpack_from(">I", index, 108)[0]
        # Replace the standard 4-byte null with the source's 44-byte empty polygon.
        polygon = struct.pack("<i4d2i", shapefile.POLYGON, *([float("nan")] * 4), 0, 0)
        shp[empty_offset + 8:empty_offset + 12] = polygon
        struct.pack_into(">I", shp, 24, len(shp) // 2)
        struct.pack_into(">I", shp, empty_offset + 4, len(polygon) // 2)
        struct.pack_into(">I", index, 112, len(polygon) // 2)
        struct.pack_into(">I", index, 116, struct.unpack_from(">I", index, 116)[0] + 20)
        replaced = io.BytesIO()
        with zipfile.ZipFile(replaced, "w") as archive:
            archive.writestr("fude.shp", shp)
            archive.writestr("fude.shx", index)
            archive.writestr("fude.dbf", dbf)
            archive.writestr("fude.prj", ZONE9)
        data = replaced.getvalue()

    result = parcel.judge(ITEM, data, "ZIP", "282103")
    assert result.issues == []
    assert [(row["町字"], row["地番"]) for row in result.rows] == [("東", "1"), ("西", "2")]
    assert all(row["形状"].startswith("POLYGON") for row in result.rows)


def test_removing_degenerate_hole_preserves_shell_and_valid_hole():
    import shapely

    from shapely.geometry import Polygon

    shell = [(0, 0), (10, 0), (10, 10), (0, 10)]
    valid_hole = [(3, 3), (4, 3), (3, 4)]
    zero_area_ring = [(0, 0), (1, 1), (0, 0), (0, 0)]
    original = Polygon(shell, [valid_hole, zero_area_ring])
    wkt, repaired = parcel._to_wgs84(
        [original.__geo_interface__], "EPSG:4326", {"remove_degenerate_holes": True}
    )
    assert repaired == {0: "parcel_degenerate_hole_removed"}
    fixed = shapely.from_wkt(wkt[0])
    assert fixed.is_valid and fixed.area == original.area
    assert fixed.equals(Polygon(shell, [valid_hole]))


def test_combined_parcel_label_skips_blank_and_rejects_malformed_nonblank():
    data = shp_zip(["地番"], [["美川４９６－５"], [""], ["忠類元忠類123"]])
    layout = {"town_code": "地番", "chiban": ["地番"], "town_from_chiban": True}
    result = parcel.judge(ITEM, data, "ZIP", "016438", layout=layout)
    assert [(row["町字"], row["地番"]) for row in result.rows] == [("美川", "496-5"), ("忠類元忠類", "123")]
    assert [row["_fixes"] for row in result.rows] == [["chiban_format"], []]

    malformed = shp_zip(["地番"], [["10"], [""]])
    with pytest.raises(ValueError, match="Cannot split town and parcel number"):
        parcel.judge(ITEM, malformed, "ZIP", "016438", layout=layout)


def test_numbered_parcels_are_covered_by_one_town_and_deduplicated(monkeypatch, tmp_path):
    from shapely.geometry import box, mapping

    town_bounds = [
        (["1", "東"], mapping(box(0, 0, 1, 1))),
        (["2", "西"], mapping(box(1, 0, 2, 1))),
    ]
    east_parcel = (["1", "a", "1-5"], mapping(box(0.1, 0.1, 0.4, 0.4)))
    parcels = [
        east_parcel, east_parcel,
        (["2", "b", "2-1"], mapping(box(1.1, 0.1, 1.4, 0.4))),
        (["", "c", "0"], mapping(box(0.9, 0.1, 1.1, 0.4))),
    ]
    def layers(data, format, workdir, layer):
        return [(["code", "name"], town_bounds, "EPSG:2447")] if layer == "towns" else [
            (["lot_id", "land_id", "number"], parcels, "EPSG:2447"),
        ]
    monkeypatch.setattr(parcel, "_layers", layers)
    layout = {"layer": "parcels", "town_code": "name", "chiban": ["number"],
              "parcel_town_polygons": {"layer": "towns", "code": "code", "identity": ["lot_id", "land_id"],
                  "unnumbered": {"lot_id": "", "number": "0"}}}
    _, rows, _ = parcel._join_parcel_town_polygons(b"", "ZIP", tmp_path, "EPSG:2447", layout)
    assert [record for record, _ in rows] == [["東", "1-5"], ["西", "2-1"]]
    parcels.append((["3", "d", "3-1"], mapping(box(0.9, 0.1, 1.1, 0.4))))
    with pytest.raises(ValueError, match="not covered by exactly one town"):
        parcel._join_parcel_town_polygons(b"", "ZIP", tmp_path, "EPSG:2447", layout)


def test_polygons_are_chosen_over_label_points():
    data = shp_zip(["町字名", "地番"], [["東", "1"]], labels=True)
    assert parcel.judge(ITEM, data, "ZIP", "132152").rows[0]["形状"].startswith("POLYGON")


@pytest.mark.parametrize("extra_label, error", [
    (None, None),
    ([140.02, 36.0], "exactly one parcel"),
    ([140.021, 36.005], "same parcel"),
])
def test_parcel_numbers_join_by_strict_point_containment(extra_label, error, monkeypatch):
    import numpy as np
    import shapely

    from_wkt = shapely.from_wkt

    def read_wkt(values):
        # Large inputs must not be converted to a fixed-width Unicode array.
        assert isinstance(values, np.ndarray) and values.dtype == np.dtype(object)
        return from_wkt(values)

    monkeypatch.setattr(shapely, "from_wkt", read_wkt)

    def feature(geometry_type, coordinates, **properties):
        return {"geometry": {"type": geometry_type, "coordinates": coordinates}, "properties": properties}

    def square(x):
        return feature("Polygon", [[[x, 36], [x, 36.01], [x + 0.01, 36.01],
                                     [x + 0.01, 36], [x, 36]]])

    points = [
        feature("Point", [140.025, 36.005], 町字="東", 地番="2"),
        feature("Point", [140.005, 36.005], 町字="西", 地番="１"),
        feature("Point", [140.1, 36], 町字="", 地番="道"),
    ]
    if extra_label:
        points.append(feature("Point", extra_label, 町字="東", 地番="3"))
    data = io.BytesIO()
    with zipfile.ZipFile(data, "w") as archive:
        archive.writestr("parcels.geojson", json.dumps({"features": [square(140), square(140.02)]}))
        archive.writestr("labels.geojson", json.dumps({"features": points}))
    layout = {"layer": "parcels", "point_layer": "labels", "town_code": "町字", "chiban": ["地番"]}
    if error:
        with pytest.raises(ValueError, match=error):
            parcel.judge(ITEM, data.getvalue(), "ZIP", "082228", layout=layout)
    else:
        result = parcel.judge(ITEM, data.getvalue(), "ZIP", "082228", layout=layout)
        assert [(row["町字"], row["地番"], row["形状"].split(" ((")[1].split()[0])
                for row in result.rows] == [("東", "2", "140.02"), ("西", "1", "140")]


@pytest.mark.parametrize("reverse_leader", [False, True])
def test_directed_leader_resolves_parcel_and_omits_ambiguous_labels(monkeypatch, reverse_leader):
    from shapely import LineString, Point, box, from_wkt
    from shapely.geometry import mapping

    polygons = [([], mapping(box(x, 0, x + 10, 10))) for x in range(0, 80, 10)]
    leader = [(4, 5), (14, 5)]
    if reverse_leader:
        leader.reverse()
    layers = {
        "parcel": ([], polygons, ""),
        "label": (["number"], [
            ([number], mapping(Point(x, 5)))
            for number, x in [("12", 14), ("13", 16), ("14", 24), ("14", 34),
                              ("15", 44), ("13", 46), ("17", 54), ("18", 74)]
        ], ""),
        "leader": ([], [([], mapping(LineString(leader)))], ""),
        "connector": ([], [([], mapping(LineString([(55, 7), (65, 7)])))], ""),
        "town": (["code"], [(["1"], mapping(box(-1, -1, 85, 11)))], ""),
    }
    monkeypatch.setattr(parcel, "_layers", lambda data, fmt, path, layer: [layers[layer]])
    layout = {
        "layer": "parcel", "point_layer": "label", "point_leader_layer": "leader",
        "point_link_layer": "connector", "parcel_town_layer": "town",
        "town_code": "code", "towns": {"1": "東"}, "chiban": ["number"],
        "parcel_number_pattern": "[0-9]+",
    }
    selected = ("EPSG:6674", layout)
    if reverse_leader:
        with pytest.raises(ValueError, match="unambiguous annotation endpoint"):
            parcel.judge(ITEM, b"", "ZIP", "243248", *selected)
        return
    result = parcel.judge(ITEM, b"", "ZIP", "243248", *selected)
    assert [(r["町字"], r["地番"]) for r in result.rows] == [("東", "12"), ("東", "18")]
    left, right = from_wkt([r["形状"] for r in result.rows])
    assert left.centroid.x < right.centroid.x


@pytest.mark.parametrize("problem, message", [
    (None, None),
    ("missing", "No parcel label for 1 distinct keys"),
    ("conflict", "Conflicting town or parcel numbers"),
])
def test_parcel_labels_join_by_official_key_instead_of_point_location(problem, message):
    from shapely.geometry import Point, box, mapping

    def feature(geometry, **properties):
        return {"type": "Feature", "geometry": mapping(geometry), "properties": properties}

    west = box(140, 36, 140.01, 36.01)
    east = box(140.02, 36, 140.03, 36.01)
    parcels = [
        feature(west, 地番キー="0011-1"),
        feature(east, 地番キー="0022-2"),
        feature(box(140.04, 36, 140.05, 36.01), 地番キー="0022-2"),
    ]
    labels = [
        feature(Point(140.025, 36.005), 地番キー="0011-1", 町コード="0011", 表示文字列="1"),
        feature(Point(140.005, 36.005), 地番キー="0022-2", 町コード="0022", 表示文字列="2"),
        feature(Point(140.05, 36.005), 地番キー="0022-2", 町コード="0022", 表示文字列="2"),
    ]
    if problem == "missing":
        labels = labels[:1]
    if problem == "conflict":
        labels.append(feature(Point(140.01, 36), 地番キー="0011-1", 町コード="0022", 表示文字列="3"))
    data = io.BytesIO()
    with zipfile.ZipFile(data, "w") as archive:
        archive.writestr("parcels.geojson", json.dumps({"features": parcels}))
        archive.writestr("labels.geojson", json.dumps({"features": labels}))
    layout = {
        "layer": "parcels", "point_layer": "labels", "point_join_key": "地番キー",
        "town_code": "町コード", "towns": {"0011": "西町", "0022": "東町"}, "chiban": ["表示文字列"],
    }
    if message:
        with pytest.raises(ValueError, match=message):
            parcel.judge(ITEM, data.getvalue(), "ZIP", "102016", layout=layout)
    else:
        result = parcel.judge(ITEM, data.getvalue(), "ZIP", "102016", layout=layout)
        assert [(row["町字"], row["地番"]) for row in result.rows] == [("西町", "1"), ("東町", "2"), ("東町", "2")]


@pytest.mark.parametrize("problem, message", [
    (None, None),
    ("missing", "No parcel label for 1 distinct keys"),
    ("orphan", "Invalid parcel label for shape key"),
    ("duplicate polygon", "Empty or duplicate parcel shape key"),
])
def test_parcel_attributes_preserve_multiple_numbers_per_polygon(problem, message):
    shapes = [["1"], ["1" if problem == "duplicate polygon" else "2"]]
    data = io.BytesIO(shp_zip(["FUDEID"], shapes))
    text = "FUDEID,SORTKEY,LABEL\r\n1,100100001,１－イ\r\n1,100100002,２\r\n"
    if problem != "missing":
        key = "3" if problem == "orphan" else "2"
        text += f"{key},所在なし000,他\r\n"
    with zipfile.ZipFile(data, "a") as archive:
        archive.writestr("地番情報テーブル.txt", text.encode("cp932"))
    layout = {
        "layer": "fude",
        "parcel_label_table": {"member": "地番情報テーブル.txt", "key": "FUDEID"},
        "town_code": "SORTKEY",
        "town_code_prefix_width": 4,
        "towns": {"1001": "今市"},
        "chiban": ["LABEL"],
    }
    if message:
        with pytest.raises(ValueError, match=message):
            parcel.judge(ITEM, data.getvalue(), "ZIP", "092061", layout=layout)
    else:
        result = parcel.judge(ITEM, data.getvalue(), "ZIP", "092061", layout=layout)
        assert [(row["町字"], row["地番"]) for row in result.rows] == [("今市", "1-イ"), ("今市", "2")]
        assert result.rows[0]["形状"] == result.rows[1]["形状"]


def test_parcel_number_keeps_empty_components_when_displayed_by_the_city():
    data = shp_zip(
        ["町字", "本番", "枝番", "項目3", "項目4", "項目5", "項目6"],
        [["寺田今堀", " 29", "3", "", "", "1", ""], ["寺田東ノ口", "6", "1", "", "", "", ""]],
    )
    layout = {
        "chiban": ["本番", "枝番", "項目3", "項目4", "項目5", "項目6"],
        "chiban_keep_empty_components": True,
        "parcel_number_pattern": "[0-9]+(?:-+[0-9]+)*",
    }
    result = parcel.judge(ITEM, data, "ZIP", "262072", layout=layout)
    assert [(row["町字"], row["地番"]) for row in result.rows] == [("寺田今堀", "29-3---1"), ("寺田東ノ口", "6-1")]


def test_layout_keeps_named_town_components():
    data = shp_zip(
        ["大字コード", "小字コード", "地番"],
        [["平松", "赤石", "391-2"], ["平松", "滝ノ窪", "391-2"], ["須山", "　", "1"]],
    )
    result = parcel.judge(ITEM, data, "ZIP", "222208",
                          layout={"town_code": ["大字コード", "小字コード"], "town_separator": "字"})
    assert [(row["町字"], row["地番"]) for row in result.rows] == [
        ("平松字赤石", "391-2"), ("平松字滝ノ窪", "391-2"), ("須山", "1"),
    ]

@pytest.mark.parametrize("bad_value, source_problem, error", [
    (None, None, None),
    ("023-12", None, "Invalid combined town and parcel number"),
    ("023:12:3", None, "Invalid combined town and parcel number"),
    ("404:12", None, "No town name for parcel town code '404'"),
    (None, "missing column", "No numbered parcels"),
    (None, "conflicting code", "Conflicting town names for code 023"),
])
def test_higashiomi_parcels_split_town_codes_without_padding(monkeypatch, bad_value, source_problem, error):
    from scripts.build_city import judge_item, load_items, municipality

    records = [["023:１２－３"], ["23:(3612)"], ["023:道"]]
    if bad_value is not None:
        records.append([bad_value])
    workbook = Workbook()
    towns = workbook.active
    towns.title = "大字コード"
    towns.append(["大字コード", "大字名称"])
    towns.append(["023", "上大森町"])
    towns.append(["23", "竜王町山之上"])
    if source_problem == "conflicting code":
        towns.append(["023", "別の町"])
    table = io.BytesIO()
    workbook.save(table)
    column = "OTHER" if source_problem == "missing column" else "CHIBAN"
    data = io.BytesIO(shp_zip([column], records))
    with zipfile.ZipFile(data, "a") as archive:
        archive.writestr("地番図shapeデータ/東近江市大字コード表.xlsx", table.getvalue())
    monkeypatch.setattr("municipalities.read.download", lambda *_: data.getvalue())
    item = next(item for item in load_items() if item["id"] == "chiban")

    def import_parcels():
        return judge_item(municipality("higashiomi"), item, date(2026, 12, 10))

    if error:
        with pytest.raises(ValueError, match=error):
            import_parcels()
        return

    source, result = import_parcels()
    assert source.license == "CC BY 4.0"
    assert [(row["町字"], row["地番"]) for row in result.rows] == [
        ("上大森町", "12-3"), ("竜王町山之上", "(3612)"),
    ]
    assert result.rows[0]["_fixes"] == ["chiban_format"]
    assert all(row["形状"].startswith("POLYGON") for row in result.rows)


def test_kamisu_parcels_preserve_named_aza_and_join_chome_directly(monkeypatch):
    from scripts.build_city import judge_item, load_items, municipality

    raw = shp_zip(["大字名", "小字名", "表示文字列"], [
        ["鰐川", "鰐川", "300-10"],
        ["知手", "知手新開", "39"],
        ["土合", "本町２丁目", "9809-135"],
        ["土合", "本町５丁目", "9809-135"],
        ["東和田", "　", "１"],
        ["矢田部", "萩沼", "水"],
    ])
    data = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(raw)) as source, zipfile.ZipFile(data, "w") as archive:
        for name in source.namelist():
            archive.writestr(name.replace("fude.", "固定資産筆."), source.read(name))
    monkeypatch.setattr("municipalities.read.download", lambda *_: data.getvalue())
    item = next(item for item in load_items() if item["id"] == "chiban")

    _, result = judge_item(municipality("kamisu"), item, date(2026, 12, 9))

    assert [(row["町字"], row["地番"]) for row in result.rows] == [
        ("鰐川字鰐川", "300-10"),
        ("知手字知手新開", "39"),
        ("土合本町２丁目", "9809-135"),
        ("土合本町５丁目", "9809-135"),
        ("東和田", "1"),
    ]


def test_yokoze_reads_both_layers_from_the_named_inner_zip(monkeypatch):
    from scripts.build_city import judge_item, load_items, municipality

    inner = io.BytesIO()
    with zipfile.ZipFile(inner, "w") as layers:
        for name, records in (
            ("tochi_poly", [["1", "123-1"], ["1", "W1"], ["2", "ｵ165"]]),
            ("ooaza_poly", [["1", "横瀬"], ["2", "芦ヶ久保"]]),
        ):
            raw = shp_zip(["AZACD", "TXTCD"], records)
            with zipfile.ZipFile(io.BytesIO(raw)) as source:
                for member in source.namelist():
                    layers.writestr(member.replace("fude.", f"{name}."), source.read(member))
    item = next(item for item in load_items() if item["id"] == "chiban")
    publisher = municipality("yokoze")
    entry = next(source for source in item["sources"] if source["lg_code"] == publisher["lg_code"])
    content = io.BytesIO()
    with zipfile.ZipFile(content, "w") as outer:
        outer.writestr(f"download/{entry['archive_member']}", inner.getvalue())
        outer.writestr("unrelated.zip", b"not a Shapefile archive")
    monkeypatch.setattr("municipalities.read.download", lambda *_: content.getvalue())

    source, result = judge_item(publisher, item, date(2026, 12, 10))

    assert source.url == entry["url"]
    assert [(r["町字"], r["地番"]) for r in result.rows] == [("横瀬", "123-1"), ("芦ヶ久保", "オ165")]
    assert all(r["形状"].startswith("POLYGON") for r in result.rows)

    with zipfile.ZipFile(content, "a") as outer:
        outer.writestr(f"duplicate/{entry['archive_member']}", inner.getvalue())
    with pytest.raises(ValueError, match="got 2"):
        judge_item(publisher, item, date(2026, 12, 10))


def test_no_prj_uses_the_prefecture_zone():
    r = parcel.judge(ITEM, shp_zip(["町字名", "地番"], [["東", "1"]], prj=""), "ZIP", "132152")
    assert [(i.label, i.original, i.fixed) for i in r.issues] == [("no_crs", "EPSG:6677", True)]
    assert len(r.rows) == 1


def test_geojson_in_degrees():
    doc = {"type": "FeatureCollection", "features": [{"type": "Feature", "properties": {"AZANAME": "内幸町1丁目", "表示地番": "33"},
           "geometry": {"type": "Polygon", "coordinates": [[[139.75, 35.66], [139.76, 35.66], [139.76, 35.67], [139.75, 35.66]]]}}]}
    r = parcel.judge(ITEM, json.dumps(doc).encode(), "GEOJSON", "131016")
    assert r.issues == [] and r.rows[0]["形状"].startswith("POLYGON ((139.75 35.66")


def test_missing_town_column_gives_no_rows():
    r = parcel.judge(ITEM, shp_zip(["CODE", "地番"], [["35", "1"]]), "ZIP", "132136")
    assert [i.label for i in r.issues] == ["missing_column"] and r.rows == []


def test_pdf_is_not_vector():
    r = parcel.judge(ITEM, b"", "PDF", "132152")
    assert [(i.label, i.original) for i in r.issues] == [("not_vector", "PDF")]


def test_license_gate():
    assert parcel.license_issue("cc-by-40-intl") is None
    assert parcel.license_issue("CC BY 4.0") is None
    assert parcel.license_issue("公共データ利用規約 1.0") is None
    assert parcel.license_issue("CC-BY-SA-4.0").label == "license_restricted"
    assert parcel.license_issue("").label == "license_unknown"
    assert parcel.license_issue("none").label == "license_unknown"

@pytest.mark.parametrize(("extra", "error"), [
    ("", None),
    ("'44','001-20','20'\n", "Invalid parcel label for shape key '44'"),
    ("'12','001-20','21'\n", "Invalid parcel label for shape key '12'"),
    ("'12','001-3-2','3-2'\n", "Duplicate parcel label for shape key '12'"),
])
def test_parcel_label_table_retains_all_publisher_labels(extra, error):
    data = io.BytesIO(shp_zip(["FUDEID"], [["12"], ["13"]]))
    table = "FUDEID,MSTKEY,LABEL\n'12','001-3-2','3-2'\n'12','001-3-3','3-3'\n'13','002-道','道'\n"
    with zipfile.ZipFile(data, "a") as archive:
        archive.writestr("shapes/地番情報テーブル.txt", (table + extra).encode("cp932"))
    layout = {"layer": "fude", "town_code": "MSTKEY", "chiban": ["LABEL"],
              "towns": {"001": "東", "002": "西"},
              "parcel_label_table": {"member": "地番情報テーブル.txt", "key": "FUDEID", "quotechar": "'"}}
    if error:
        with pytest.raises(ValueError, match=error):
            parcel.judge(ITEM, data.getvalue(), "ZIP", "112216", layout=layout)
        return

    result = parcel.judge(ITEM, data.getvalue(), "ZIP", "112216", layout=layout)
    assert [(r["町字"], r["地番"]) for r in result.rows] == [("東", "3-2"), ("東", "3-3")]
    assert result.rows[0]["形状"] == result.rows[1]["形状"]


def test_layout_names_coded_towns_and_joins_split_chiban():
    data = shp_zip(["CYOU_NO", "TIBAN", "EDABAN"], [["1001", "540", "13"], ["1001", "541", "0"], ["1001", "", ""]])
    layout = {"town_code": "CYOU_NO", "chiban": ["TIBAN", "EDABAN"], "towns": {"1001": "清風荘1丁目"}}
    r = parcel.judge(ITEM, data, "ZIP", "272035", layout=layout)
    assert [(x["町字"], x["地番"]) for x in r.rows] == [("清風荘1丁目", "540-13"), ("清風荘1丁目", "541")]


def test_uozu_only_repairs_self_touching_rings_that_keep_the_parcel():
    from datetime import date
    from unittest.mock import patch

    import shapely

    from scripts.build_city import judge_item, load_items, municipality

    # The outer ring returns to the corner after a clockwise circuit of a hole.
    touching = [(0, 0), (10, 0), (10, 10), (0, 10), (0, 0), (3, 4), (4, 3), (0, 0)]
    square = [(20, 0), (30, 0), (30, 10), (20, 10), (20, 0)]
    bow_tie = [(0, 0), (10, 10), (0, 10), (10, 0), (0, 0)]
    doc = {"type": "FeatureCollection", "crs": {"properties": {"name": "EPSG:6675"}}, "features": [
        {"type": "Feature", "properties": {"大字名": "東", "地番": str(i)},
         "geometry": {"type": "Polygon", "coordinates": [ring]}}
        for i, ring in enumerate((touching, square, bow_tie), start=1)
    ]}
    data = json.dumps(doc).encode()
    item = next(item for item in load_items() if item["id"] == "chiban")
    # Keep the published source selection and layout lookup; supply local GeoJSON instead of the ZIP.
    source = next(source for source in item["sources"] if source["lg_code"] == "162043")
    source["format"] = "GEOJSON"
    with patch("municipalities.read.download", return_value=data):
        _, result = judge_item(municipality("uozu"), item, date(2026, 12, 8))
    baseline = parcel.judge(ITEM, data, "GEOJSON", "162043")

    assert [(i.label, i.count, i.fixed) for i in result.issues] == [("parcel_ring_repaired", 1, True)]
    assert [row["地番"] for row in result.rows] == ["1", "2", "3"]
    assert result.rows[0]["_fixes"] == ["parcel_ring_repaired"]
    fixed = shapely.from_wkt(result.rows[0]["形状"])
    before = shapely.from_wkt(baseline.rows[0]["形状"])
    assert not before.is_valid
    assert fixed.is_valid and len(fixed.interiors) == 1
    assert fixed.boundary.equals(before.boundary)
    assert result.rows[1:] == baseline.rows[1:]


def test_nested_town_table_joins_both_codes():
    book = Workbook()
    book.active.append(["大字", "小字", "大字名称", "小字名称"])
    book.active.append([1101, 0, "龍野町北龍野", None])
    book.active.append([1101, 1, "龍野町北龍野", "字新町"])
    workbook = io.BytesIO()
    book.save(workbook)

    data = io.BytesIO(shp_zip(["ATR1", "ATR2", "TXTCODE1"], [
        ["1101", "0", "10"], ["1101", "1", "11"],
    ]))
    with zipfile.ZipFile(data, "a") as archive:
        archive.writestr("原典/町字.xlsx", workbook.getvalue())
    towns = parcel.town_names(data.getvalue(), "XLSX", ["大字", "小字"],
                              ["大字名称", "小字名称"], member="町字.xlsx")
    result = parcel.judge(ITEM, data.getvalue(), "ZIP", "282294",
                          layout={"town_code": ["ATR1", "ATR2"], "chiban": ["TXTCODE1"], "towns": towns})
    assert [r["町字"] for r in result.rows] == ["龍野町北龍野", "龍野町北龍野字新町"]


def test_named_layer_with_cp932_zip_members():
    data = shp_zip(["町字", "地番"], [["小川町一丁目", "1-2"]])
    data = data.replace(b"fude.", "土地.".encode("cp932"))

    result = parcel.judge(ITEM, data, "ZIP", "132110", layout={"layer": "土地"})

    assert [(row["町字"], row["地番"]) for row in result.rows] == [("小川町一丁目", "1-2")]


def test_town_names_can_select_a_named_worksheet():
    book = Workbook()
    book.active.append(["説明"])
    towns = book.create_sheet("大字テーブル")
    towns.append(["大字コード", "大字名"])
    towns.append(["011", "小川町一丁目　"])
    data = io.BytesIO()
    book.save(data)

    assert parcel.town_names(data.getvalue(), "XLSX", "大字コード", "大字名",
                             sheet="大字テーブル") == {"011": "小川町一丁目"}


def test_town_names_can_stack_parallel_column_groups():
    workbook = Workbook()
    workbook.active.append(["所在コード表"])
    workbook.active.append(["コード", "名称", "よみがな", None, "コード", "名称", "よみがな"])
    workbook.active.append([1, "大船津", "おおふなつ", None, "40", "神野三丁目", "かの"])
    workbook.active.append(["02", "爪木", "つまぎ"])
    data = io.BytesIO()
    workbook.save(data)
    result = parcel.town_names(data.getvalue(), "XLSX", "コード", "名称", code_width=2, repeated_columns=True)
    assert result == {"01": "大船津", "02": "爪木", "40": "神野三丁目"}


def test_town_names_and_parcels_can_use_separate_layers_of_one_zip():
    polygons = shp_zip(["AZACD", "TXTCD"], [["10", "123"]])
    towns_zip = shp_zip(["AZAC", "AZACNAM"], [["10", "小名浜"]])
    data = io.BytesIO(polygons)
    with zipfile.ZipFile(io.BytesIO(towns_zip)) as towns, zipfile.ZipFile(data, "a") as archive:
        for filename in towns.namelist():
            archive.writestr(filename.replace("fude", "ooaza"), towns.read(filename))
    towns = parcel.town_names(data.getvalue(), "ZIP", "AZAC", "AZACNAM", layer="ooaza")
    result = parcel.judge(ITEM, data.getvalue(), "ZIP", "072044",
                          layout={"layer": "fude", "town_code": "AZACD", "towns": towns})
    assert [(r["町字"], r["地番"]) for r in result.rows] == [("小名浜", "123")]


def test_cp932_projection_names_are_preserved():
    prj = ZONE9.replace("JGD2011 / Japan Plane Rectangular CS IX", "日本 / 平面直角座標系 第Ⅸ系")
    data = shp_zip(["町字名", "地番"], [["東", "1"]], prj=prj, prj_encoding="cp932")
    result = parcel.judge(ITEM, data, "ZIP", "112186")
    assert result.rows[0]["形状"] == parcel.judge(
        ITEM, shp_zip(["町字名", "地番"], [["東", "1"]]), "ZIP", "112186"
    ).rows[0]["形状"]


def test_layout_can_keep_a_polygon_narrower_than_default_rounding():
    import shapely

    ring = [[139.0, 36.0], [139.00000004, 36.0], [139.00000004, 36.01], [139.0, 36.01], [139.0, 36.0]]
    geometry = {"type": "Polygon", "coordinates": [ring]}
    feature = {"geometry": geometry, "properties": {"町字": "東", "地番": "1"}}
    data = json.dumps({"features": [feature]}).encode()
    result = parcel.judge(ITEM, data, "GEOJSON", "112186", layout={"wkt_precision": 8})
    assert shapely.is_valid(shapely.from_wkt(result.rows[0]["形状"]))


def test_ashikaga_parcels_keep_near_touching_vertices(monkeypatch):
    from pyproj import Transformer
    from shapely import from_wkt, is_valid
    from scripts.build_city import judge_item, load_items, municipality

    ring = [
        (139.0, 36.0), (139.0, 36.01), (139.004, 36.01),
        (139.005, 36.00000004), (139.005, 36.01), (139.01, 36.01),
        (139.01, 36.0), (139.0, 36.0),
    ]
    project = Transformer.from_crs(4326, 6677, always_xy=True)
    data = shp_zip(["大字コード", "大字名称", "地番"], [["5037", "名草下町", "3888-7"]],
                   polygon=[[project.transform(*xy) for xy in ring]])
    legacy = parcel.judge(ITEM, data, "ZIP", "092029", layout={"town_code": "大字名称"})
    assert legacy.rows[0]["町字"] == "名草下町"
    assert not is_valid(from_wkt(legacy.rows[0]["形状"]))

    monkeypatch.setattr("municipalities.read.download", lambda *_: data)
    item = next(i for i in load_items() if i["id"] == "chiban")
    _, result = judge_item(municipality("ashikaga"), item, date(2026, 12, 10))
    row, = result.rows
    assert (row["町字"], row["地番"]) == ("名草下町", "3888-7")
    assert is_valid(from_wkt(row["形状"]))


def test_nara_parcels_keep_vertices_that_would_merge_at_nine_decimal_places(monkeypatch):
    from pyproj import CRS, Transformer
    from shapely import from_wkt, is_valid
    from scripts.build_city import judge_item, load_items, municipality

    crs = CRS.from_epsg(6674)
    project = Transformer.from_crs(4326, crs, always_xy=True)
    ring = [(135.0, 34.0), (135.0, 34.001), (135.0000000004, 34.001),
            (135.0000000004, 34.0), (135.0, 34.0)]
    data = shp_zip(["大字名", "地番"], [["登美ヶ丘五丁目", "937-83"]], prj=crs.to_wkt(),
                   polygon=[[project.transform(*xy) for xy in ring]])
    rounded = parcel.judge(ITEM, data, "ZIP", "292010", layout={"wkt_precision": 9})
    assert not is_valid(from_wkt(rounded.rows[0]["形状"]))

    monkeypatch.setattr("municipalities.read.download", lambda *_: data)
    item = next(i for i in load_items() if i["id"] == "chiban")
    _, result = judge_item(municipality("nara"), item, date(2026, 12, 10))
    row, = result.rows
    assert (row["町字"], row["地番"]) == ("登美ヶ丘五丁目", "937-83")
    assert is_valid(from_wkt(row["形状"]))


def test_town_names_reads_the_workbook_from_a_nested_zip_member():
    book = Workbook()
    book.active.append(["大字コード", "大字名称"])
    book.active.append([101, "佐用"])
    table = io.BytesIO()
    book.save(table)
    data = io.BytesIO()
    with zipfile.ZipFile(data, "w") as archive:
        archive.writestr("配布データ/大字コード表.xlsx", table.getvalue())
    assert parcel.town_names(data.getvalue(), "XLSX", "大字コード", "大字名称",
                             member="大字コード表.xlsx") == {"101": "佐用"}



def test_compound_town_codes_match_fixed_width_lookup_values():
    data = shp_zip(["大字コード", "小字コード", "表示地番"], [["2", "01", "10-2"], ["12", "0", "123"]])
    layout = {
        "town_code": ["大字コード", "小字コード"],
        "compound_town_code_widths": [3, 2],
        "towns": {"00201": "東１丁目", "01200": "字西"},
        "chiban": ["表示地番"],
    }

    result = parcel.judge(ITEM, data, "ZIP", "012131", layout=layout)

    assert result.issues == []
    assert [(r["町字"], r["地番"]) for r in result.rows] == [("東１丁目", "10-2"), ("字西", "123")]

def test_town_code_width_matches_numeric_and_zero_padded_codes():
    towns_data = shp_zip(["AZAC", "AZACNAM"], [["731", "新町"]])
    towns = parcel.town_names(towns_data, "ZIP", "AZAC", "AZACNAM", code_width=6)
    polygons = shp_zip(["AZACD", "TXTCD"], [["00731", "123"], ["000731", "124"]])
    result = parcel.judge(ITEM, polygons, "ZIP", "072010",
                          layout={"town_code": "AZACD", "town_code_width": 6, "towns": towns})
    assert [row["町字"] for row in result.rows] == ["新町", "新町"]


@pytest.mark.parametrize("existing_build", [False, True])
def test_fukushima_build_can_retry_after_official_download_failure(monkeypatch, tmp_path, existing_build):
    from scripts import build_city

    item = next(item for item in build_city.load_items() if item["id"] == "chiban")
    city = tmp_path / "fukushima"
    city.mkdir()
    monkeypatch.chdir(city)
    monkeypatch.setattr(build_city, "load_items", lambda: [item])
    monkeypatch.setattr(build_city, "copy_notices", lambda _: None)
    dbt_calls = []

    class FakeDbtRunner:
        def invoke(self, args):
            dbt_calls.append(args)
            return SimpleNamespace(success=True)

    monkeypatch.setattr(build_city, "dbtRunner", FakeDbtRunner)
    table = Path("build/ods_chiban.parquet")
    if existing_build:
        table.parent.mkdir()
        table.write_bytes(b"previous build")

    def fail_download(*_):
        raise URLError(ssl.SSLCertVerificationError("certificate verify failed"))

    monkeypatch.setattr(build_city.read, "download", fail_download)
    with pytest.raises(URLError, match="certificate verify failed"):
        build_city.main()
    assert dbt_calls == []
    assert list(table.parent.iterdir()) == ([table] if existing_build else [])
    if existing_build:
        assert table.read_bytes() == b"previous build"

    content = io.BytesIO()
    with zipfile.ZipFile(content, "w") as archive:
        for layer, fields, records in (
            ("ooaza", ["AZAC", "AZACNAM"], [["731", "新町"]]),
            ("tochi_poly", ["AZACD", "TXTCD"], [["000731", "123"]]),
        ):
            with zipfile.ZipFile(io.BytesIO(shp_zip(fields, records))) as source:
                for member in source.namelist():
                    archive.writestr(member.replace("fude.", f"{layer}."), source.read(member))

    monkeypatch.setattr(build_city.read, "download", lambda *_: content.getvalue())
    build_city.main()
    with duckdb.connect() as connection:
        assert connection.execute("SELECT 町字, 地番 FROM read_parquet(?)", [str(table)]).fetchall() == [("新町", "123")]
    assert dbt_calls == [["build", "--profiles-dir", "."]]


def test_configured_parcel_archive_with_no_rows_fails(monkeypatch):
    from scripts import build_city

    source = {"lg_code": "132152", "url": "https://example.test/parcels.zip",
              "page_url": "https://example.test/parcels", "format": "ZIP", "license": "CC BY 4.0"}
    item = ITEM | {"id": "chiban", "kind": "parcel_map", "sources": [source]}
    monkeypatch.setattr(build_city.read, "download", lambda *_: shp_zip(["町字名", "地番"], [["新町", "道"]]))

    with pytest.raises(ValueError, match="No parcel rows"):
        build_city.judge_item({"lg_code": "132152"}, item, date(2026, 12, 10))


def test_municipality_without_a_parcel_source_keeps_the_no_source_result(monkeypatch):
    from scripts import build_city

    item = ITEM | {"id": "chiban", "kind": "parcel_map"}
    monkeypatch.setattr(build_city, "find", lambda *_: None)

    assert build_city.judge_item({"lg_code": "132152"}, item, date(2026, 12, 10)) == (None, None)


def test_parcel_map_requires_all_parts_and_retains_their_urls(monkeypatch):
    from scripts import build_city

    source = {"lg_code": "401307", "format": "ZIP", "license": "CC BY 2.1 JP",
              "page_url": "https://example.test/parcels", "parts": [
                  {"town_prefix": "東区", "url": "https://example.test/east.zip"},
                  {"town_prefix": "南区", "url": "https://example.test/south.zip"},
              ]}
    item = ITEM | {"id": "chiban", "kind": "parcel_map", "sources": [source],
                   "layouts": [{"lg_code": "401307", "town_code": ["区名", "町丁目名"], "town_separator": "",
                                "non_parcel_prefixes": ["道-", "水-"]}]}
    fields = ["区名", "町丁目名", "地番"]
    east, south = [part["url"] for part in source["parts"]]
    files = {
        east: shp_zip(fields, [["東区", "町一丁目", "1-2"], ["東区", "町一丁目", "道-1"]]),
        south: shp_zip(fields, [["南区", "町二丁目", "3-4"]]),
    }
    monkeypatch.setattr(build_city.read, "download", lambda url, format: files[url])

    _, result = build_city.judge_item({"lg_code": "401307"}, item, date(2026, 12, 8))
    assert [(row["町字"], row["地番"], row["_source_url"]) for row in result.rows] == [
        ("東区町一丁目", "1-2", east), ("南区町二丁目", "3-4", south),
    ]

    files[south] = files[east]
    with pytest.raises(ValueError, match="南区"):
        build_city.judge_item({"lg_code": "401307"}, item, date(2026, 12, 8))

    files.pop(south)
    with pytest.raises(KeyError, match="south.zip"):
        build_city.judge_item({"lg_code": "401307"}, item, date(2026, 12, 8))


def test_parcel_parts_use_shared_quoted_utf16_lookup_and_part_field_names(monkeypatch):
    import hashlib

    from scripts import build_city

    east = "https://example.test/east.zip"
    west = "https://example.test/west.zip"
    towns = "https://example.test/towns.csv"
    source = {"lg_code": "231002", "format": "ZIP", "license": "CC BY 4.0",
              "page_url": east, "parts": [
                  {"town_prefixes": ["東区", "北区"], "url": east},
                  {"town_prefixes": ["西区"], "url": west,
                   "layout": {"town_code": "azacd", "chiban": ["txtcd"]}},
              ]}
    layout = {"lg_code": "231002", "town_code": "AZACD", "chiban": ["TXTCD"],
              "non_parcel_pattern": r"[0-9]{6,7}-[A-Z]",
              "towns": {"url": towns, "format": "CSV", "code": "町丁コード", "name": "町丁名",
                        "quoted_lines": True}}
    item = ITEM | {"id": "chiban", "kind": "parcel_map", "sources": [source], "layouts": [layout]}
    files = {
        east: shp_zip(["AZACD", "TXTCD"], [["01", "123"], ["02", "12-イ"], ["01", "9876543-A"]]),
        west: shp_zip(["azacd", "txtcd"], [["03", "456"]]),
        towns: ('"町丁コード,町丁名"\n"01,東区一丁目"\n"02,北区一丁目"\n"03,西区一丁目"\n').encode("utf-16"),
    }
    monkeypatch.setattr(build_city.read, "download", lambda url, format: files[url])

    _, result = build_city.judge_item({"lg_code": "231002"}, item, date(2026, 12, 9))
    assert [(r["町字"], r["地番"], r["_source_url"]) for r in result.rows] == [
        ("東区一丁目", "123", east), ("北区一丁目", "12-イ", east), ("西区一丁目", "456", west),
    ]
    files[east] = shp_zip(["AZACD", "TXTCD"], [["01", "123"]])
    with pytest.raises(ValueError, match="北区"):
        build_city.judge_item({"lg_code": "231002"}, item, date(2026, 12, 9))

    source["parts"][0]["sha256"] = hashlib.sha256(files[east]).hexdigest()
    files[east] = shp_zip(["AZACD", "TXTCD"], [["01", "123"], ["02", "12-イ"]])
    with pytest.raises(ValueError, match="checksum changed"):
        build_city.judge_item({"lg_code": "231002"}, item, date(2026, 12, 9))

    source["parts"][0].pop("sha256")
    layout["towns"]["sha256"] = hashlib.sha256(files[towns]).hexdigest()
    files[towns] = files[towns].decode("utf-16").replace("北区一丁目", "北区二丁目").encode("utf-16")
    with pytest.raises(ValueError, match="checksum changed"):
        build_city.judge_item({"lg_code": "231002"}, item, date(2026, 12, 9))


def test_parcel_parts_use_embedded_town_tables_and_allow_only_verified_invalid_keys(monkeypatch):
    from scripts import build_city

    def archive(town, number, ring, missing_number=None, *, include_valid=True):
        doc = {"type": "FeatureCollection", "features": [
            {"type": "Feature", "properties": {"AZACD": 1, "TIBAN": number},
             "geometry": {"type": "Polygon", "coordinates": [ring]}},
        ]}
        if include_valid:
            doc["features"].append(
                {"type": "Feature", "properties": {"AZACD": 1, "TIBAN": "10"},
                 "geometry": {"type": "Polygon", "coordinates": [[[133, 35], [133.01, 35],
                                                                   [133.01, 35.01], [133, 35]]]}}
            )
        if missing_number is not None:
            doc["features"].append(
                {"type": "Feature", "properties": {"AZACD": 1, "TIBAN": missing_number}, "geometry": None}
            )
        zipped = io.BytesIO()
        with zipfile.ZipFile(zipped, "w") as archive:
            archive.writestr("parcel.geojson", json.dumps(doc))
            archive.writestr("tables/towns.csv", f"字CD,字名\n00001,{town}\n")
        return zipped.getvalue()

    east = "https://example.test/east.zip"
    west = "https://example.test/west.zip"
    invalid_ring = [[133, 35], [133.01, 35.01], [133.01, 35], [133, 35.01], [133, 35]]
    files = {
        east: archive("東", "1", [[133, 35], [133.01, 35], [133.01, 35.01], [133, 35]]),
        west: archive("西", "2", invalid_ring, missing_number="3"),
    }
    parts = [
        {"url": url, "sha256": hashlib.sha256(data).hexdigest(), "invalid_parcels": invalid,
         "layout": {"towns": {"format": "CSV", "member": "towns.csv", "code": "字CD", "name": "字名"}}}
        for (url, data), invalid in zip(files.items(), [[], [["西", "2"], ["西", "3"]]], strict=True)
    ]
    source = {"lg_code": "332038", "format": "ZIP", "license": "PDL1.0", "page_url": east, "parts": parts}
    layout = {"lg_code": "332038", "town_code": "AZACD", "town_code_width": 5, "chiban": ["TIBAN"]}
    item = ITEM | {"id": "chiban", "kind": "parcel_map", "sources": [source], "layouts": [layout]}
    monkeypatch.setattr(build_city.read, "download", lambda url, format: files[url])

    _, result = build_city.judge_item({"lg_code": "332038"}, item, date(2026, 12, 10))
    assert [(row["町字"], row["地番"], row["_source_url"]) for row in result.rows] == [
        ("東", "1", east), ("東", "10", east), ("西", "10", west),
    ]
    assert [(issue.label, issue.count, issue.original) for issue in result.issues] == [
        ("parcel_invalid_shape_excluded", 2, west),
    ]
    parts[1]["invalid_parcels"] = [["西", "10"]]
    with pytest.raises(ValueError, match="Unexpected invalid parcel keys"):
        build_city.judge_item({"lg_code": "332038"}, item, date(2026, 12, 10))
    parts[1].pop("invalid_parcels")
    with pytest.raises(ValueError, match="Missing parcel rows or town/shape values"):
        build_city.judge_item({"lg_code": "332038"}, item, date(2026, 12, 10))

    files[west] = archive("西", "2", invalid_ring, include_valid=False)
    parts[1].update(sha256=hashlib.sha256(files[west]).hexdigest(), invalid_parcels=[["西", "2"]])
    source["parts"] = [parts[1]]
    with pytest.raises(ValueError, match="No parcel rows after combining"):
        build_city.judge_item({"lg_code": "332038"}, item, date(2026, 12, 10))


def test_separately_published_shapefile_uses_official_town_names(monkeypatch):
    from scripts import build_city

    base_url = "https://example.test/chibanzu."
    url = base_url + "shp"
    sidecars = {extension: base_url + extension for extension in ("dbf", "shx", "prj")}
    data = shp_zip(["大字コード", "本番", "枝番"], [["105", "12", "1"], ["301", "12", "1"]])
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        files = {file_url: archive.read(f"fude.{extension}")
                 for extension, file_url in ({"shp": url} | sidecars).items()}
    source = {"lg_code": "462161", "url": url, "page_url": base_url, "format": "SHP",
              "license": "CC BY 4.0", "shapefile_sidecars": sidecars,
              "shapefile_checksums": {ext: hashlib.sha256(files[file_url]).hexdigest()
                                      for ext, file_url in ({"shp": url} | sidecars).items()}}
    layout = {"lg_code": "462161", "town_code": "大字コード", "chiban": ["本番", "枝番"],
              "towns": {"names": {"105": "東市来町神之川", "301": "日吉町神之川"}}}
    item = ITEM | {"id": "chiban", "kind": "parcel_map", "sources": [source], "layouts": [layout]}
    calls = []

    def download(file_url, item_format=""):
        calls.append(file_url)
        return files[file_url]

    monkeypatch.setattr(build_city.read, "download", download)
    monkeypatch.setattr(build_city.read.time, "sleep", lambda seconds: None)
    chosen, result = build_city.judge_item({"lg_code": "462161"}, item, date(2026, 12, 10))
    assert chosen.url == url
    assert calls == [url, *sidecars.values()]
    assert [(row["町字"], row["地番"]) for row in result.rows] == [
        ("東市来町神之川", "12-1"), ("日吉町神之川", "12-1"),
    ]
    town_names = layout["towns"]["names"]
    town = town_names.pop("301")
    with pytest.raises(ValueError, match="Missing parcel rows or town/shape values"):
        build_city.judge_item({"lg_code": "462161"}, item, date(2026, 12, 10))
    town_names["301"] = town
    dbf_url = sidecars["dbf"]
    dbf = files[dbf_url]
    files[dbf_url] += b"unexpected version"
    with pytest.raises(ValueError, match="component checksum changed"):
        build_city.judge_item({"lg_code": "462161"}, item, date(2026, 12, 10))
    files[dbf_url] = dbf
    del files[sidecars["prj"]]
    with pytest.raises(KeyError, match="chibanzu.prj"):
        build_city.judge_item({"lg_code": "462161"}, item, date(2026, 12, 10))


def test_separately_published_shapefile_without_prj_requires_crs_and_checked_components(monkeypatch):
    from shapely import from_wkt

    from scripts import build_city

    base = "https://example.test/parcel."
    extensions = ("shp", "dbf", "shx")
    with zipfile.ZipFile(io.BytesIO(shp_zip(["大字名", "地番"], [["中間", "12-3"]], prj=""))) as archive:
        files = {base + ext: archive.read(f"fude.{ext}") for ext in extensions}
    checksums = {ext: hashlib.sha256(files[base + ext]).hexdigest() for ext in extensions}
    source = {
        "lg_code": "402150", "url": base + "shp", "page_url": base, "format": "SHP", "license": "CC BY 2.1 JP",
        "shapefile_sidecars": {ext: base + ext for ext in ("dbf", "shx")}, "shapefile_checksums": checksums,
    }
    item = ITEM | {"id": "chiban", "kind": "parcel_map", "sources": [source]}
    monkeypatch.setattr(build_city.read, "download", lambda url, fmt: files[url])
    monkeypatch.setattr(build_city.read.time, "sleep", lambda seconds: None)

    with pytest.raises(KeyError, match="prj"):
        build_city.judge_item({"lg_code": "402150"}, item, date(2026, 12, 10))

    source["crs"] = "EPSG:2444"
    _, result = build_city.judge_item({"lg_code": "402150"}, item, date(2026, 12, 10))
    [row] = result.rows
    assert (row["町字"], row["地番"]) == ("中間", "12-3")
    lng, lat = from_wkt(row["形状"]).centroid.coords[0]
    assert 130.5 < lng < 130.8 and 32.5 < lat < 33.0

    files[base + "shx"] += b"changed"
    with pytest.raises(ValueError, match="component checksum changed"):
        build_city.judge_item({"lg_code": "402150"}, item, date(2026, 12, 10))


def test_town_name_replacement_matches_only_the_exact_source_name():
    town = "大\uE6A1町"
    data = shp_zip(["大字名", "地番"], [[town, "12-1"], ["七重町", "3"]])
    layout = {"town_name_replacements": {town: "大辻町"}}

    result = parcel.judge(ITEM, data, "ZIP", "402150", layout=layout)

    assert [(row["町字"], row["_fixes"]) for row in result.rows] == [
        ("大辻町", ["parcel_town_name_normalized"]), ("七重町", []),
    ]
    assert result.issues == [parcel.Issue("parcel_town_name_normalized", column="町字", count=1, fixed=True)]


def test_shapefile_with_windows_paths_and_uppercase_extensions():
    source = shp_zip(["大字名", "地番"], [["東", "12-3"]])
    data = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(source)) as archive, zipfile.ZipFile(data, "w") as updated:
        for name in archive.namelist():
            item = Path(name)
            updated.writestr(f"official\\shapes\\{item.stem}{item.suffix.upper()}", archive.read(name))
    result = parcel.judge(ITEM, data.getvalue(), "ZIP", "999999", layout={"layer": "fude"})
    assert result.issues == []
    assert [(r["町字"], r["地番"]) for r in result.rows] == [("東", "12-3")]


@pytest.mark.parametrize(("shape_keys", "attribute_keys", "error"), [
    (["12", "13"], [12, 12, 12, 13], None),
    (["12", "13"], [12, 12, 12, 14], "Parcel attribute has no polygon"),
    (["12", "13"], [12, 12, 12, 12], "No parcel attributes"),
    (["12", "12"], [12, 12, 12, 13], "Empty or duplicate parcel shape key"),
])
def test_access_table_joins_multiple_lot_numbers_to_official_parcel_key(monkeypatch, shape_keys, attribute_keys, error):
    import access_parser
    from pathlib import Path

    class Parser:
        def __init__(self, path):
            assert Path(path).read_bytes() == b"fixture database"

        def parse_table(self, name):
            assert name == "地番属性"
            return {"UserID": attribute_keys, "大字": ["01"] * 4, "小字": ["1", "1", "1", None],
                    "表示地番": ["3-2", "3-3", "3-3", "20"]}

    monkeypatch.setattr(access_parser, "AccessParser", Parser)
    zipped = io.BytesIO(shp_zip(["UserID"], [[key] for key in shape_keys]))
    with zipfile.ZipFile(zipped, "a") as archive:
        archive.writestr("files/地番属性.mdb", b"fixture database")
    layout = {"layer": "fude", "town_code": ["大字", "小字"], "town_code_width": 3,
              "chiban": ["表示地番"], "towns": {("001", ""): "東", ("001", "001"): "東１丁目"},
              "parcel_access_table": {"member": "地番属性.mdb", "table": "地番属性", "key": "UserID"}}
    if error:
        with pytest.raises(ValueError, match=error):
            parcel.judge(ITEM, zipped.getvalue(), "ZIP", "302031", layout=layout)
        return

    result = parcel.judge(ITEM, zipped.getvalue(), "ZIP", "302031", layout=layout)
    assert [(r["町字"], r["地番"]) for r in result.rows] == [("東１丁目", "3-2"), ("東１丁目", "3-3"), ("東", "20")]


def test_parcel_town_names_combine_oaza_and_suffix_workbook_sheets():
    from scripts import build_city

    workbook = Workbook()
    workbook.active.title = "oaza"
    workbook.active.append(["Code", "Value"])
    workbook.active.append([2, "東"])
    suffix = workbook.create_sheet("koaza")
    suffix.append(["Code", "Value"])
    suffix.append([3, "３丁目"])
    content = io.BytesIO()
    workbook.save(content)
    layout = {"town_code_width": 3, "towns": {"format": "XLSX", "code": "Code", "name": "Value",
                                               "sheet": "oaza", "suffix_sheet": "koaza"}}
    build_city.load_parcel_towns(layout, content.getvalue())
    assert layout["towns"] == {("002", ""): "東", ("002", "003"): "東３丁目"}


def test_shapefile_in_7z_archive():
    import py7zr

    data = shp_zip(["ANAME", "DNO"], [["太白一丁目", "12-3"]])
    compressed = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(data)) as source, py7zr.SevenZipFile(compressed, "w") as target:
        for name in source.namelist():
            target.writestr(source.read(name), f"nested/{name}")

    result = parcel.judge(ITEM, compressed.getvalue(), "7Z", "041009",
                          layout={"layer": "fude", "town_code": "ANAME", "chiban": ["DNO"]})
    assert [(row["町字"], row["地番"]) for row in result.rows] == [("太白一丁目", "12-3")]


def test_layout_can_exclude_parcels_without_a_town_lookup_match():
    data = shp_zip(["AzaCode", "TextCode"], [["001", "12-3"], ["999", "22"]])
    layout = {"town_code": "AzaCode", "chiban": ["TextCode"], "towns": {"001": "永山"}}
    assert [row["町字"] for row in parcel.judge(ITEM, data, "ZIP", "012041", layout=layout).rows] == ["永山", ""]

    result = parcel.judge(ITEM, data, "ZIP", "012041", layout=layout | {"skip_unmapped_town": True})
    assert [(row["町字"], row["地番"]) for row in result.rows] == [("永山", "12-3")]
    assert [(issue.label, issue.column, issue.count) for issue in result.issues] == [("parcel_town_unmapped", "町字", 1)]


def test_combined_town_and_lot_allows_hyphenated_lots_with_number_pattern():
    data = shp_zip(["土地キー"], [["A-12-3"], ["A-12--3"], ["A-N"]])
    layout = {
        "town_code": "土地キー",
        "chiban": ["土地キー"],
        "town_chiban_separator": "-",
        "towns": {"A": "新町"},
    }
    with pytest.raises(ValueError, match="Invalid combined town and parcel number"):
        parcel.judge(ITEM, data, "ZIP", "403822", layout=layout)

    layout["parcel_number_pattern"] = r"[0-9]+(?:-[0-9]+)*"
    result = parcel.judge(ITEM, data, "ZIP", "403822", layout=layout)
    assert [(row["町字"], row["地番"]) for row in result.rows] == [("新町", "12-3")]


def test_urayasu_removes_fixed_width_padding_and_excludes_unnamed_parcels():
    data = shp_zip(
        ["SAFIELD001", "SAFIELD003", "SAFIELD004", "SAFIELD005"],
        [
            ["舞浜三丁目", "0008", "0193", "0000"],
            ["舞浜三丁目", "0009", "0000", "0007"],
            ["舞浜三丁目", "000W", "0000", "0000"],
            ["", "0154", "0001", "0000"],
        ],
    )
    layout = {
        "town_code": "SAFIELD001",
        "chiban": ["SAFIELD003", "SAFIELD004", "SAFIELD005"],
        "chiban_zero_padding": True,
        "skip_unmapped_town": True,
    }
    result = parcel.judge(ITEM, data, "ZIP", "122271", layout=layout)
    assert [(row["町字"], row["地番"], row["_fixes"]) for row in result.rows] == [
        ("舞浜三丁目", "8-193", ["chiban_format"]),
        ("舞浜三丁目", "9-7", ["chiban_format"]),
    ]
    assert [(issue.label, issue.count, issue.fixed) for issue in result.issues] == [
        ("chiban_format", 2, True),
        ("parcel_town_unmapped", 1, False),
    ]


def test_otofuke_excludes_invalid_main_numbers_and_repairs_nested_shell(monkeypatch):
    import shapely
    from shapely.geometry import MultiPolygon, box, mapping

    from scripts.build_city import judge_item, load_items, load_labels, message

    outer = box(-85600, -109990, -85590, -109980)
    shell = MultiPolygon([outer, box(-85598, -109988, -85595, -109985)])
    assert not shell.is_valid
    data = json.dumps({
        "type": "FeatureCollection", "crs": {"properties": {"name": "EPSG:6681"}},
        "features": [
            {"type": "Feature", "geometry": mapping(shape),
             "properties": {"字名": "共栄台東12丁目", "本番": main, "枝番": branch}}
            for shape, main, branch in [(shell, "4", "23"), (outer, "9999", "1"), (outer, "0", "2")]
        ],
    }).encode()
    item = next(item for item in load_items() if item["id"] == "chiban")
    source = next(source for source in item["sources"] if source["lg_code"] == "016314")
    source["format"] = "GEOJSON"
    monkeypatch.setattr("municipalities.read.download", lambda *_: data)

    _, result = judge_item({"lg_code": "016314"}, item, date(2026, 12, 9))

    assert [(row["町字"], row["地番"]) for row in result.rows] == [("共栄台東12丁目", "4-23")]
    assert result.rows[0]["_fixes"] == ["parcel_nested_shell_repaired"]
    repaired = shapely.from_wkt(result.rows[0]["形状"])
    assert repaired.is_valid and len(repaired.interiors) == 1

    issue = next(issue for issue in result.issues if issue.label == "parcel_nested_shell_repaired")
    assert issue.count == 1 and issue.fixed
    assert message(load_labels()[issue.label], issue)


def test_town_fallback_matches_only_blank_rows_in_the_expected_source():
    data = shp_zip(
        ["KOAZA_小字", "TXTCD", "LINKKEY"],
        [
            ["", "7515-1", "7130514500/7515-1"],
            ["", "7515-3", "7130514500/7515-3"],
            ["原典の町字", "7515-2", "7130514500/7515-2"],
        ],
    )
    fallback = {
        "sha256": hashlib.sha256(data).hexdigest(),
        "field": "LINKKEY",
        "names": {
            "7130514500/7515-1": "芦田町大字福田字一箭",
            "7130514500/7515-2": "芦田町大字福田字一箭",
        },
    }
    layout = {
        "town_code": "KOAZA_小字", "town_fallback": fallback, "skip_unmapped_town": True,
    }

    result = parcel.judge(ITEM, data, "ZIP", "342076", layout=layout)
    assert [(r["地番"], r["町字"], r["_fixes"]) for r in result.rows] == [
        ("7515-1", "芦田町大字福田字一箭", ["parcel_town_filled"]),
        ("7515-2", "原典の町字", []),
    ]
    assert {(issue.label, issue.count) for issue in result.issues} == {
        ("parcel_town_unmapped", 1), ("parcel_town_filled", 1),
    }

    fallback["sha256"] = "0" * 64
    result = parcel.judge(ITEM, data, "ZIP", "342076", layout=layout)
    assert [r["地番"] for r in result.rows] == ["7515-2"]
    assert [(issue.label, issue.count) for issue in result.issues] == [
        ("parcel_town_unmapped", 2),
    ]


def test_offset_parcel_annotations_follow_the_label_angle_and_leader():
    from shapely.geometry import LineString, Point, mapping

    labels = [([90], mapping(Point(1, 2))), ([180], mapping(Point(7, 8)))]
    leaders = [([], mapping(LineString([(20, 30), (3, 2)])))]

    assert parcel._offset_annotation_points(labels, leaders, 2, 0) == [Point(20, 30), Point(7, 10)]
    with pytest.raises(ValueError, match="exactly one"):
        parcel._offset_annotation_points(labels, leaders * 2, 2, 0)


def test_shapefile_batches_exclude_undecodable_required_attributes():
    data = shp_zip(["AZA", "LOT"], [["東", "12"], ["東", "98"], ["BADTOWN", "34"]])
    malformed = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(data)) as source, zipfile.ZipFile(malformed, "w") as output:
        for name in source.namelist():
            contents = source.read(name)
            if name.endswith(".dbf"):
                contents = contents.replace(b"98 ", b"\x81\x30 ")
                contents = contents.replace(b"BADTOWN ", b"\x81\x30      ")
            output.writestr(name, contents)
    layout = {
        "layer": "fude",
        "shapefile_batch_size": 1,
        "town_code": "AZA",
        "chiban": ["LOT"],
        "parcel_number_pattern": "[0-9]+",
    }

    with pytest.raises(shapefile.ShapefileException, match="Could not decode"):
        parcel.judge(ITEM, malformed.getvalue(), "ZIP", "352021", layout=layout)

    result = parcel.judge(ITEM, malformed.getvalue(), "ZIP", "352021",
                          layout=layout | {"skip_undecodable_dbf": True})
    assert [(row["町字"], row["地番"]) for row in result.rows] == [("東", "12")]
    assert [(issue.label, issue.column, issue.count) for issue in result.issues] == [
        ("parcel_dbf_undecodable", "地番", 1),
        ("parcel_dbf_undecodable", "町字", 1),
    ]


def test_annotation_archives_use_the_directed_leader_and_exclude_conflicts():
    from shapely import from_wkt

    def archive(name, kind, fields, rows):
        shp, shx, dbf = io.BytesIO(), io.BytesIO(), io.BytesIO()
        with shapefile.Writer(shp=shp, shx=shx, dbf=dbf, shapeType=kind, encoding="cp932") as writer:
            for field in fields:
                writer.field(field, "C", 12)
            for method, geometry, record in rows:
                getattr(writer, method)(*geometry)
                writer.record(*record)
        out = io.BytesIO()
        with zipfile.ZipFile(out, "w") as bundle:
            for ext, stream in (("shp", shp), ("shx", shx), ("dbf", dbf)):
                bundle.writestr(f"{name}.{ext}", stream.getvalue())
            bundle.writestr(f"{name}.prj", ZONE9)
        return out.getvalue()

    polygons = archive("fude", shapefile.POLYGON, ["id"], [
        ("poly", ([[(x + step, y) for x, y in SQUARE[0]]],), [str(step)])
        for step in (0, 15, 30, 45, 50)
    ])
    points = archive("labels", shapefile.POINT, ["nid", "town", "lot"], [
        ("point", (-27979, -35995), ["10", "01", "１２－３"]),
        ("point", (-27980, -35995), ["21", "02", "15"]),
        ("point", (-27965, -35995), ["31", "01", "99"]),
        ("point", (-27964, -35995), ["32", "01", "98"]),
        ("point", (-27948, -35995), ["41", "01", "70"]),
        ("point", (-27953, -35995), ["42", "01", "71"]),
    ])

    def evaluate(end):
        leaders = archive("leaders", shapefile.POLYLINE, ["nid"], [
            ("line", ([[(-27995, -35995), end]],), ["10"]),
        ])
        return parcel.judge_parcel_annotation_archives(
            ITEM, polygons, points, leaders, "102024", "EPSG:6677", {
                "layer": "fude", "point_layer": "labels", "point_leader_layer": "leaders",
                "point_leader_key": "nid", "point_leader_tolerance": 0.001,
                "town_code": "town", "chiban": ["lot"], "towns": {"01": "東", "02": "西"},
                "parcel_number_pattern": r"[0-9]+(?:-[0-9]+)*",
            },
        )

    rows = evaluate((-27979.0005, -35995)).rows
    assert [(r["町字"], r["地番"]) for r in rows] == [("東", "12-3"), ("西", "15")]
    assert from_wkt(rows[0]["形状"]).centroid.x < from_wkt(rows[1]["形状"]).centroid.x
    with pytest.raises(ValueError, match="does not end at its annotation"):
        evaluate((-27995, -35995))


def test_source_geometry_validation_rejects_ring_that_appears_valid_after_rounding():
    spike = [(140, 37), (141, 37), (141, 38), (140.5, 38), (140.5, 38.0000000001),
             (140.5, 38), (140, 38), (140, 37)]
    data = json.dumps({"type": "FeatureCollection", "features": [{
        "type": "Feature", "properties": {"字": "大町", "地番": "1"},
        "geometry": {"type": "Polygon", "coordinates": [spike]},
    }]}).encode()
    layout = {"town_code": "字", "skip_invalid_geometry": True}

    assert len(parcel.judge(ITEM, data, "GEOJSON", "074667", "EPSG:4326", layout).rows) == 1

    result = parcel.judge(ITEM, data, "GEOJSON", "074667", "EPSG:4326",
                          layout | {"require_valid_source_geometry": True})
    assert not result.rows
    assert [(issue.label, issue.count) for issue in result.issues] == [("parcel_geometry_invalid", 1)]


def test_fixed_width_code_splits_town_and_lot_components_and_keeps_listed_kinds():
    records = [["00100020010000"], ["00100020010005"], ["00100030000001"], ["04703500090000"]]
    layout = {
        "fixed_width_code": {"column": "EL", "parts": {"字": 3, "本番": 4, "枝番": 3, "孫番": 2, "曾番": 1, "合番": 1},
                             "keep": {"合番": ["0", "5"]}},
        "town_code": "字", "town_code_width": 3, "towns": {"001": "桜井", "047": "初瀬"},
        "chiban": ["本番", "枝番", "孫番", "曾番"], "chiban_zero_padding": True,
    }
    result = parcel.judge(ITEM, shp_zip(["EL"], records), "ZIP", "292061", layout=layout)
    assert [(r["町字"], r["地番"]) for r in result.rows] == [("桜井", "2-1"), ("桜井", "2-1"), ("初瀬", "350-9")]


def test_fixed_width_code_rejects_a_code_of_another_length():
    layout = {"fixed_width_code": {"column": "EL", "parts": {"字": 3, "本番": 4}}, "town_code": "字",
              "towns": {"001": "桜井"}, "chiban": ["本番"]}
    with pytest.raises(ValueError, match="fixed-width code"):
        parcel.judge(ITEM, shp_zip(["EL"], [["00100020"]]), "ZIP", "292061", layout=layout)


def test_label_starting_at_the_branch_takes_its_main_number_from_another_column():
    records = [["東", "12-3", "-3"], ["東", "12-4-20", "-4"], ["東", "13-1-20", "13-1"], ["東", "25-16-40", "-甲16"],
               ["東", "-5", "-5"], ["東", "無", "無"]]
    data = shp_zip(["大字名", "検索地番", "表示地番"], records)

    result = parcel.judge(ITEM, data, "ZIP", "131016", layout={"chiban_main_number": "検索地番"})

    filled = ["parcel_main_number_filled"]
    assert [(row["地番"], row["_fixes"]) for row in result.rows] == [
        ("12-3", filled), ("12-4", filled), ("13-1", []), ("25-甲16", filled), ("-5", []),
    ]
    assert result.issues == [parcel.Issue("parcel_main_number_filled", column="地番", count=3, fixed=True)]


def test_town_code_prefix_names_the_former_municipality_before_the_town():
    records = [["1001", "3"], ["30104", "3-2"], ["30000", "5"], ["99999", "7"]]
    layout = {
        "town_code": "AZACD", "chiban": ["TXTCD"],
        "towns": {"1001": "字草木沢", "30104": "沼倉耕英東", "30000": "字名不明", "99999": "不明地区"},
        "town_code_prefixes": {"[0-9]{4}": "花山", "3[0-9]{4}": "栗駒"},
        "town_name_replacements": {"字名不明": ""}, "skip_unmapped_town": True,
    }
    result = parcel.judge(ITEM, shp_zip(["AZACD", "TXTCD"], records), "ZIP", "042137", layout=layout)
    assert [(r["町字"], r["地番"]) for r in result.rows] == [("花山字草木沢", "3"), ("栗駒沼倉耕英東", "3-2")]
    assert [(i.label, i.count) for i in result.issues if i.label == "parcel_town_unmapped"] == [
        ("parcel_town_unmapped", 2)]


def test_shapefile_components_published_as_separate_zips_are_unpacked(monkeypatch):
    from municipalities import read

    def zipped(name: str, content: bytes) -> bytes:
        data = io.BytesIO()
        with zipfile.ZipFile(data, "w") as archive:
            archive.writestr(name, content)
        return data.getvalue()

    files = {f"https://example.test/{ext}.zip": zipped(f"parcel.{ext}", ext.encode()) for ext in ("shp", "dbf", "shx")}
    checksums = {ext: hashlib.sha256(files[f"https://example.test/{ext}.zip"]).hexdigest() for ext in ("shp", "dbf", "shx")}
    monkeypatch.setattr(read, "download", lambda url, format="": files[url])
    monkeypatch.setattr(read.time, "sleep", lambda seconds: None)
    bundle = read.download_shapefile("https://example.test/shp.zip",
                                     {ext: f"https://example.test/{ext}.zip" for ext in ("dbf", "shx")},
                                     checksums, allow_without_prj=True)
    with zipfile.ZipFile(io.BytesIO(bundle)) as archive:
        assert {name: archive.read(name) for name in archive.namelist()} == {
            "parcel.shp": b"shp", "parcel.dbf": b"dbf", "parcel.shx": b"shx"}

    files["https://example.test/dbf.zip"] = zipped("other.txt", b"x")
    checksums["dbf"] = hashlib.sha256(files["https://example.test/dbf.zip"]).hexdigest()
    with pytest.raises(ValueError, match="Expected one .dbf file"):
        read.download_shapefile("https://example.test/shp.zip",
                                {ext: f"https://example.test/{ext}.zip" for ext in ("dbf", "shx")},
                                checksums, allow_without_prj=True)
