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


def test_a_city_model_does_not_take_the_name_of_an_item_the_city_builds():
    # An item's models are off unless the city builds it, so only then dbt finds two models of one name.
    models = {path.stem for path in (generate.ROOT / "models").rglob("*.sql")}
    for project in generate.ROOT.glob("*/*/dbt_project.yml"):
        items = (yaml.safe_load(project.read_text()).get("vars") or {}).get("scoped_ods_items", [])
        own = {path.stem for path in (project.parent / "city_models").rglob("*.sql")}
        built = {f"{layer}{item}" for item in items for layer in ("raw_", "stg_", "")} & models
        assert not own & built, project.parent.name
