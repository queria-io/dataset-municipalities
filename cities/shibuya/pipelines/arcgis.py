"""渋谷区の ArcGIS 組織（SHIBUYA OPEN DATA）の公開レイヤーの取り込み。

arcgis.yml がレイヤーと取り込む先のテーブルを決める。download() はレイヤーの全行を
data/arcgis/<schema>/<table>.ndjson に、組織の全アイテムの一覧を data/arcgis/items.ndjson に書く。
列名は区が付けたフィールド名のまま書き、英語の名前へは stg で付け替える。
models() は同じ設定から city_models の raw・stg・mart と説明を書く（手で実行する）。

データソース: SHIBUYA OPEN DATA https://city-shibuya-data.opendata.arcgis.com/
"""

import json
import logging
import re
import time
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import quote, urlencode
from urllib.request import Request, urlopen

import yaml

logger = logging.getLogger("pipelines")

HERE = Path(__file__).resolve().parent.parent
SEARCH = "https://www.arcgis.com/sharing/rest/search"
ITEM_PAGE = "https://www.arcgis.com/home/item.html?id={}"
USER_AGENT = "queria-dataset-municipalities (+https://github.com/queria-io/dataset-municipalities)"
# ArcGIS が付ける列で、区のデータではないもの
SYSTEM_FIELDS = {"Shape__Area", "Shape__Length", "GlobalID"}
TYPES = {
    "esriFieldTypeOID": "BIGINT",
    "esriFieldTypeInteger": "BIGINT",
    "esriFieldTypeSmallInteger": "BIGINT",
    "esriFieldTypeBigInteger": "BIGINT",
    "esriFieldTypeDouble": "DOUBLE",
    "esriFieldTypeSingle": "DOUBLE",
    "esriFieldTypeDate": "BIGINT",
}


def config() -> dict:
    return yaml.safe_load((HERE / "arcgis.yml").read_text())


def column_names() -> dict:
    return yaml.safe_load((HERE / "arcgis_columns.yml").read_text())


def get(url: str, retries: int = 4, **query) -> dict:
    full = quote(url, safe=":/") + "?" + urlencode({**query, "f": query.get("f", "json")})
    for attempt in range(retries):
        try:
            with urlopen(Request(full, headers={"User-Agent": USER_AGENT}), timeout=120) as res:
                data = json.load(res)
            if "error" in data:
                raise RuntimeError(f"{url}: {data['error']}")
            return data
        except (OSError, RuntimeError) as error:
            if attempt == retries - 1:
                raise
            logger.info("retry %s: %s", url, error)
            time.sleep(2 ** attempt)
    raise AssertionError


def org_items(org: str) -> list[dict]:
    """組織の公開アイテムを全部。"""
    def page(start: int) -> list[dict]:
        data = get(SEARCH, q=f"orgid:{org}", num=100, start=start, sortField="title")
        rest = page(data["nextStart"]) if data.get("nextStart", -1) > 0 else []
        return data["results"] + rest
    return page(1)


def layer_urls(item: dict) -> list[str]:
    service = get(item["url"])
    return [f"{item['url']}/{layer['id']}" for layer in service.get("layers", []) + service.get("tables", [])]


def oid_field(info: dict) -> str:
    return info.get("objectIdField") or next(f["name"] for f in info["fields"] if f["type"] == "esriFieldTypeOID")


def stacked_row(row: dict, oid: str) -> dict:
    """積むレイヤーの行。ID のフィールド名はレイヤーで違うので ObjectId にそろえる。

    ID が ObjectId2 のレイヤーには、空の ObjectId もある。
    """
    return {**{k: v for k, v in row.items() if k != oid}, "ObjectId": row[oid]}


def layer_rows(url: str, stacked: bool) -> list[dict]:
    """レイヤーの全行。属性と、形のあるレイヤーは GeoJSON の geometry（WGS84）。"""
    info = get(url)
    oid = oid_field(info)
    size = info.get("maxRecordCount") or 1000

    def page(offset: int) -> list[dict]:
        data = get(f"{url}/query", f="geojson", where="1=1", outFields="*", outSR=4326,
                   orderByFields=oid, resultOffset=offset, resultRecordCount=size)
        rows = [{**f["properties"], "_geometry": json.dumps(f["geometry"]) if f.get("geometry") else None}
                for f in data["features"]]
        more = data.get("properties", {}).get("exceededTransferLimit") or data.get("exceededTransferLimit")
        return rows + (page(offset + len(rows)) if rows and more else [])
    return [stacked_row(row, oid) for row in page(0)] if stacked else page(0)


def targets(conf: dict) -> dict[str, tuple[str, str]]:
    """アイテム ID から（スキーマ, テーブル）。same に並べたビューも含む。"""
    return {item: (schema, table)
            for schema, tables in conf["tables"].items()
            for table, spec in tables.items()
            for item in spec["items"] + spec.get("same", [])}


