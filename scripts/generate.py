"""Write the files every dataset of this repository is built from.

    uv run python scripts/generate.py

Run it after changing municipalities.csv, names.csv or items/. It writes
  models/ods/*       one table per item, shared by every municipality's dataset
  cities/<dataset>/  each municipality's dbt project, profile and description
  prefectures/<dataset>/  the same for each prefecture
  themes/<dataset>/  each item's dataset of every municipality's rows
The files it writes are committed; edit this script, not them.
"""

import csv
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from municipalities import registry  # noqa: E402
# The two columns Queria adds to the definition's columns are written by build_city.py under their
# Japanese names; the stg model gives them public names.
STG_RENAME = 'select * rename ("出典URL" as source_url, "直した箇所" as corrections) from {{{{ ref(\'{raw}\') }}}}\n'
HEADER = "{# scripts/generate.py が書いたファイル。直すときはスクリプトを直す #}\n"


def write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)


def items() -> list[dict]:
    return [
        item | {"columns": list(csv.DictReader(open(ROOT / f"items/{item['id']}.columns.csv")))}
        for item in registry.items()
    ]


def basis(item: dict) -> str:
    """How the rows are made uniform: the national definition, or the item's own columns."""
    return item.get("basis", "デジタル庁「自治体標準オープンデータセット」の定義書の列名・並びにそろえ")


def topics(item: dict) -> list[str]:
    return item.get("topics", ["自治体標準オープンデータセット"])


def item_models(item: dict) -> None:
    i = item["id"]
    if "city_codes" in item:
        theme(item, {
            "$schema": "https://tabledoc.queria.io/schemas/table/v1.json",
            "title": f"{item['name']}（全国の市区町村）",
            "description": item["table_description"],
            "topics": [*topics(item), item["name"]],
            "columns": [{"name": column["name"], "description": column["description"]}
                        for column in item["columns"]],
        })
        return
    base = ROOT / "models/ods"
    write(base / f"raw/raw_{i}.sql",
          HEADER + f"{{# {item['name']}。scripts/build_city.py が直したあとの行を書く #}}\n\n"
          f"select * from read_parquet('build/ods_{i}.parquet')\n")
    write(base / f"stg/stg_{i}.sql", HEADER + STG_RENAME.format(raw=f"raw_{i}"))
    write(base / f"mart/{registry.table(item)}.sql", HEADER + f"select * from {{{{ ref('stg_{i}') }}}}\n")
    doc = {
        "$schema": "https://tabledoc.queria.io/schemas/table/v1.json",
        "title": f"{item['name']}（標準形式）",
        "description": (
            f"自治体が公開した「{item['name']}」を、{basis(item)}たものです。Queria が直した箇所は、行ごとに corrections の列にラベルのコードで記録しています。"
            "ラベルの意味は open_data_coverage の label テーブルにあります。\n\n"
            "元のファイルが定義書の形式から大きく外れているときは、行がありません。"
        ),
        "topics": [*topics(item), item["name"]],
        "columns": [
            *({"name": c["name"]} for c in item["columns"]),
            {"name": "source_url", "description": "元のファイルの URL"},
            {"name": "corrections", "description": "この行で Queria が直した箇所のラベルのコード"},
        ],
    }
    write(base / f"mart/{registry.table(item)}.tabledoc.yml", yaml.safe_dump(doc, allow_unicode=True, sort_keys=False))
    everyone = doc | {
        "title": f"{item['name']}（標準形式、全国の自治体）",
        "description": doc["description"].replace("自治体が公開した", "各自治体が公開した")
        + "\n\n全国の都道府県・市区町村の行をまとめたテーブルです。",
    }
    theme(item, everyone)


def theme(item: dict, table_doc: dict) -> None:
    """themes/<dataset>: the item's rows of every municipality, as a dataset of its own."""
    i, name = item["id"], item["dataset"]
    base = ROOT / f"themes/{name}"
    project(base, name, ["ods"], standard_tables=["ods.*"])
    models = base / "models/ods"
    write(models / f"raw/raw_{i}.sql", HEADER + "{# main.py が全自治体の ods から集めた行 #}\n\n"
          f"select * from read_parquet('build/{i}.parquet')\n")
    write(models / f"stg/stg_{i}.sql", HEADER + f"select * from {{{{ ref('raw_{i}') }}}}\n")
    write(models / f"mart/{registry.table(item)}.sql", HEADER + f"select * from {{{{ ref('stg_{i}') }}}}\n")
    write(models / f"mart/{registry.table(item)}.tabledoc.yml", yaml.safe_dump(table_doc, allow_unicode=True, sort_keys=False))
    doc = {
        "$schema": "https://tabledoc.queria.io/schemas/dataset/v1.json",
        "name": name,
        "title": f"{item['name']}（全国の自治体）",
        "description": (
            f"各自治体が公開した「{item['name']}」を、{basis(item)}、全国分を 1 つのテーブルにまとめたデータセットです。"
            "都道府県・市区町村ごとのデータセット（pref_tokyo・kurume など）から作っています。\n\n"
            "どの自治体が公開しているか、ファイルが定義書とどう違うかは open_data_coverage にあります。\n\n"
            "出典：各自治体が公開したオープンデータ（行ごとの URL は source_url の列にあります）。Queria が加工したものです。"
        ),
        "topics": [*topics(item), "オープンデータ", item["name"]],
        "language": "ja",
        "licenses": item.get("licenses", ["CC-BY-4.0"]),
    }
    if "city_codes" in item:
        doc["description"] = (
            f"各市区町村が公開した「{item['name']}」を、{basis(item)}、全国分を 1 つのテーブルにまとめたデータセットです。"
            "収録している市区町村と各行の出典、利用条件は収録テーブルで確認できます。"
        )
    if source_note := item.get("source_note"):
        doc["description"] += "\n\n" + source_note
    for attribution in item.get("source_attributions", {}).values():
        doc["description"] += "\n\n" + attribution
    write(base / "tabledoc.yml", yaml.safe_dump(doc, allow_unicode=True, sort_keys=False))
    write(base / "main.py", f'''"""{item['name']}の全国のデータセットを作る。shared/scripts/build-fdl.sh がこのディレクトリで実行する"""

import runpy
import sys

sys.path.insert(0, "../..")
runpy.run_path("../../scripts/build_theme.py", run_name="__main__")
''')


