"""Write the files every dataset of this repository is built from.

    uv run python scripts/generate.py

Run it after changing municipalities.csv, names.csv or items/. It writes
  models/ods/*       one table per item, shared by every municipality's dataset
  cities/<dataset>/  each municipality's dbt project, profile and description
  prefectures/<dataset>/  the same for each prefecture
  themes/<dataset>/  each item's dataset of every municipality's rows
  descriptions/      the descriptions of models/ for the datasets published as FDL v2 only
A dataset with a datapackage.json is published as FDL v2 only, and is described there and in *.fdl.yml.
The others are described in tabledoc.yml and *.tabledoc.yml.
The files it writes are committed; edit this script, not them.
"""

import csv
import json
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from municipalities import gsi_evacuation, registry, shacl  # noqa: E402
# The two columns Queria adds to the definition's columns are written by build_city.py under their
# Japanese names; the stg model gives them public names.
STG_RENAME = 'select * rename ("出典URL" as source_url, "直した箇所" as corrections) from {{{{ ref(\'{raw}\') }}}}\n'
HEADER = "{# scripts/generate.py が書いたファイル。直すときはスクリプトを直す #}\n"


class Dumper(yaml.SafeDumper):
    """Writes a multi-line string as a literal block, so the description stays readable."""


def _str(dumper, value):
    style = "|" if "\n" in value else None
    return dumper.represent_scalar("tag:yaml.org,2002:str", value, style=style)


Dumper.add_representer(str, _str)


def dump(doc: dict) -> str:
    return yaml.dump(doc, Dumper=Dumper, allow_unicode=True, sort_keys=False, width=10000)


def write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)


def is_v2(base: Path) -> bool:
    return (base / "datapackage.json").exists()


def fdl_doc(doc: dict) -> dict:
    """A description for tabledoc in the words of FDL v2: the kinds of codes have the country, and a period without an end no `end`."""
    doc = {k: v for k, v in doc.items() if k != "$schema"}
    if "columns" in doc:
        doc["columns"] = [c | ({"entity": f"jp.{c['entity']}"} if "entity" in c else {}) for c in doc["columns"]]
    if "temporal_coverage" in doc:
        doc["temporal_coverage"] = {k: v for k, v in doc["temporal_coverage"].items() if v is not None}
    return doc


def fdl_file(kind: str, name: str, doc: dict) -> str:
    return dump({"$schema": f"https://fdl.queria.io/schemas/{kind}/v1.json", kind: name} | fdl_doc(doc))


def describe(base: Path, doc: dict, shared: list[dict] = ()) -> None:
    """Write the description of a dataset. The shared schemas are described in descriptions/ for FDL v2."""
    if not is_v2(base):
        write(base / "tabledoc.yml", dump(doc))
        return
    # The ID stays the same for as long as the dataset exists
    held = json.loads((base / "datapackage.json").read_text())["fdl:id"]
    package = {"$schema": "https://fdl.queria.io/schemas/dataset/v1.json"} | fdl_doc(doc) | {
        "repository": "https://github.com/queria-io/dataset-municipalities", "fdl:id": held, "fdl:dbt": {"manifest": "target/manifest.json", "sql": True}}
    for schema in package.pop("schemas", []):
        if schema in shared:
            continue
        name = schema["name"]
        write(base / f"schemas/{name}.fdl.yml", fdl_file("schema", name, {k: v for k, v in schema.items() if k != "name"}))
    write(base / "datapackage.json", json.dumps(package, ensure_ascii=False, indent=2) + "\n")


def describe_table(base: Path, folder: str, table: str, doc: dict) -> None:
    """Write the description of a table of the ods schema of one dataset."""
    if is_v2(base):
        write(base / f"{folder}/{table}.fdl.yml", fdl_file("table", f"ods.{table}", doc))
    else:
        write(base / f"{folder}/{table}.tabledoc.yml", dump(doc))


