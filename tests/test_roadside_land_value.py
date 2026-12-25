import hashlib
import io
import json
import zipfile
from pathlib import Path

import numpy as np
import pytest
import shapefile

from municipalities import tky2jgd
from municipalities.roadside_land_value import records

NAMES = ["local_government_code", "fiscal_year", "price_survey_date", "adjustment_date", "road_number", "line_id",
         "price", "is_land_readjustment", "geometry", "source_license"]


def entry(data: bytes, layer: dict, **extra) -> dict:
    return {"url": "https://example.invalid/roads.zip", "sha256": hashlib.sha256(data).hexdigest(), "lg_code": "131016",
            "fiscal_year": 2024, "price_survey_date": "2023-01-01", "crs": "EPSG:4326", "license": "CC-BY-4.0",
            "layers": [layer], "expected_rows": 2} | extra


def geojson_zip(features: list[tuple[dict, list]]) -> bytes:
    data = io.BytesIO()
    with zipfile.ZipFile(data, "w") as archive:
        archive.writestr("01_路線.geojson", json.dumps({"features": [
            {"properties": properties, "geometry": {"type": "MultiLineString", "coordinates": [line]}}
            for properties, line in features]}))
        archive.writestr("01_標宅.geojson", "{}")
    return data.getvalue()


def shapefile_zip(rows: list[tuple[str, int | None, list]]) -> bytes:
    parts = {ext: io.BytesIO() for ext in ("shp", "shx", "dbf")}
    with shapefile.Writer(**parts, encoding="cp932") as writer:
        writer.field("路線番号", "C", 10)
        writer.field("路線価", "N", 10)
        for number, price, line in rows:
            writer.line([line])
            writer.record(number, price)
    data = io.BytesIO()
    with zipfile.ZipFile(data, "w") as archive:
        for ext, part in parts.items():
            archive.writestr(f"図/路線.{ext}", part.getvalue())
    return data.getvalue()


def test_reads_geojson_prices_in_thousands_of_yen_and_the_readjustment_flag():
    line = [[139.75, 35.68], [139.751, 35.681]]
    data = geojson_zip([({"Jimusyo": "01", "Price": "1,110", "Hyotaku": "04-157", "KukakuS": "0"}, line),
                        ({"Jimusyo": "01", "Price": "33", "Hyotaku": None, "KukakuS": "1"}, line)])
    layer = {"member": "_路線.geojson", "price": "Price", "price_scale": 1000, "road_number": "Hyotaku",
             "land_readjustment": "KukakuS", "publisher": {"Jimusyo": "01"}}
    rows = records(entry(data, layer), data, NAMES).rows
    assert [(r["price"], r["road_number"], r["is_land_readjustment"]) for r in rows] == [
        (1_110_000, "04-157", False), (33_000, None, True)]
    assert rows[0]["geometry"] == "MULTILINESTRING ((139.75 35.68, 139.751 35.681))"
    assert set(rows[0]) == {*NAMES, "_fixes"}
    with pytest.raises(ValueError, match="another publisher"):
        records(entry(data, layer | {"publisher": {"Jimusyo": "02"}}), data, NAMES)
    with pytest.raises(ValueError, match="checksum changed"):
        records(entry(data, layer), data + b"x", NAMES)
    with pytest.raises(ValueError, match="row count"):
        records(entry(data, layer, expected_rows=3), data, NAMES)


def test_reads_shapefile_lines_in_plane_coordinates_and_skips_unpriced_lines_only_when_told():
    data = shapefile_zip([("100101", 59000, [[0, 0], [0, 100]]), ("", None, [[0, 0], [100, 0]])])
    layer = {"member": "/路線.shp", "price": "路線価", "road_number": "路線番号"}
    source = {"crs": "EPSG:6677", "adjustment_date": "2025-07-01"}
    with pytest.raises(ValueError, match="without a positive price"):
        records(entry(data, layer, **source), data, NAMES)
    rows = records(entry(data, layer | {"skip_unpriced": True}, expected_rows=1, **source), data, NAMES).rows
    assert (rows[0]["price"], rows[0]["road_number"], rows[0]["adjustment_date"]) == (59000, "100101", "2025-07-01")
    # The origin of zone IX is 36°N 139°50′E; 100 m north of it
    assert rows[0]["geometry"] == "LINESTRING (139.8333333 36, 139.8333333 36.0009013)"


def test_converts_the_old_japanese_datum_with_the_official_parameters():
    # 36°33′N 139°50′E on Tokyo Datum, converted with the national TKY2JGD.par Ver.2.1.2
    parameters = (Path(__file__).parent.parent / "items/utsunomiya-tky2jgd.par").read_bytes()
    longitude, latitude = tky2jgd.transformer("EPSG:4301", parameters)(np.array([139 + 50 / 60]), np.array([36 + 33 / 60]))
    assert (round(float(longitude[0]), 7), round(float(latitude[0]), 7)) == (139.8300608, 36.5531334)
    with pytest.raises(ValueError, match="does not cover"):
        tky2jgd.transformer("EPSG:4301", parameters)(np.array([135.0]), np.array([35.0]))
