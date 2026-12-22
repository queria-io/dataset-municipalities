import pytest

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
