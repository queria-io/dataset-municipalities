from datetime import date
from urllib.parse import quote

import pytest

from municipalities import catalog, hokkaido_hospital as hospital, site
from scripts import build_city


@pytest.fixture
def directory(monkeypatch):
    item = next(i for i in build_city.load_items() if i["id"] == "hospital")
    files = {
        hospital.PAGE[:-5] + f"/resource/{i}/" + quote(f"0{i}_{kind}_北海道_緯度経度付き.csv"): kind
        for i, kind in enumerate((*hospital.KINDS, "薬局"), 1)
    }
    labels = dict.fromkeys(files, "CC-BY")
    monkeypatch.setattr(catalog, "harp_metadata", lambda page: ("北海道", labels))
    monkeypatch.setattr(build_city, "find", lambda *args: None)

    def get(url, *, same_origin):
        assert same_origin and files[url] != "薬局"
        return (f"{hospital.PUBLISHER},都道府県名,市町村,名称,所在地,医療機関の種類,No\n"
                f"010006,北海道,標津町,例示施設,標津郡標津町○○,{files[url]},1\n"
                f"010006,北海道,中標津町,別施設,標津郡中標津町○○,{files[url]},2\n").encode()

    monkeypatch.setattr(site, "get_bytes", get)
    hospital.table.cache_clear()
    yield item, labels
    hospital.table.cache_clear()


def test_three_kinds_keep_publisher_and_source_without_neighbour(directory):
    item, labels = directory
    city = {"lg_code": "016934", "name": "標津町"}
    source, result = build_city.judge_item(city, item, date.today())
    assert source.license == "CC-BY"
    assert [r["医療機関の種類"] for r in result.rows] == list(hospital.KINDS)
    assert [r["_source_url"] for r in result.rows] == list(labels)[:3]
    assert len({r["national_key"] for r in result.rows}) == 3
    assert all(r["全国地方公共団体コード"] == "010006" and r["所在地_市区町村"] == "標津町"
               and r["所在地_連結表記"] == "標津郡標津町○○" for r in result.rows)
    assert build_city.judge_item({"lg_code": "011002"}, item, date.today()) == (None, None)


def test_changed_terms_or_missing_file_do_not_replace_directory(directory):
    _, labels = directory
    url = next(iter(labels))
    labels[url] = "CC-BY-ND"
    with pytest.raises(ValueError, match="license"):
        hospital.resources()
    del labels[url]
    with pytest.raises(ValueError, match="Incomplete"):
        hospital.resources()
