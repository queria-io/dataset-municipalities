"""中野区の住居表示台帳図を取得して、番号点と街区の照合に使う点を整える。"""

from collections import Counter
import csv
from datetime import datetime
from io import BytesIO
import logging
import math
from pathlib import Path
import re
from tempfile import TemporaryDirectory
from time import sleep
import unicodedata
from urllib.request import Request
from zipfile import ZipFile

from pyproj import Transformer
import shapefile
from shapely import Point, STRtree, make_valid
from shapely.geometry import shape

from shared.fetch import fetch_file, request


log = logging.getLogger(__name__)
CATALOG_URL = "https://www2.wagmap.jp/nakanodatamap/OpenData?mids=67"
BASE_URL = "https://www2.wagmap.jp/nakanodatamap/nakanodatamap/opendatafile/map_67_ORG"
LAYERS = (
    (3001579, "街区符号", "csv/opendata_3001579.csv"),
    (3001582, "建物", "SHAPE/opendata_3001582.zip"),
    (3001584, "フロンテージ区切り", "SHAPE/opendata_3001584.zip"),
    (3001586, "住居番号", "SHAPE/opendata_3001586.zip"),
)
SOURCE_FIELDS = ("layer_id", "layer_name", "url", "sha256", "bytes", "last_modified", "etag", "catalog_date")
STREET_FIELDS = ("town_code", "town_name", "block_number", "easting", "northing")
FRONTAGE_FIELDS = ("town_code", "source_block_number", "easting", "northing")
ADDRESS_FIELDS = (
    "town_code", "source_block_number", "residence_number", "residence_suffix",
    "easting", "northing", "longitude", "latitude",
)
DASHES = str.maketrans(dict.fromkeys("‐‑‒–—―−", "-"))
CHOME_DIGITS = dict(zip("一二三四五六七八九", "123456789"))


def catalog_date(html):
    dates = []
    for layer_id, name, path in LAYERS:
        rows = re.findall(rf'<tr\b[^>]*\bdata-layerid="{layer_id}"[^>]*>(.*?)</tr>', html, re.DOTALL)
        if len(rows) != 1 or f'href="{BASE_URL}/{path}"' not in rows[0]:
            raise ValueError(f"{name}: catalog layer or download URL changed")
        stamp = re.search(r'<td class="c2"[^>]*>\s*(\d{4}/\d{1,2}/\d{1,2})\s*</td>', rows[0])
        if stamp is None:
            raise ValueError(f"{name}: catalog data date is missing")
        dates.append(datetime.strptime(stamp[1], "%Y/%m/%d").date())
    if len(set(dates)) != 1:
        raise ValueError("residential layers have different catalog data dates")
    return dates[0]


def read_catalog_date():
    req = Request(CATALOG_URL, headers={"Cache-Control": "no-cache"})
    return catalog_date(request(req, lambda response: response.read().decode("utf-8"), retries=0))


def verify_source(source):
    req = Request(source["url"], method="HEAD", headers={"Cache-Control": "no-cache"})
    headers = request(req, lambda response: response.headers, retries=0)
    etag = headers.get("ETag")
    modified = headers.get("Last-Modified")
    length = headers.get("Content-Length")
    strong_etag = etag is not None and not etag.startswith("W/")
    if (
        not strong_etag
        or etag != source["etag"]
        or modified != source["last_modified"]
        or (length is not None and int(length) != source["bytes"])
    ):
        raise ValueError(f"residential file changed or has no reliable validator: {source['url']}")


def normalize(value):
    return unicodedata.normalize("NFKC", "" if value is None else str(value)).strip()


def number_parts(value):
    match = re.fullmatch(r"([0-9]+)(?:-([0-9]+))?", normalize(value).translate(DASHES))
    if match is None:
        return None
    number, suffix = match.groups()
    return int(number), int(suffix) if suffix is not None else None


def building_number(number, suffix):
    suffix = normalize(suffix).translate(DASHES).lstrip("-")
    return number_parts(f"{number}-{suffix}" if suffix else number)


def read_shape(path, geometry_type, fields):
    with ZipFile(path) as archive:
        components = {}
        for extension in ("shp", "shx", "dbf"):
            names = [name for name in archive.namelist() if name.endswith(f".{extension}")]
            if len(names) != 1:
                raise ValueError(f"{path.name}: expected one .{extension} member")
            components[extension] = BytesIO(archive.read(names[0]))
    reader = shapefile.Reader(**components, encoding="cp932")
    if reader.shapeType != geometry_type or not set(fields).issubset(field[0] for field in reader.fields):
        raise ValueError(f"{path.name}: unexpected shape type or columns")
    return reader


def street_blocks(path, project):
    expected = {"町丁目CD", "町丁目街区", "JGD2011_10進_X", "JGD2011_10進_Y"}
    with path.open(encoding="cp932", newline="") as source:
        reader = csv.DictReader(source)
        if not expected.issubset(reader.fieldnames or ()):
            raise ValueError(f"{path.name}: unexpected columns")
        for row in reader:
            label = re.fullmatch(r"(.+?)([0-9]+)番", normalize(row["町丁目街区"]))
            if label is None:
                continue
            town, block = label.groups()
            town = re.sub(r"([一二三四五六七八九])丁目$", lambda m: CHOME_DIGITS[m[1]] + "丁目", town)
            x, y = project.transform(float(row["JGD2011_10進_X"]), float(row["JGD2011_10進_Y"]), errcheck=True)
            yield int(row["町丁目CD"]), town, int(block), x, y