def shared_descriptions() -> None:
    """descriptions/: the tables of models/ for FDL v2. dbt reads every yml file in models/, so they are not there."""
    for path in sorted((ROOT / "models").glob("*/mart/*.tabledoc.yml")):
        schema, table = path.parent.parent.name, path.name.removesuffix(".tabledoc.yml")
        write(ROOT / f"descriptions/{schema}/{table}.fdl.yml",
              fdl_file("table", f"{schema}.{table}", yaml.safe_load(path.read_text())))
    for schema in city_schemas():
        write(ROOT / f"descriptions/{schema['name']}.fdl.yml",
              fdl_file("schema", schema["name"], {k: v for k, v in schema.items() if k != "name"}))


def items() -> list[dict]:
    return [
        item | {"columns": list(csv.DictReader(open(ROOT / f"items/{item['id']}.columns.csv")))}
        for item in registry.items()
    ]


# What every standard-format table says after its summary: one caveat per bullet.
CAVEATS = (
    "\n\n- Queria が直した箇所は、行ごとに corrections の列にラベルのコードで記録しています。"
    "ラベルの意味は open_data_coverage の label テーブルにあります\n"
    "- 元のファイルが定義書の形式から大きく外れているときは、行がありません"
)
CAVEATS_EN = (
    "\n\n- The corrections that Queria made are recorded for each row in the corrections column as label codes. "
    "The meaning of each label is in the label table of open_data_coverage\n"
    "- When the original file differs greatly from the format of the specification, the table has no rows"
)


def basis(item: dict) -> str:
    """How the rows are made uniform: the national definition, or the item's own columns."""
    return item.get("basis", "デジタル庁「自治体標準オープンデータセット」の定義書の列名・並びに統一し")


def basis_en(item: dict) -> str:
    return item.get(
        "basis_en",
        "arranged with the column names and order of the specification of the Digital Agency's "
        "\"Standard Open Dataset for Local Governments\"",
    )


def lang(ja, en) -> dict:
    """A string written by language, the form tabledoc takes for titles and descriptions."""
    return {"ja": ja, "en": en}


def ods_schema(title: dict | None = None) -> dict:
    """The ods schema's entry in tabledoc.yml; without a title Queria shows the bare name "ods"."""
    return {"name": "ods", "title": title or lang("自治体標準オープンデータセット", "Standard Open Dataset for Local Governments")}


def topics(item: dict) -> list[str]:
    return item.get("topics", ["自治体標準オープンデータセット"])


TOPICS_EN = yaml.safe_load((ROOT / "items/topics_en.yml").read_text())


def dataset_topics(names: list[str], names_en: dict) -> dict:
    """A dataset's topics by language. names_en has the names of the municipality and the items.

    A topic with no English stops the script; add it to items/topics_en.yml.
    """
    english = TOPICS_EN | names_en
    return lang(names, list(dict.fromkeys(t if t.isascii() else english[t] for t in names)))


def entity(name: str) -> dict:
    """The tabledoc entity of the column with the code of the municipality that published the row."""
    return {"entity": "city"} if name in ("全国地方公共団体コード", "local_government_code") else {}


