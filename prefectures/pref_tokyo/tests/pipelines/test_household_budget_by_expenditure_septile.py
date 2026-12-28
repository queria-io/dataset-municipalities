"""都民のくらしむき 生計支出7分位階層別の CSV から階層 × 項目の行を取り出す処理のテスト。"""

import json

import pytest

from pipelines import household_budget_by_expenditure_septile as target

_HEADER = '"項目","階層","大分類","中分類","小分類","項目名","都平均／実数（円）","都平均／構成比（％）","都平均／対前年増加率（％）","第1階層／実数（円）","第1階層／構成比（％）","第7階層／実数（円）","第7階層／構成比（％）"'
_ROWS = """"0","0","0","0","0","世帯数分布",10000,-,-,1429,-,1429,-
"2","2","0","0","0","生計支出",369924,-,2.5,101760,-,"1,006,029",-
"2","3","0","0","0","消費支出",351556,100.0,2.9,101760,100.0,876008,100.0
"2","4","1","0","0","食料",104143,29.6,5.5,50000,49.1,150000,17.1
"","","","","","","","","","","","",""
"""
_SEPTILE = "生計支出７分位階層別１世帯当たり年平均１か月間の用途別生計支出"
_BASE = "https://www.toukei.metro.tokyo.lg.jp"


def _csv(title: str) -> str:
    return f'{_HEADER}\n{_ROWS}"{title}","","","","","","","","","","","",""\n'


def _site(old_tables: dict[str, str]) -> dict[str, str]:
    """2011年と2012年の年報だけを持つサイト。"""
    pages = (
        '<a href="/seikei/2011/sb11q00000.htm"></a>'
        '<a href="/seikei/2012/sb12q00000.htm"></a>'
    )
    links = '<a href="/seikei/{0}/sb{1}qv0200.csv"></a><a href="/seikei/{0}/sb{1}qv0300.csv"></a>'
    return {
        target.INDEX_URL: pages,
        f"{_BASE}/seikei/2011/sb11q00000.htm": links.format(2011, 11),
        f"{_BASE}/seikei/2012/sb12q00000.htm": pages + links.format(2012, 12),
        f"{_BASE}/seikei/2011/sb11qv0200.csv": old_tables["0200"],
        f"{_BASE}/seikei/2011/sb11qv0300.csv": old_tables["0300"],
        f"{_BASE}/seikei/2012/sb12qv0200.csv": _csv(f"第２表　{_SEPTILE}　―全世帯―"),
        f"{_BASE}/seikei/2012/sb12qv0300.csv": _csv(
            "第３表　年間収入階級別１世帯当たり年平均１か月間の用途別生計支出　―全世帯―"
        ),
    }


_MONTHLY = '"第２表　主な支出及び対前年同月増加率　―全世帯―",""\n'


def test_download_picks_table_by_title(tmp_path, monkeypatch):
    site = _site({"0200": _MONTHLY, "0300": _csv(f"第３表　{_SEPTILE}　―全世帯―")})
    monkeypatch.setattr(target, "_get", site.__getitem__)
    target.download_household_budget_by_expenditure_septile(str(tmp_path))

    sources = [json.loads(x) for x in (tmp_path / "source.ndjson").open()]
    assert [(s["report_year"], s["url"][-8:]) for s in sources] == [
        ("2011", "0300.csv"),
        ("2012", "0200.csv"),
    ]
    records = [json.loads(x) for x in (tmp_path / target._OUTPUT_FILENAME).open()]
    assert len(records) == 2 * 4 * 3
    food = {
        r["expenditure_septile"]: r
        for r in records
        if r["report_year"] == "2012" and r["item"] == "生計支出／消費支出／食料"
    }
    assert set(food) == {"都平均", "第1階層", "第7階層"}
    assert (food["第1階層"]["value"], food["第1階層"]["share"]) == ("50000", "49.1")
    # 対前年増加率は都平均だけ
    assert food["都平均"]["growth_rate"] == "5.5"
    assert food["第7階層"]["growth_rate"] == ""


def test_download_fails_when_a_year_has_no_target(tmp_path, monkeypatch):
    site = _site({"0200": _MONTHLY, "0300": _MONTHLY})
    monkeypatch.setattr(target, "_get", site.__getitem__)
    with pytest.raises(RuntimeError, match="1つに決められません"):
        target.download_household_budget_by_expenditure_septile(str(tmp_path))
    assert not (tmp_path / target._OUTPUT_FILENAME).exists()


def test_is_target_accepts_title_variants():
    for title in (
        f"第２表　{_SEPTILE}　―全世帯―",
        f"第２表　{_SEPTILE}　―　全　世　帯　―　",
        f"第３表　{_SEPTILE}　―全世帯―",
    ):
        assert target._is_target(_csv(title))
    for title in (
        "第４表　年間収入７分位階層別１世帯当たり年平均１か月間の用途別生計支出　―全世帯―",
        "第２表　主な支出及び対前年同月増加率　―全世帯―",
        f"第２表　{_SEPTILE}　―勤労者世帯―",
    ):
        assert not target._is_target(_csv(title))
