from datetime import date

import pytest

from municipalities import read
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
        "split_address": "投票所",
        "layout": "nagoya_naka_polling",
    }
    return item | {"sources": [source]}


def test_nagoya_polling_splits_ward_addresses_and_collapses_naka(monkeypatch):
    files = {
        NAGOYA_URL: (
            "投票区,区域,投票所\n"
            "大和,○○一丁目,○○小学校 体育館(千種区○○一丁目1番1号)\n"
            "江西,○○二丁目,○○学園（旧○○小学校）プレイルーム(西区○○二丁目2番2号)\n"
            "榎,○○一丁目,○○小学校 プレイルーム(仮設校舎)(西区○○一丁目3番3号)\n"
        ),
        NAKA_URL: (
            "区域,区域(番・号),投票所,投票所所在地,投票区名\n"
            "○○一丁目,全域,○○小学校\u3000視聴覚室,○○三丁目４番５号,新栄東\n"
            "○○二丁目,１番１号～１番９号,○○小学校\u3000視聴覚室,○○三丁目４番５号,新栄東\n"
            "○○二丁目,２番～１７番,○○小学校\u3000視聴覚室,○○三丁目４番５号,新栄東\n"
            "○○三丁目,全域,中区役所\u3000会議室,○○四丁目１番８号,栄東\n"
        ),
    }
    source, result = build_city.judge_item({"lg_code": "231002"}, _polling_item(monkeypatch, files), TODAY)
    assert source.url == NAGOYA_URL
    assert [(r["投票区名"], r["名称"], r["連結表記"], r["説明"], r["_source_url"]) for r in result.rows] == [
        ("大和", "○○小学校 体育館", "千種区○○一丁目1番1号", "○○一丁目", NAGOYA_URL),
        ("江西", "○○学園（旧○○小学校）プレイルーム", "西区○○二丁目2番2号", "○○二丁目", NAGOYA_URL),
        ("榎", "○○小学校 プレイルーム(仮設校舎)", "西区○○一丁目3番3号", "○○一丁目", NAGOYA_URL),
        (
            "新栄東",
            "○○小学校\u3000視聴覚室",
            "中区○○三丁目４番５号",
            "○○一丁目,○○二丁目(１番１号～１番９号,２番～１７番)",
            NAKA_URL,
        ),
        ("栄東", "中区役所\u3000会議室", "中区○○四丁目１番８号", "○○三丁目", NAKA_URL),
    ]
    assert len({r["national_key"] for r in result.rows}) == 5


def test_nagoya_polling_fails_when_any_ward_breaks_format(monkeypatch):
    files = {
        NAGOYA_URL: "投票区,区域,投票所\n大和,○○一丁目,○○小学校(千種区○○一丁目1番1号)\n",
        NAKA_URL: "投票区,区域,投票所\n新栄東,○○一丁目,○○小学校\n",
    }
    with pytest.raises(ValueError, match="parenthesized address"):
        build_city.judge_item({"lg_code": "231002"}, _polling_item(monkeypatch, files), TODAY)


def test_nagoya_naka_fails_on_partial_columns_or_conflicting_polling_places(monkeypatch):
    files = {
        NAGOYA_URL: "投票区,区域,投票所\n大和,○○一丁目,○○小学校(千種区○○一丁目1番1号)\n",
        NAKA_URL: "区域,投票所,投票所所在地,投票区名\n○○一丁目,○○小学校,○○三丁目,新栄東\n",
    }
    with pytest.raises(ValueError, match="Naka"):
        build_city.judge_item({"lg_code": "231002"}, _polling_item(monkeypatch, files), TODAY)

    conflicting = {
        NAGOYA_URL: "投票区,区域,投票所\n大和,○○一丁目,○○小学校(千種区○○一丁目1番1号)\n",
        NAKA_URL: (
            "区域,区域(番・号),投票所,投票所所在地,投票区名\n"
            "○○一丁目,全域,○○小学校,○○三丁目,新栄東\n"
            "○○二丁目,全域,別の小学校,○○四丁目,新栄東\n"
        ),
    }
    with pytest.raises(ValueError, match="Multiple polling places"):
        build_city.judge_item({"lg_code": "231002"}, _polling_item(monkeypatch, conflicting), TODAY)