def project(base: Path, name: str, schemas: list[str], standard_tables: list[str] = ()) -> None:
    """The dbt project and profile of a dataset directory two levels below the root.

    Public names drop the schema, dataset and layer from a mart model's name (public_names), and
    standard_tables are the tables that keep the names of the standard they copy.
    A municipality's own tables, besides the items, are in city_models/ with their macros in
    macros/ and their tests in tests/; fetch.py gets the files they read.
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
vars:
  public_names: true{standard}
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
    write(base / ".dbtignore", "*.tabledoc.yml\n")


def city(m: dict, all_items: list[dict]) -> None:
    name = m["dataset"]
    item_names = [item["name"] for item in all_items]
    base = ROOT / registry.directory(m) / name
    project(base, name, ["ods", "checks", "notices"], standard_tables=["ods.*"])
    prefecture = registry.is_prefecture(m["lg_code"])
    place = m["name"] if prefecture else m["prefecture"] + m["name"]
    notices = (
        "notices スキーマは市区町村のデータセットと同じ形の表で、都道府県の公式サイトはまだ巡回していないため行がありません。"
        if prefecture else
        "notices スキーマには、公式サイトを巡回して集めた入札公告・入札結果・プロポーザル・補助金と助成のページを持ちます"
        "（全国分は municipal_notices）。"
    )
    doc = {
        "$schema": "https://tabledoc.queria.io/schemas/dataset/v1.json",
        "name": name,
        "title": f"{m['name']}のオープンデータ",
        "description": (
            f"{place}が公開している自治体標準オープンデータセットを、定義書の列名・並びにそろえたデータセットです。"
            f"対象は{'・'.join(item_names)}です。\n\n"
            "checks スキーマには、公開されたファイルを定義書と照らした結果（段階と定義書との違い）を持ちます。"
            "段階は公開されたファイルで決め、Queria が直したあとの行では決めません。\n\n"
            f"{notices}\n\n"
            f"出典：{m['name']}（各ファイルの URL は checks.source に{'' if prefecture else '、巡回したページの URL は notices.notice に'}あります）。"
            "Queria が加工したものです。"
        ),
        "topics": ["自治体標準オープンデータセット", "オープンデータ", *dict.fromkeys([m["prefecture"], m["name"]])],
        "language": "ja",
        "licenses": ["CC-BY-4.0"],
        "contributors": [{"id": "publisher", "title": m["name"], "roles": ["rightsHolder"]}],
    }
    for item in all_items:
        sources = item.get("sources", [])
        city_pages = {source.get("page_url") for source in sources if source["lg_code"] == m["lg_code"]}
        for page, attribution in item.get("source_attributions", {}).items():
            if page in city_pages:
                doc["description"] += "\n\n" + attribution
    # カードの絵。市区町村の形を scripts/covers.py が描く
    if (base / "cover.png").exists():
        doc["image"] = "cover.png"
    own = base / "city.yml"
    if own.exists():
        # The municipality's own description goes first; lists are added to, other keys set
        for key, value in yaml.safe_load(own.read_text()).items():
            if key == "description":
                doc[key] = value.strip() + "\n\n" + doc[key]
            elif isinstance(value, list):
                doc[key] = doc.get(key, []) + [v for v in value if v not in doc.get(key, [])]
            else:
                doc[key] = value
    write(base / "tabledoc.yml", yaml.safe_dump(doc, allow_unicode=True, sort_keys=False))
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


def main() -> None:
    all_items = items()
    for item in all_items:
        item_models(item)
    catalog_items = [i for i in all_items if "city_codes" not in i]
    for m in registry.targets():
        city(m, catalog_items)


if __name__ == "__main__":
    main()
