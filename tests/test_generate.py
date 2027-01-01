import json

import pytest
import yaml

from scripts import generate


@pytest.mark.parametrize(
    ("directory", "municipality"),
    [
        ("cities", {"dataset": "nerima", "lg_code": "131202", "name": "練馬区", "prefecture": "東京都"}),
        ("prefectures", {"dataset": "pref_tokyo", "lg_code": "130001", "name": "東京都", "prefecture": "東京都"}),
    ],
)
def test_generated_municipal_schema_visibility(tmp_path, monkeypatch, directory, municipality):
    monkeypatch.setattr(generate, "ROOT", tmp_path)
    base = tmp_path / directory / municipality["dataset"]
    base.mkdir(parents=True)
    custom_schemas = [{"name": "population", "title": "人口"}, {"name": "checks", "title": "検証結果"}]
    (base / "city.yml").write_text(yaml.safe_dump({"schemas": custom_schemas}))

    generate.city(municipality, [{"id": "aed", "name": "AED", "name_en": "AED"}])

    doc = yaml.safe_load((base / "tabledoc.yml").read_text())
    # 隠すスキーマの説明はスキーマに書く。city.yml が同じ名前のスキーマを書いたときは、その内容を使う
    notices = doc["schemas"][-1].pop("description")
    assert set(notices) == {"ja", "en"}
    assert "checks スキーマ" not in doc["description"]["ja"]
    assert doc["description"]["ja"].split("\n\n")[-1].startswith("出典：")
    assert doc["schemas"] == [
        {"name": "ods", "title": {"ja": "自治体標準オープンデータセット", "en": "Standard Open Dataset for Local Governments"}},
        {"name": "population", "title": "人口"},
        {"name": "checks", "title": "検証結果", "hidden": True},
        {"name": "notices", "hidden": True},
    ]


def test_a_dataset_with_a_datapackage_is_described_for_fdl_v2(tmp_path, monkeypatch):
    monkeypatch.setattr(generate, "ROOT", tmp_path)
    base = tmp_path / "cities/uji"
    base.mkdir(parents=True)
    (base / "datapackage.json").write_text('{"fdl:id": "01a2b5a4-c59c-784c-a94d-a5d0e0a7e7b7"}')
    (base / "city.yml").write_text('temporal_coverage: {start: "2003-04-01", end: null}\n')
    uji = {"dataset": "uji", "lg_code": "262048", "name": "宇治市", "prefecture": "京都府"}

    generate.city(uji, [{"id": "aed", "name": "AED", "name_en": "AED"}])

    package = json.loads((base / "datapackage.json").read_text())
    assert package["fdl:id"] == "01a2b5a4-c59c-784c-a94d-a5d0e0a7e7b7"
    assert package["temporal_coverage"] == {"start": "2003-04-01"}
    assert "schemas" not in package
    assert not (base / "tabledoc.yml").exists()
    # 全部の市区町村に共通のスキーマは descriptions/ で説明する
    assert not (base / "schemas").exists()
    checks = yaml.safe_load((generate.Path(generate.__file__).resolve().parents[1] / "descriptions/checks.fdl.yml").read_text())
    assert (checks["schema"], checks["hidden"]) == ("checks", True)
    assert "*.fdl.yml" in (base / ".dbtignore").read_text().splitlines()


def test_every_shared_description_has_its_fdl_v2_form():
    tabledoc = {(p.parent.parent.name, p.name.split(".")[0]) for p in (generate.ROOT / "models").glob("*/mart/*.tabledoc.yml")}
    fdl = {(p.parent.name, p.name.split(".")[0]) for p in (generate.ROOT / "descriptions").glob("*/*.fdl.yml")}
    assert fdl == tabledoc


def test_a_city_model_does_not_take_the_name_of_an_item_the_city_builds():
    # An item's models are off unless the city builds it, so only then dbt finds two models of one name.
    models = {path.stem for path in (generate.ROOT / "models").rglob("*.sql")}
    for project in generate.ROOT.glob("*/*/dbt_project.yml"):
        items = (yaml.safe_load(project.read_text()).get("vars") or {}).get("scoped_ods_items", [])
        own = {path.stem for path in (project.parent / "city_models").rglob("*.sql")}
        built = {f"{layer}{item}" for item in items for layer in ("raw_", "stg_", "")} & models
        assert not own & built, project.parent.name
