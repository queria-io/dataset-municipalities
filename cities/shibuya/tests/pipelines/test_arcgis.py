import pytest

from pipelines import arcgis
from pipelines.arcgis import config, english, targets

NAMES = {"施設名称": "facility_name"}


@pytest.mark.parametrize(("source", "name"), [
    ("施設名称", "facility_name"),
    ("選択肢12", "choice_12"),
    ("問24__ア_家庭_あなたは", "q24_a"),
    ("問24__コ_子ども", "q24_j"),
    ("問5_職業_その他_", "q5_other"),
    ("問7_あなたは自分のことを健康だと思いますか", "q7"),
    ("Q3_1_FA", "q3_1_fa"),
])
def test_english(source, name):
    assert english(source, NAMES) == name


def test_unknown_name_fails():
    with pytest.raises(KeyError):
        english("知らない列", NAMES)


def test_each_item_goes_to_one_table():
    conf = config()
    items = [i for tables in conf["tables"].values() for spec in tables.values()
             for i in spec["items"] + spec.get("same", [])]
    assert len(items) == len(set(items)) == len(targets(conf))
    assert not set(items) & set(conf.get("skip", {}))


def test_table_names_are_the_published_names():
    # 公開時に表の名前の頭のスキーマ名は外れるので、arcgis.yml にはその後の名前を書く
    conf = config()
    assert not [f"{schema}.{table}" for schema, tables in conf["tables"].items()
                for table in tables if table.startswith(f"{schema}_")]


@pytest.mark.parametrize(("stacked", "expected"), [
    (True, {"ObjectId": 7, "入館": 1, "_geometry": None}),
    (False, {"ObjectId": None, "入館": 1, "ObjectId2": 7, "_geometry": None}),
])
def test_stacked_layers_share_the_id_field(monkeypatch, stacked, expected):
    # ID が ObjectId2 で、空の ObjectId もあるレイヤー
    row = {"ObjectId": None, "入館": 1, "ObjectId2": 7}
    monkeypatch.setattr(arcgis, "get", lambda url, **query: (
        {"features": [{"properties": row}]} if query else {"objectIdField": "ObjectId2"}))
    assert arcgis.layer_rows("https://example.com/0", stacked=stacked) == [expected]