def item_models(item: dict) -> None:
    i = item["id"]
    if "city_codes" in item:
        theme(item, {
            "$schema": "https://tabledoc.queria.io/schemas/table/v1.json",
            "title": lang(f"{item['name']}（全国の市区町村）", f"{item['name_en']} (all municipalities)"),
            "description": lang(item["table_description"].strip(), item["table_description_en"].strip()),
            "topics": [*topics(item), item["name"]],
            "columns": [{"name": column["name"], "description": lang(column["description"], column["description_en"])} | entity(column["name"])
                        for column in item["columns"]],
        })
        return
    base = ROOT / "models/ods"
    enabled = (
        f"{{{{ config(enabled='{i}' in var('scoped_ods_items', [])) }}}}\n"
        if item.get("sources_only") else ""
    )
    stg = STG_RENAME.format(raw=f"raw_{i}")
    if column_types := item.get("column_types"):
        casts = ", ".join(f'cast("{name}" as {kind}) as "{name}"' for name, kind in column_types.items())
        stg = stg.replace("select *", f"select * replace ({casts})", 1)
    write(base / f"raw/raw_{i}.sql",
          HEADER + enabled + f"{{# {item['name']}。scripts/build_city.py が直したあとの行を書く #}}\n\n"
          f"select * from read_parquet('build/ods_{i}.parquet')\n")
    write(base / f"stg/stg_{i}.sql", HEADER + enabled + stg)
    write(base / f"mart/{registry.table(item)}.sql", HEADER + enabled + f"select * from {{{{ ref('stg_{i}') }}}}\n")
    doc = {
        "$schema": "https://tabledoc.queria.io/schemas/table/v1.json",
        "title": lang(f"{item['name']}（標準形式）", f"{item['name_en']} (standard format)"),
        "description": lang(
            f"自治体が公開した「{item['name']}」を、{basis(item)}たものです。" + CAVEATS,
            f"This table has the \"{item['name_en']}\" published by municipalities, {basis_en(item)}." + CAVEATS_EN,
        ),
        "topics": [*topics(item), item["name"]],
        "columns": [
            *({"name": c["name"]} | ({"description": lang(c["description"], c["description_en"])} if item.get("column_descriptions") else {})
              | entity(c["name"]) for c in item["columns"]),
            {"name": "source_url", "description": lang("元のファイルの URL", "URL of the source file")},
            {"name": "corrections", "description": lang("この行で Queria が直した箇所のラベルのコード", "Label codes for the places Queria fixed in this row")},
        ],
    }
    if "ods_no" in item:
        doc["columns"].append({
            "name": "national_key",
            "description": lang(
                "公開元の全国地方公共団体コードと項目に、原典の識別子または Queria が行の値から作った識別子を組み合わせたキー",
                "Key combining the publisher's local government code and item with the source identifier or an identifier Queria created from the row values",
            ),
        })
    if item.get("sources_only"):
        doc["title"] = lang(item["name"], item["name_en"])
        doc["description"] = lang(
            item.get("table_description", f"自治体が公開した「{item['name']}」を、{basis(item)}たものです。出典と利用条件を各行に記録します。"),
            item.get("table_description_en", f"This table contains the municipality's {item['name_en']}, {basis_en(item)}. Each row records its source and license."),
        )
        # tabledoc rejects a description beside a disabled dbt model. Only the
        # municipalities that publish a scoped table get its description.
        for m in registry.targets():
            if registry.applies(item, m["lg_code"]):
                city_dir = ROOT / registry.directory(m) / m["dataset"]
                describe_table(city_dir, "ods", registry.table(item), doc)
    else:
        write(base / f"mart/{registry.table(item)}.tabledoc.yml", dump(doc))
    if item.get("city_only"):
        return
    everyone = doc | {
        "title": lang(f"{item['name']}（標準形式、全国の自治体）", f"{item['name_en']} (standard format, all municipalities)"),
        "description": lang(
            doc["description"]["ja"].replace("自治体が公開した", "各自治体が公開した")
            .replace(CAVEATS, "全国の都道府県・市区町村の行をまとめています。" + CAVEATS),
            doc["description"]["en"].replace("published by municipalities", "published by each municipality")
            .replace(CAVEATS_EN, " It combines the rows of all prefectures and municipalities across Japan." + CAVEATS_EN),
        ),
    }
    if item.get("sources_only"):
        everyone["title"] = lang(f"{item['name']}（全国集約）", f"{item['name_en']} (nationwide collection)")
        everyone["description"] = lang(
            doc["description"]["ja"] + "\n\n対象市区町村の公開表をまとめたものです。",
            doc["description"]["en"] + "\n\nThis table combines the public tables of the participating municipalities.",
        )
    theme(item, everyone)