def frontage_points(path):
    with read_shape(path, shapefile.POINT, ("町丁目CD", "街区番号")) as source:
        for feature in source.iterShapeRecords(fields=["町丁目CD", "街区番号"]):
            town_code = feature.record["町丁目CD"]
            block_number = feature.record["街区番号"]
            yield int(town_code), int(block_number), *feature.shape.points[0]


def address_points(buildings_path, residence_path, unproject):
    building_fields = ("町丁目CD", "街区番号", "号番号", "枝番号")
    buildings, polygons, building_numbers = [], [], []
    with read_shape(buildings_path, shapefile.POLYGON, building_fields) as source:
        for feature in source.iterShapeRecords(fields=list(building_fields)):
            record = feature.record
            buildings.append((record["町丁目CD"], record["街区番号"]))
            polygons.append(make_valid(shape(feature.shape.__geo_interface__)))
            building_numbers.append(building_number(record["号番号"], record["枝番号"]))

    point_field = "号_補助番"
    points, numbers = [], []
    with read_shape(residence_path, shapefile.POINT, [point_field]) as source:
        for feature in source.iterShapeRecords(fields=[point_field]):
            points.append(Point(*feature.shape.points[0]))
            numbers.append(number_parts(feature.record[point_field]))

    pairs = [
        (point, building)
        for point, building in zip(*STRtree(polygons).query(points, predicate="intersects"))
        if numbers[point] is not None and numbers[point] == building_numbers[building]
    ]
    buildings_per_point = Counter(point for point, _ in pairs)
    points_per_building = Counter(building for _, building in pairs)
    for point, building in pairs:
        if buildings_per_point[point] != 1 or points_per_building[building] != 1:
            continue
        town_code, block_number = buildings[building]
        x, y = points[point].x, points[point].y
        lon, lat = unproject.transform(x, y, errcheck=True)
        yield int(town_code), int(block_number), *numbers[point], x, y, lon, lat


def check_coverage(streets, frontages, addresses):
    # 台帳のZIPにPRJが無い。既知の平面直角座標系を使い、街区符号CSVと数値の分布が重なることを確かめる。
    def bounds(rows, x, y):
        if not rows or any(not (math.isfinite(row[x]) and math.isfinite(row[y])) for row in rows):
            raise ValueError("residential layer has no rows or contains non-finite coordinates")
        xs, ys = zip(*((row[x], row[y]) for row in rows))
        return min(xs), max(xs), min(ys), max(ys)

    street_bounds = bounds(streets, 3, 4)
    for rows, x, y in ((frontages, 2, 3), (addresses, 4, 5)):
        bounds_xy = bounds(rows, x, y)
        if any(max(bounds_xy[i], street_bounds[i]) > min(bounds_xy[i + 1], street_bounds[i + 1]) for i in (0, 2)):
            raise ValueError("residential layer extents do not overlap street labels")


def write_csv(path, fields, rows):
    with path.open("w", encoding="utf-8", newline="") as output:
        writer = csv.writer(output)
        writer.writerow(fields)
        writer.writerows(rows)


def convert(sources, metadata, directory):
    project = Transformer.from_crs(6668, 6677, always_xy=True)
    unproject = Transformer.from_crs(6677, 6668, always_xy=True)
    streets = list(street_blocks(sources[3001579], project))
    frontages = list(frontage_points(sources[3001584]))
    addresses = list(address_points(sources[3001582], sources[3001586], unproject))
    check_coverage(streets, frontages, addresses)
    write_csv(directory / "street_block.csv", STREET_FIELDS, streets)
    write_csv(directory / "frontage_point.csv", FRONTAGE_FIELDS, frontages)
    write_csv(directory / "address_point.csv", ADDRESS_FIELDS, addresses)
    write_csv(directory / "source_file.csv", SOURCE_FIELDS, metadata)


def main():
    destination = Path("data/residential")
    destination.parent.mkdir(exist_ok=True)
    # 4ファイルが揃い、変換と検証が完了してから、今回のdbt入力を置く。
    with TemporaryDirectory(dir=destination.parent) as work:
        directory = Path(work)
        revision = read_catalog_date()
        sources, versions = {}, []
        for layer_id, name, path in LAYERS:
            sleep(1.1)
            target = directory / Path(path).name
            source = fetch_file(f"{BASE_URL}/{path}", target, retries=0)
            sources[layer_id] = target
            versions.append((layer_id, name, source))
            log.info("%s: %s (%s bytes)", name, source["sha256"], source["bytes"])
        for _, _, source in versions:
            sleep(1.1)
            verify_source(source)
        sleep(1.1)
        if read_catalog_date() != revision:
            raise ValueError("residential catalog changed while downloading")
        metadata = [
            (layer_id, name, *(source[key] for key in SOURCE_FIELDS[2:-1]), revision)
            for layer_id, name, source in versions
        ]
        output = directory / "converted"
        output.mkdir()
        convert(sources, metadata, output)
        destination.mkdir(exist_ok=True)
        for path in output.iterdir():
            path.replace(destination / path.name)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    main()
