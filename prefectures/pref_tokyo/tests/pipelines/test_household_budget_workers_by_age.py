"""都民のくらしむき 第19表（勤労者世帯・世帯主年齢階層別）の CSV から階層 × 項目の行を取り出す処理のテスト。"""

import json

import pytest

from pipelines import household_budget_workers_by_age as target
from pipelines.household_budget_by_income import _parse

_TITLE = "第１９表　世帯主年齢階層別１世帯当たり年平均１か月間の収入と用途別生計支出　―勤労者世帯―"
_CSV = """"項目","階層","大分類","中分類","小分類","項目名","都平均／実数（円）","都平均／構成比（％）","30歳未満／実数（円）","30歳未満／構成比（％）"
"0","0","0","0","0","世帯数分布",10000,-,378,-
"1","0","0","0","0","受取","1,103,386",-,768567,-
"1","1","0","0","0","実収入",585818,100,417095,100
"1","2","0","0","0","経常収入",578057,98.7,411816,98.7
"2","0","0","0","0","支払",1103387,-,768567,-
"2","1","0","0","0","実支出",468862,-,359711,-
"2","2","0","0","0","生計支出",367193,-,306350,-
"2","1","0","0","0","繰越金",78889,-,1000,-
"3","0","0","0","0","現物総額",10826,100,900,100
"3","1","0","0","0","勤め先収入",2703,25,300,33
"3","0","0","0","0","現物総額",10826,100,900,100
"3","1","0","0","0","食料",5851,54,600,67
"3","0","0","0","0","可処分所得",484149,-,300000,-
"3","0","0","0","0","黒字",133486,-,-5000,-
"3","1","0","0","0","金融資産純増",90640,-,-6000,-
"3","3","0","0","0","貯蓄純増",87566,-,-,-
"","","","","","","","","",""
"{title}","","","","","","","","",""
"""


def _records(text: str) -> list[dict]:
    return target._merge_repeated(
        _parse(text, 2017, class_field="age_class", root_items=target._ROOT_ITEMS)
    )


def test_items_are_named_with_their_parents():
    young = {r["item"]: r["value"] for r in _records(_CSV) if r["age_class"] == "30歳未満"}
    assert list(young) == [
        "世帯数分布",
        "受取",
        "実収入",
        "実収入／経常収入",
        "支払",
        "実支出",
        "実支出／生計支出",
        "繰越金",
        "現物総額",
        "現物総額／勤め先収入",
        "現物総額／食料",
        "可処分所得",
        "黒字",
        "黒字／金融資産純増",
        "黒字／金融資産純増／貯蓄純増",
    ]
    assert young["黒字"] == "-5000"


def test_root_does_not_pass_to_items_after_another_level_zero_item():
    text = _CSV.replace('"黒字"', '"その他の額"')
    items = {r["item"] for r in _records(text)}
    assert "金融資産純増" in items
    assert "現物総額／金融資産純増" not in items


def test_repeated_item_with_another_value_is_an_error():
    before, _, after = _CSV.rpartition('"現物総額",10826')
    with pytest.raises(ValueError, match="同じ項目の値が違います"):
        _records(f'{before}"現物総額",99999{after}')


def _site(title: str) -> dict[str, str]:
    base = "https://www.toukei.metro.tokyo.lg.jp"
    page = '<a href="/seikei/2017/sb17q00000.htm"></a>'
    return {
        target.INDEX_URL: page,
        f"{base}/seikei/2017/sb17q00000.htm": page
        + '<a href="/seikei/2017/sb17qv1900.csv"></a>',
        f"{base}/seikei/2017/sb17qv1900.csv": _CSV.replace("{title}", title),
    }


@pytest.mark.parametrize("title", [_TITLE, _TITLE.replace("勤労者世帯", "　勤労者世帯　")])
def test_download(tmp_path, monkeypatch, title):
    monkeypatch.setattr(target, "_get", _site(title).__getitem__)
    target.download_household_budget_workers_by_age(str(tmp_path))
    records = [json.loads(x) for x in (tmp_path / target._OUTPUT_FILENAME).open()]
    assert len(records) == 15 * 2
    assert "growth_rate" not in records[0]
    source = json.loads((tmp_path / target._SOURCE_FILENAME).read_text())
    assert (source["report_year"], source["row_count"]) == ("2017", 30)


@pytest.mark.parametrize(
    "title",
    [
        _TITLE.replace("勤労者世帯", "全世帯"),
        _TITLE.replace("世帯主年齢階層別", "世帯人員別"),
        _TITLE.replace("第１９表", "第２０表"),
    ],
)
def test_download_fails_when_the_table_is_another_one(tmp_path, monkeypatch, title):
    monkeypatch.setattr(target, "_get", _site(title).__getitem__)
    with pytest.raises(RuntimeError, match="勤労者世帯の表ではありません"):
        target.download_household_budget_workers_by_age(str(tmp_path))
    assert not (tmp_path / target._OUTPUT_FILENAME).exists()