def theme(item: dict, table_doc: dict) -> None:
    """themes/<dataset>: the item's rows of every municipality, as a dataset of its own."""
    i, name = item["id"], item["dataset"]
    base = ROOT / f"themes/{name}"
    project(base, name, ["ods"], standard_tables=["ods.*"], row_group_size=4096)
    models = base / "models/ods"
    write(models / f"raw/raw_{i}.sql", HEADER + "{# main.py が全自治体の ods から集めた行 #}\n\n"
          f"select * from read_parquet('build/{i}.parquet')\n")
    write(models / f"stg/stg_{i}.sql", HEADER + f"select * from {{{{ ref('raw_{i}') }}}}\n")
    write(models / f"mart/{registry.table(item)}.sql", HEADER + f"select * from {{{{ ref('stg_{i}') }}}}\n")
    describe_table(base, "models/ods/mart", registry.table(item), table_doc)
    doc = {
        "$schema": "https://tabledoc.queria.io/schemas/dataset/v1.json",
        "name": name,
        "title": lang(f"{item['name']}（全国の自治体）", f"{item['name_en']} (all municipalities)"),
        "description": lang(
            f"各自治体が公開した「{item['name']}」を、{basis(item)}、全国分を 1 つのテーブルにまとめたデータセットです。"
            "都道府県・市区町村ごとのデータセット（pref_tokyo・kurume など）から作っています。\n\n"
            "どの自治体が公開しているか、ファイルが定義書とどう違うかは open_data_coverage にあります。\n\n"
            "出典：各自治体が公開したオープンデータ（行ごとの URL は source_url の列にあります）。Queria が加工したものです。",
            f"A dataset that combines the \"{item['name_en']}\" published by each municipality, {basis_en(item)}, for all of Japan in one table. "
            "It is built from the datasets of each prefecture and municipality (such as pref_tokyo and kurume).\n\n"
            "Which municipalities publish the data, and how each file differs from the specification, are in open_data_coverage.\n\n"
            "Source: Open data published by each municipality (the URL of each row is in the source_url column). Processed by Queria.",
        ),
        "topics": dataset_topics([*topics(item), "オープンデータ", item["name"]], {item["name"]: item["name_en"]}),
        "language": "ja",
        "spatial_coverage": ["JP"],
        "licenses": item.get("licenses", ["CC-BY-4.0"]),
        "schemas": [ods_schema(lang(item["name"], item["name_en"]) if "basis" in item else None)],
    }
    if "city_codes" in item:
        doc["description"] = lang(
            f"各市区町村が公開した「{item['name']}」を、{basis(item)}、全国分を 1 つのテーブルにまとめたデータセットです。"
            "収録している市区町村と各行の出典、利用条件は収録テーブルで確認できます。",
            f"A dataset that combines the \"{item['name_en']}\" published by each municipality, {basis_en(item)}, for all of Japan in one table. "
            "The municipalities included and the source and terms of use of each row can be checked in the included table.",
        )
    if item.get("sources_only"):
        doc["title"] = table_doc["title"]
        doc["description"] = lang(
            f"対象の市区町村が公開した「{item['name']}」を、{basis(item)}、1つのテーブルにまとめたデータセットです。各行に元のファイルと利用条件を記録します。",
            f"This dataset combines the {item['name_en']} from the participating municipalities, {basis_en(item)}. Each row records the source file and license.",
        )
    if source_note := item.get("source_note"):
        doc["description"]["ja"] += "\n\n" + source_note.strip()
        doc["description"]["en"] += "\n\n" + item["source_note_en"].strip()
    attributions = item.get("source_attributions", {})
    attributions_en = item.get("source_attributions_en", {})
    if i == "chiban":
        # Keep the full credits in a published document so the bilingual catalog index fits.
        sections = ["# 地番参考図の出典と利用条件", *attributions.values(),
                    "# Parcel map sources and terms of use", *attributions_en.values()]
        write(base / "sources.md", "\n\n".join(section.strip() for section in sections) + "\n")
        doc["description"]["ja"] += "\n\n出典と利用条件の一覧は、ドキュメントの「地番参考図の出典と利用条件」にあります。"
        doc["description"]["en"] += "\n\nSee Parcel map sources and terms of use in the dataset documents."
    else:
        for page, attribution in attributions.items():
            doc["description"]["ja"] += "\n\n" + attribution.strip()
            doc["description"]["en"] += "\n\n" + attributions_en[page].strip()
    describe(base, doc)
    write(base / "main.py", f'''"""{item['name']}の全国のデータセットを作る。shared/scripts/build-fdl.sh がこのディレクトリで実行する"""

import runpy
import sys

sys.path.insert(0, "../..")
runpy.run_path("../../scripts/build_theme.py", run_name="__main__")
''')