def write_ndjson(path: Path, rows: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows))


def download(out: Path = Path("data/arcgis")) -> None:
    conf = config()
    items = org_items(conf["org"])
    by_id = {item["id"]: item for item in items}
    where = targets(conf)
    fetched_at = datetime.now(UTC).isoformat(timespec="seconds")
    for schema, tables in conf["tables"].items():
        for table, spec in tables.items():
            rows = [{**row, "_arcgis_item": item}
                    for item in spec["items"]
                    for url in layer_urls(by_id[item])
                    for row in layer_rows(url, stacked=len(spec["items"]) > 1)]
            write_ndjson(out / schema / f"{table}.ndjson", rows)
            logger.info("%s.%s: %d rows", schema, table, len(rows))
    write_ndjson(out / "items.ndjson", [{
        "item_id": item["id"],
        "title": item["title"],
        "item_type": item["type"],
        "service_url": item.get("url"),
        "item_url": ITEM_PAGE.format(item["id"]),
        "schema_name": where.get(item["id"], (None, None))[0],
        "table_name": where.get(item["id"], (None, None))[1],
        "view_of": next((spec["items"][0] for tables in conf["tables"].values() for spec in tables.values()
                         if item["id"] in spec.get("same", [])), None),
        "skip_reason": conf.get("skip", {}).get(item["id"]),
        "modified_at": datetime.fromtimestamp(item["modified"] / 1000, UTC).isoformat(timespec="seconds"),
        "retrieved_at": fetched_at,
    } for item in items])
    missing = sorted(set(where) - set(by_id))
    if missing:
        raise RuntimeError(f"arcgis.yml has items the organization no longer lists: {missing}")


# --- models ---------------------------------------------------------------

def english(source: str, names: dict) -> str:
    """区のフィールド名から列名。辞書に無い問・選択肢・Q の列は規則で付ける。"""
    if source in names:
        return names[source]
    if m := re.fullmatch(r"選択肢(\d+)", source):
        return f"choice_{m[1]}"
    if m := re.match(r"問(\d+)__([アイウエオカキクケコ])_", source):
        return f"q{m[1]}_{'abcdefghij'['アイウエオカキクケコ'.index(m[2])]}"
    if m := re.match(r"問(\d+).*その他_?$", source):
        return f"q{m[1]}_other"
    if m := re.match(r"問(\d+)", source):
        return f"q{m[1]}"
    if re.fullmatch(r"[A-Za-z][A-Za-z0-9_]*", source):
        return re.sub(r"_+", "_", source.lower()).strip("_")
    raise KeyError(f"no English name for {source!r}: add it to arcgis_columns.yml")


def column_type(ftypes: set[str]) -> dict:
    """フィールドの型。積んだレイヤーで型が違う列は文字列で読み、日付が混じるときは stg で時刻にそろえる。"""
    if len(ftypes) == 1:
        (ftype,) = ftypes
        return {"type": TYPES.get(ftype, "VARCHAR"), "date": ftype == "esriFieldTypeDate"}
    if {TYPES.get(t) for t in ftypes} <= {"BIGINT", "DOUBLE"} and "esriFieldTypeDate" not in ftypes:
        return {"type": "DOUBLE", "date": False}
    return {"type": "VARCHAR", "date": "esriFieldTypeDate" in ftypes, "mixed": True}


def table_columns(spec: dict, names: dict, by_id: dict) -> list[dict]:
    """テーブルの列（元のフィールド名・英語名・型）。重なる英語名には _2, _3 を付ける。"""
    overrides = spec.get("columns", {})
    fields = {}
    geometry = False
    for item in spec["items"]:
        for url in layer_urls(by_id[item]):
            info = get(url)
            geometry = geometry or bool(info.get("geometryType"))
            layer = {f["name"]: f["type"] for f in info["fields"] if f["name"] not in SYSTEM_FIELDS}
            if len(spec["items"]) > 1:
                layer = stacked_row(layer, oid_field(info))
            for name, ftype in layer.items():
                fields.setdefault(name, set()).add(ftype)
    used: dict[str, int] = {}

    def unique(name: str) -> str:
        used[name] = used.get(name, 0) + 1
        return name if used[name] == 1 else f"{name}_{used[name]}"
    columns = [{"source": source, "name": unique(overrides.get(source) or english(source, names)),
                **column_type(ftypes)}
               for source, ftypes in fields.items()]
    return columns + ([{"source": "_geometry", "name": "geometry", "type": "VARCHAR", "date": False}] if geometry else [])


def sql_string(text: str) -> str:
    return "'" + text.replace("'", "''") + "'"


