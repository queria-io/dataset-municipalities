from datetime import date

import pytest

from municipalities import polling_place, read
from scripts import build_city

NAGOYA_URL = "https://example.jp/chikusa.csv"
NAKA_URL = "https://example.jp/naka.csv"
TODAY = date(2026, 12, 29)


def _polling_item(monkeypatch, files):
    monkeypatch.setattr(read, "download", lambda url, *args: files[url].encode())
    monkeypatch.setattr(build_city.time, "sleep", lambda seconds: None)
    item = next(i for i in build_city.load_items() if i["id"] == "polling_place")
    source = {
        "lg_code": "231002",
        "title": "【名古屋市】投票区・投票所一覧",
        "page_url": "https://example.jp/",
        "url": NAGOYA_URL,
        "additional_urls": [url for url in files if url != NAGOYA_URL],
        "format": "CSV",
        "license": "cc-by-40-intl",
        "aliases": {"投票区": "投票区名", "区域": "説明"},
        "layout": "nagoya_polling",
    }
    return item | {"sources": [source]}


def test_nagoya_polling_splits_ward_addresses_and_collapses_naka(monkeypatch):
    files = {
        NAGOYA_URL: (
            "投票区,区域,投票所\n"
            "大和,○○一丁目,みどり小学校 体育館(千種区○○一丁目1番1号)\n"
            "江西,○○二丁目,みどり学園（旧みどり小学校）プレイルーム(西区○○二丁目2番2号)\n"
            "榎,○○一丁目,みどり小学校 プレイルーム(仮設校舎)(西区○○一丁目3番3号)\n"
        ),
        NAKA_URL: (
            "区域,区域(番・号),投票所,投票所所在地,投票区名\n"
            "○○一丁目,全域,みどり小学校\u3000視聴覚室,○○三丁目４番５号,新栄東\n"
            "○○二丁目,１番１号～１番９号,みどり小学校\u3000視聴覚室,○○三丁目４番５号,新栄東\n"
            "○○二丁目,２番～１７番,みどり小学校\u3000視聴覚室,○○三丁目４番５号,新栄東\n"
            "○○三丁目,全域,中区役所\u3000会議室,○○四丁目１番８号,栄東\n"
        ),
    }
    source, result = build_city.judge_item({"lg_code": "231002"}, _polling_item(monkeypatch, files), TODAY)
    assert source.url == NAGOYA_URL
    assert [(r["投票区名"], r["名称"], r["連結表記"], r["説明"], r["_source_url"]) for r in result.rows] == [
        ("大和", "みどり小学校 体育館", "千種区○○一丁目1番1号", "○○一丁目", NAGOYA_URL),
        ("江西", "みどり学園（旧みどり小学校）プレイルーム", "西区○○二丁目2番2号", "○○二丁目", NAGOYA_URL),
        ("榎", "みどり小学校 プレイルーム(仮設校舎)", "西区○○一丁目3番3号", "○○一丁目", NAGOYA_URL),
        (
            "新栄東",
            "みどり小学校\u3000視聴覚室",
            "中区○○三丁目４番５号",
            "○○一丁目,○○二丁目(１番１号～１番９号,２番～１７番)",
            NAKA_URL,
        ),
        ("栄東", "中区役所\u3000会議室", "中区○○四丁目１番８号", "○○三丁目", NAKA_URL),
    ]
    assert len({r["national_key"] for r in result.rows}) == 5
    assert all("rearranged_layout" in r["_fixes"] for r in result.rows)
    assert {i.label for i in result.issues} >= {"other_format", "rearranged_layout"}


@pytest.mark.parametrize("place", ["みどり小学校(仮設校舎)", "みどり小学校", "みどり小学校(旧○○区役所2階"])
def test_nagoya_polling_rejects_parentheses_without_a_ward_address(place):
    with pytest.raises(ValueError, match="address in parentheses"):
        polling_place.nagoya([["投票区", "区域", "投票所"], ["大和", "○○一丁目", place]])


def test_nagoya_polling_fails_when_any_ward_breaks_format(monkeypatch):
    files = {
        NAGOYA_URL: "投票区,区域,投票所\n大和,○○一丁目,みどり小学校(千種区○○一丁目1番1号)\n",
        NAKA_URL: "投票区,区域,投票所\n新栄東,○○一丁目,みどり小学校\n",
    }
    with pytest.raises(ValueError, match="address in parentheses"):
        build_city.judge_item({"lg_code": "231002"}, _polling_item(monkeypatch, files), TODAY)


def test_nagoya_naka_fails_on_partial_columns_or_conflicting_polling_places(monkeypatch):
    files = {
        NAGOYA_URL: "投票区,区域,投票所\n大和,○○一丁目,みどり小学校(千種区○○一丁目1番1号)\n",
        NAKA_URL: "区域,投票所,投票所所在地,投票区名\n○○一丁目,みどり小学校,○○三丁目,新栄東\n",
    }
    with pytest.raises(ValueError, match="Expected the columns"):
        build_city.judge_item({"lg_code": "231002"}, _polling_item(monkeypatch, files), TODAY)

    conflicting = {
        NAGOYA_URL: "投票区,区域,投票所\n大和,○○一丁目,みどり小学校(千種区○○一丁目1番1号)\n",
        NAKA_URL: (
            "区域,区域(番・号),投票所,投票所所在地,投票区名\n"
            "○○一丁目,全域,みどり小学校,○○三丁目,新栄東\n"
            "○○二丁目,全域,別の小学校,○○四丁目,新栄東\n"
        ),
    }
    with pytest.raises(ValueError, match="Multiple polling places"):
        build_city.judge_item({"lg_code": "231002"}, _polling_item(monkeypatch, conflicting), TODAY)


TOKUNOSHIMA_ROWS = [
    ["全国地方公共団体コード", "名称", "所在地_連結表記", "緯度", "経度"],
    ["011002", "公共施設A", "徳之島町○○", "43.2", "141.3"],
    ["465305", "公共施設B", "徳之島町△△", "", ""],
    [],
    ["第１投票区"],
    ["公共施設A"],
    ["7:00"],
    ["第２投票区"],
    ["公共施設B"],
    ["7:00"],
]


def test_tokunoshima_uses_venues_and_districts_without_sample_location_data(monkeypatch):
    raw = "\n".join(",".join(row) for row in TOKUNOSHIMA_ROWS).encode()
    monkeypatch.setattr(build_city.read, "download", lambda *args: raw)
    monkeypatch.setattr(build_city.file_dates, "enrich", lambda code, source: source)
    item = next(item for item in build_city.load_items() if item["id"] == "polling_place")

    files = {}
    _, result = build_city.judge_item({"lg_code": "465305"}, item, TODAY, files)

    assert [(row["投票区名"], row["名称"]) for row in result.rows] == [
        ("第1投票区", "公共施設A"),
        ("第2投票区", "公共施設B"),
    ]
    # The preview keeps the table as published
    assert files["polling_place"].rows[1][0] == "011002"
    assert all(row["全国地方公共団体コード"] == "465305" for row in result.rows)
    assert all(not row["緯度"] and not row["経度"] for row in result.rows)
    assert len({row["national_key"] for row in result.rows}) == 2


def test_tokunoshima_rejects_an_unmatched_district_instead_of_losing_a_venue():
    with pytest.raises(ValueError, match="unique venue"):
        polling_place.tokunoshima(TOKUNOSHIMA_ROWS[:8] + [["公共施設A"]] + TOKUNOSHIMA_ROWS[9:])