def project(base: Path, name: str, schemas: list[str], standard_tables: list[str] = (),
            scoped_items: list[str] = (), row_group_size: int | None = None) -> None:
    """The dbt project and profile of a dataset directory two levels below the root.

    Public names drop the schema, dataset and layer from a mart model's name (public_names), and
    standard_tables are the tables that keep the names of the standard they copy.
    A municipality's own tables, besides the items, are in city_models/ with their macros in
    macros/ and their tests in tests/; fetch.py gets the files they read.
    A small row_group_size lets readers get one municipality's rows without decoding the others.
    """
    own = sorted(d.name for d in (base / "city_models").glob("*") if d.is_dir())
    schemas = list(dict.fromkeys(schemas + own))
    paths = ('model-paths: ["models", "city_models"]\n'
             'macro-paths: ["../../shared/macros", "macros"]\n'
             'test-paths: ["tests"]') if own else (
             'model-paths: ["models"]\n'
             'macro-paths: ["../../shared/macros"]')
    extensions = "httpfs, ducklake, sqlite, spatial" if own else "httpfs, ducklake, sqlite"
    standard = ("\n  standard_tables: [" + ", ".join(f'"{t}"' for t in standard_tables) + "]") if standard_tables else ""
    scoped = f"\n  scoped_ods_items: [{', '.join(scoped_items)}]" if scoped_items else ""
    row_groups = f"""# 市区町村ごとに読めるように、行グループを小さくする
on-run-start:
  - "CALL {name}.set_option('parquet_row_group_size', {row_group_size})"
""" if row_group_size else ""
    layers = "".join(f"""
    {schema}:
      raw:
        +materialized: ephemeral
      stg:
        +materialized: ephemeral""" for schema in schemas)
    write(base / "dbt_project.yml", f"""# scripts/generate.py が書いたファイル
name: "{name}"
version: "1.0.0"
profile: "{name}"
{paths}
clean-targets: ["target", "dbt_packages"]
{row_groups}vars:
  public_names: true{standard}{scoped}
models:
  {name}:
    +database: {name}
    +materialized: table{layers}
""")
    write(base / "profiles.yml", f"""# scripts/generate.py が書いたファイル
{name}:
  target: default
  outputs:
    default:
      type: duckdb
      path: ":memory:"
      database: {name}
      schema: main
      threads: 1
      extensions: [{extensions}]
      attach:
        - path: "ducklake:{{{{ env_var('FDL_WORKING') }}}}"
          alias: {name}
          is_ducklake: true
          options:
            DATA_PATH: "{{{{ env_var('FDL_DATA_PATH') }}}}"
            OVERRIDE_DATA_PATH: true
            META_TYPE: "'sqlite'"
            DATA_INLINING_ROW_LIMIT: 0
""")
    write(base / ".dbtignore", "*.tabledoc.yml\n" + ("*.fdl.yml\n" if is_v2(base) else ""))


PREFECTURES_EN = {
    "北海道": "Hokkaido", "青森県": "Aomori", "岩手県": "Iwate", "宮城県": "Miyagi", "秋田県": "Akita",
    "山形県": "Yamagata", "福島県": "Fukushima", "茨城県": "Ibaraki", "栃木県": "Tochigi", "群馬県": "Gunma",
    "埼玉県": "Saitama", "千葉県": "Chiba", "東京都": "Tokyo", "神奈川県": "Kanagawa", "新潟県": "Niigata",
    "富山県": "Toyama", "石川県": "Ishikawa", "福井県": "Fukui", "山梨県": "Yamanashi", "長野県": "Nagano",
    "岐阜県": "Gifu", "静岡県": "Shizuoka", "愛知県": "Aichi", "三重県": "Mie", "滋賀県": "Shiga",
    "京都府": "Kyoto", "大阪府": "Osaka", "兵庫県": "Hyogo", "奈良県": "Nara", "和歌山県": "Wakayama",
    "鳥取県": "Tottori", "島根県": "Shimane", "岡山県": "Okayama", "広島県": "Hiroshima", "山口県": "Yamaguchi",
    "徳島県": "Tokushima", "香川県": "Kagawa", "愛媛県": "Ehime", "高知県": "Kochi", "福岡県": "Fukuoka",
    "佐賀県": "Saga", "長崎県": "Nagasaki", "熊本県": "Kumamoto", "大分県": "Oita", "宮崎県": "Miyazaki",
    "鹿児島県": "Kagoshima", "沖縄県": "Okinawa",
}
KINDS_EN = {"市": "City", "町": "Town", "村": "Village", "区": "Ward"}