def raw_sql(schema: str, table: str, spec: dict, columns: list[dict]) -> str:
    cols = ",\n".join(f"        {sql_string(c['source'])}: '{c['type']}'" for c in columns)
    return f"""{{# {spec['title']}の生データ。pipelines/arcgis.py が SHIBUYA OPEN DATA のレイヤーから書いた行。列名は区のフィールド名 #}}

select *
from read_json(
    'data/arcgis/{schema}/{table}.ndjson',
    format='newline_delimited',
    columns={{
{cols},
        '_arcgis_item': 'VARCHAR'
    }}
)
"""


def stg_value(c: dict) -> str:
    ref = '"' + c["source"].replace('"', '""') + '"'
    if c["name"] == "geometry":
        return f"st_geomfromgeojson({ref})"
    if c["date"] and c.get("mixed"):
        # 日付型のレイヤーはエポックミリ秒、文字列のレイヤーは「2023/05/01 14:00」の形で返る
        return (f"coalesce(make_timestamp(try_cast({ref} as bigint) * 1000), "
                f"try_strptime({ref}, ['%Y/%m/%d %H:%M', '%Y/%m/%d %H:%M:%S', '%Y/%m/%d']))")
    if c["date"]:
        return f"make_timestamp({ref} * 1000)"
    return ref


def stg_sql(schema: str, table: str, spec: dict, columns: list[dict]) -> str:
    cols = ",\n".join(f"    {stg_value(c)} as {c['name']}" for c in columns)
    return f"""-- {spec['title']}。列を英語の名前に付け替える。日付は UTC の時刻、形は WGS84
select
{cols},
    _arcgis_item as arcgis_item_id
from {{{{ ref('raw_{schema}_{table}') }}}}
"""


def mart_sql(schema: str, table: str, spec: dict, columns: list[dict]) -> str:
    cols = ",\n".join(f"    {c['name']}" for c in columns)
    return f"""-- {spec['title']}
select
{cols},
    arcgis_item_id
from {{{{ ref('stg_{schema}_{table}') }}}}
"""


def titles_en() -> dict:
    return yaml.safe_load((HERE / "arcgis_titles_en.yml").read_text())


def title(source: str, titles: dict) -> str | dict:
    return {"ja": source, "en": titles[source]} if source in titles else source


def description(schema: str, table: str, spec: dict, columns: list[dict]) -> dict:
    titles = titles_en()
    items = spec["items"]
    key = ["arcgis_item_id", "object_id"] if len(items) > 1 else ["object_id"]
    return {
        "$schema": "https://fdl.queria.io/schemas/table/v1.json",
        "table": f"{schema}.{table}",
        "title": {"ja": spec["title"], "en": spec["title_en"]},
        "description": (spec.get("description", "") + "\n\n" if spec.get("description") else "")
        + f"渋谷区が SHIBUYA OPEN DATA（ArcGIS）で公開している「{spec['title']}」です。列の title は区が付けた列名です。"
        + ("複数のレイヤーを縦に積んでいて、arcgis_item_id で元のレイヤーを分けます。" if len(items) > 1 else ""),
        "sources": ["arcgis"],
        "primary_key": key if any(c["name"] == "object_id" for c in columns) else None,
        "columns": [
            {"name": c["name"], "title": {"ja": "形", "en": "Shape"} if c["name"] == "geometry" else title(c["source"], titles)}
            | ({"entity": "jp.city"} if c["name"] == "local_government_code" else {})
            for c in columns
        ] + [{"name": "arcgis_item_id", "title": {"ja": "ArcGIS のアイテム ID", "en": "ArcGIS item ID"},
              "description": {"ja": "https://www.arcgis.com/home/item.html?id=<この値> が元のレイヤーのページ",
                              "en": "https://www.arcgis.com/home/item.html?id=<this value> is the page of the source layer"}}],
    }


def models(base: Path = HERE / "city_models") -> None:
    conf = config()
    names = column_names()
    by_id = {item["id"]: item for item in org_items(conf["org"])}
    for schema, tables in conf["tables"].items():
        for table, spec in tables.items():
            columns = table_columns(spec, names, by_id)
            for layer, name, text in (("raw", f"raw_{schema}_{table}.sql", raw_sql(schema, table, spec, columns)),
                                      ("stg", f"stg_{schema}_{table}.sql", stg_sql(schema, table, spec, columns)),
                                      ("mart", f"{schema}_{table}.sql", mart_sql(schema, table, spec, columns))):
                (base / schema / layer).mkdir(parents=True, exist_ok=True)
                (base / schema / layer / name).write_text(text)
            doc = {k: v for k, v in description(schema, table, spec, columns).items() if v is not None}
            (base / schema / "mart" / f"{schema}_{table}.fdl.yml").write_text(
                "# pipelines/arcgis.py の models() が書いたファイル\n"
                + yaml.safe_dump(doc, allow_unicode=True, sort_keys=False, width=1000))
            logger.info("%s.%s: %d columns", schema, table, len(columns))
