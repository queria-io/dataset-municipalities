"""Download a file and read it into rows of strings, as the publisher wrote them."""

import csv
import hashlib
import io
import json
import time
import urllib.error
import urllib.parse
import zipfile
from dataclasses import dataclass

from municipalities import gsi_evacuation, html_table, site
from municipalities.catalog import _fetch
from municipalities import observations


@dataclass(frozen=True)
class Table:
    rows: list[list[str]]  # every row of the file, the header among them
    encoding: str  # the text encoding of a CSV; empty for a spreadsheet


def _feature_service(url: str) -> bytes:
    """Every feature of the service's first layer, page by page, as one GeoJSON."""
    parts = urllib.parse.urlsplit(url)
    path = urllib.parse.quote(parts.path, safe="/%:@!$&'()*+,;=")
    url = parts._replace(path=path).geturl()
    layer = json.loads(_fetch(f"{url}?f=json"))["layers"][0]["id"]
    features: list[dict] = []
    while True:
        q = urllib.parse.urlencode(
            {"where": "1=1", "outFields": "*", "outSR": 4326, "f": "geojson", "resultOffset": len(features)}
        )
        page = json.loads(_fetch(f"{url}/{layer}/query?{q}"))
        features += page.get("features") or []
        if not page.get("features") or not page.get("properties", {}).get("exceededTransferLimit"):
            return json.dumps({"type": "FeatureCollection", "features": features}).encode()


@observations.track_download
def download(url: str, format: str = "") -> bytes:
    if format == "HTML":
        data = site.get_bytes(url, same_origin=True)
        if not data:
            raise OSError(f"Unable to read HTML table: {url}")
        return data
    if format == "GEOJSON" and "/FeatureServer" in url and "/query" not in url:
        return _feature_service(url)
    if prefix := gsi_evacuation.municipality_prefix(url):
        data = site.get_bytes(url, same_origin=True)
        if not data:
            raise OSError(f"Unable to read GSI CSV for municipality {prefix}")
        gsi_evacuation.validate_publisher(read(data, "CSV").rows, prefix)
        return data
    try:
        return _fetch(url)
    except urllib.error.HTTPError as e:
        # dataeye serves an uploaded file at /resource_download/<id> and a linked one at /resource_link/<id>
        if e.code == 404 and "/resource_download/" in url:
            return _fetch(url.replace("/resource_download/", "/resource_link/"))
        raise


def download_shapefile(shp_url: str, sidecar_urls: dict[str, str], checksums: dict[str, str], *,
                       allow_without_prj: bool = False) -> bytes:
    """Bundle verified components, requiring a projection unless the caller supplies one."""
    components = {"shp": shp_url, **sidecar_urls}
    extensions = ("shp", "dbf", "shx")
    if not allow_without_prj or "prj" in components:
        extensions += ("prj",)
    bundle = io.BytesIO()
    with zipfile.ZipFile(bundle, "w") as archive:
        for extension in extensions:
            url = components[extension]
            checksum = checksums[extension]
            if extension != "shp":
                time.sleep(1)
            data = download(url, "SHP" if extension == "shp" else "")
            if hashlib.sha256(data).hexdigest() != checksum:
                raise ValueError(f"Shapefile component checksum changed: {url}")
            if zipfile.is_zipfile(io.BytesIO(data)):
                data = _zipped_component(data, extension, url)
            archive.writestr(f"parcel.{extension}", data)
    return bundle.getvalue()


def _zipped_component(data: bytes, extension: str, url: str) -> bytes:
    """The single file with the expected extension from a component published as its own ZIP."""
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        members = [m for m in archive.infolist() if not m.is_dir()]
        if len(members) != 1 or not members[0].filename.lower().endswith(f".{extension}"):
            raise ValueError(f"Expected one .{extension} file in the Shapefile component: {url}")
        return archive.read(members[0])


def _decode(data: bytes) -> tuple[str, str]:
    if data.startswith((b"\xff\xfe", b"\xfe\xff")):
        return data.decode("utf-16"), "utf-16"
    for encoding in ("utf-8-sig", "cp932"):
        try:
            return data.decode(encoding), encoding
        except UnicodeDecodeError:
            pass
    return data.decode("utf-8", errors="replace"), "unknown"


def _cell(value) -> str:
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return "" if value is None else str(value)


def _xls(data: bytes, sheet_name: str) -> list[list[str]]:
    import xlrd

    workbook = xlrd.open_workbook(file_contents=data)
    sheet = workbook.sheet_by_name(sheet_name) if sheet_name else workbook.sheet_by_index(0)
    return [[_cell(v) for v in sheet.row_values(i)] for i in range(sheet.nrows)]


def read_legacy_workbook(data: bytes, sheet: str) -> Table:
    """Read published legacy Excel files that use an extended OLE allocation table."""
    from python_calamine import CalamineWorkbook

    with CalamineWorkbook.from_filelike(io.BytesIO(data)) as workbook:
        rows = workbook.get_sheet_by_name(sheet).to_python()
    return Table([[_cell(value) for value in row] for row in rows], "")


def _xlsx(data: bytes, sheet_name: str) -> list[list[str]]:
    import openpyxl

    workbook = openpyxl.load_workbook(io.BytesIO(data), read_only=True, data_only=True)
    try:
        sheet = workbook[sheet_name] if sheet_name else workbook.worksheets[0]
        return [[_cell(v) for v in row] for row in sheet.iter_rows(values_only=True)]
    finally:
        workbook.close()


def sheet_names(data: bytes) -> list[str]:
    import openpyxl

    workbook = openpyxl.load_workbook(io.BytesIO(data), read_only=True)
    try:
        return workbook.sheetnames
    finally:
        workbook.close()


def _geojson(data: bytes) -> list[list[str]]:
    """The features' properties as rows. A point's coordinates become 緯度 and 経度 when the
    properties do not already have them."""
    features = json.loads(data).get("features") or []
    names = list(dict.fromkeys(k for f in features for k in (f.get("properties") or {})))
    points = [f for f in features if (f.get("geometry") or {}).get("type") == "Point"]
    add = bool(points) and not {"緯度", "経度"} & set(names)
    header = names + (["緯度", "経度"] if add else [])

    def row(f: dict) -> list[str]:
        props = f.get("properties") or {}
        cells = [_cell(props.get(n)) for n in names]
        if add:
            geometry = f.get("geometry") or {}
            lng, lat = (geometry.get("coordinates") or ["", ""])[:2] if geometry.get("type") == "Point" else ("", "")
            cells += [_cell(lat), _cell(lng)]
        return cells

    return [header] + [row(f) for f in features]


def csv_rows(text: str, *, quotechar: str = '"', delimiter: str = ",") -> list[list[str]]:
    """Let the CSV reader find record boundaries and keep line breaks inside quoted fields."""
    return list(csv.reader(io.StringIO(text, newline=""), quotechar=quotechar, delimiter=delimiter))


def read(data: bytes, format: str, *, sheet: str = "", quotechar: str = '"',
         html_header: list[str] | None = None, delimiter: str = ",") -> Table:
    if format == "HTML":
        return Table(html_table.rows(site.decode(data, None), html_header or []), "")
    if format == "GEOJSON":
        return Table(_geojson(data), "")
    # A catalog's format can name the other Excel format, so the file's own signature decides
    if format in ("XLS", "XLSX") and data[:2] == b"PK":
        return Table(_xlsx(data, sheet), "")
    if format in ("XLS", "XLSX"):
        return Table(_xls(data, sheet), "")
    text, encoding = _decode(data)
    return Table(csv_rows(text, quotechar=quotechar, delimiter=delimiter), encoding)