def prefecture_en(prefecture: str) -> str:
    """The English name of a prefecture with its kind: Hokkaido, Tokyo Metropolis, Osaka Prefecture."""
    name = PREFECTURES_EN[prefecture]
    return {"北海道": name, "東京都": f"{name} Metropolis", "京都府": f"{name} Prefecture", "大阪府": f"{name} Prefecture"}.get(
        prefecture, f"{name} Prefecture")


def name_en(m: dict) -> str:
    """The English name of a municipality, romanized from its dataset name (kurume -> Kurume City).

    A dataset name that starts with its prefecture (tokyo_fuchu) or ends with its kind (hiroshima_fuchu_city)
    was made unique that way, so the prefecture follows the name (Fuchu City, Tokyo).
    """
    if registry.is_prefecture(m["lg_code"]):
        return prefecture_en(m["name"])
    word = m["dataset"]
    prefecture = PREFECTURES_EN[m["prefecture"]]
    unique = False
    if word.startswith(prefecture.lower() + "_"):
        word, unique = word[len(prefecture) + 1:], True
    for kind in ("city", "town", "vill"):
        if word.endswith("_" + kind):
            word, unique = word[: -len(kind) - 1], True
    kind = KINDS_EN[m["name"][-1]]
    result = f"{word.replace('_', ' ').title()} {kind}"
    return f"{result}, {prefecture}" if unique else result


def city_schemas() -> list[dict]:
    """The schemas every municipality has. What the hidden ones hold is said here, not in the dataset description."""
    return [
        ods_schema(),
        {"name": "checks", "description": lang(
            "公開されたファイルを定義書と照らした結果（段階と定義書との違い）です。"
            "段階は公開されたファイルで決め、Queria が直したあとの行では決めません。",
            "The result of comparing each published file with the specification (the stage and the differences from the specification). "
            "The stage is decided by the published file, not by the rows after Queria's corrections.",
        ), "hidden": True},
        {"name": "notices", "description": lang(
            "公式サイトを巡回して集めた入札公告・入札結果・プロポーザル・補助金と助成のページです（全国分は municipal_notices）。",
            "The bid notices, bid results, proposals, and subsidy and grant pages collected by crawling the official website "
            "(the nationwide data is in municipal_notices).",
        ), "hidden": True},
    ]


def city(m: dict, all_items: list[dict]) -> None:
    name = m["dataset"]
    scoped_items = [item for item in all_items if item.get("sources_only") and registry.applies(item, m["lg_code"])]
    base = ROOT / registry.directory(m) / name
    own = yaml.safe_load((base / "city.yml").read_text()) if (base / "city.yml").exists() else {}
    project(base, name, ["ods", "checks", "notices"], standard_tables=["ods.*", *own.get("standard_tables", [])],
            scoped_items=[item["id"] for item in scoped_items])
    prefecture = registry.is_prefecture(m["lg_code"])
    place = m["name"] if prefecture else m["prefecture"] + m["name"]
    place_en = name_en(m) if prefecture else f"{name_en(m)}, {prefecture_en(m['prefecture'])}"
    if not prefecture and ", " in name_en(m):
        place_en = f"{name_en(m)}"
    # The summary comes first and the paragraph on the source last. What a municipality
    # adds (city.yml, its scoped items) goes between them.
    summary = lang(
        f"{place}が公開しているオープンデータです。自治体標準オープンデータセットの項目を、定義書の列名と並びにそろえて収録しています。",
        f"Open data published by {place_en}. It has the items of the Standard Open Dataset for Local Governments, "
        "arranged with the column names and order of the specification.",
    )
    credit = lang(
        f"出典：{m['name']}（各ファイルの URL は checks.source に、巡回したページの URL は notices.notice にあります）。"
        "Queria が加工したものです。",
        f"Source: {name_en(m)} (the URL of each file is in checks.source, and the URL of each crawled page is in notices.notice). "
        "Processed by Queria.",
    )
    middle = {
        "ja": [own["description"].strip()] if "description" in own else [],
        "en": [own["description_en"].strip()] if "description" in own else [],
    }
    doc = {
        "$schema": "https://tabledoc.queria.io/schemas/dataset/v1.json",
        "name": name,
        "title": lang(f"{m['name']}のオープンデータ", f"Open data of {name_en(m)}"),
        "description": summary,
        "topics": ["自治体標準オープンデータセット", "オープンデータ", *dict.fromkeys([m["prefecture"], m["name"]])],
        "language": "ja",
        "spatial_coverage": [m["lg_code"]],
        "licenses": ["CC-BY-4.0"],
        "contributors": [{"id": "publisher", "title": m["name"], "roles": ["rightsHolder"]}],
    }
    for item in scoped_items:
        source = next(source for source in item["sources"] if source["lg_code"] == m["lg_code"])
        middle["ja"].append(f"「{item['name']}」も収録します。元のファイルと利用条件は各行に記録します。")
        middle["en"].append(f"The dataset also includes {item['name_en']}. Each row records its source file and license.")
        if (license := source.get("license")) in item.get("licenses", []) and license not in doc["licenses"]:
            doc["licenses"].append(license)
    doc["description"] = {k: "\n\n".join([summary[k], *middle[k], credit[k]]) for k in ("ja", "en")}
    for item in all_items:
        sources = item.get("sources", [])
        city_pages = {source.get("page_url") for source in sources if source["lg_code"] == m["lg_code"]}
        if gsi_evacuation.PAGE in city_pages and gsi_evacuation.LICENSE_DEFINITION not in doc["licenses"]:
            doc["licenses"].append(gsi_evacuation.LICENSE_DEFINITION)
        for page, attribution in item.get("source_attributions", {}).items():
            if page in city_pages:
                doc["description"]["ja"] += "\n\n" + attribution.strip()
                doc["description"]["en"] += "\n\n" + item["source_attributions_en"][page].strip()
    # カードの絵。市区町村の形を scripts/covers.py が描く
    if (base / "cover.png").exists():
        doc["image"] = "cover.png"
    for key, value in own.items():
        # The municipality's own description is already in place; lists are added to, other keys set
        if key in ("description", "description_en", "standard_tables"):
            continue
        if isinstance(value, list):
            doc[key] = doc.get(key, []) + [v for v in value if v not in doc.get(key, [])]
        else:
            doc[key] = value
    doc["topics"] = dataset_topics(
        doc["topics"], {m["prefecture"]: prefecture_en(m["prefecture"]), m["name"]: name_en(m)}
        | {item["name"]: item["name_en"] for item in all_items})
    ods, *hidden = city_schemas()
    schemas = {"ods": ods} | {schema["name"]: schema for schema in doc.get("schemas", [])}
    for schema in hidden:
        schemas.setdefault(schema["name"], schema)["hidden"] = True
    doc["schemas"] = list(schemas.values())
    describe(base, doc, shared=city_schemas())
    fetch = ('sys.path.insert(0, ".")\nrunpy.run_path("fetch.py", run_name="__main__")\n') if (base / "fetch.py").exists() else ""
    write(base / "main.py", f'''"""{m['name']}のデータセットを作る。shared/scripts/build-fdl.sh がこのディレクトリで実行する"""

import runpy
import sys

sys.path.insert(0, "../..")
{fetch}runpy.run_path("../../scripts/build_city.py", run_name="__main__")
''')
    link = base / "models"
    if not link.exists():
        link.symlink_to("../../models")
    if is_v2(base) and not (base / "descriptions").exists():
        (base / "descriptions").symlink_to("../../descriptions")


def main() -> None:
    all_items = items()
    for item in all_items:
        item_models(item)
        if item.get("ods_no"):
            write(ROOT / f"shacl/{item['id']}.shacl.ttl", shacl.shapes(item, item["columns"]))
    shared_descriptions()
    catalog_items = [i for i in all_items if "city_codes" not in i]
    for m in registry.targets():
        city(m, catalog_items)


if __name__ == "__main__":
    main()
