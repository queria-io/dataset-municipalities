"""久留米市「町別人口及び世帯数」の取得処理のテスト。"""

import json
from datetime import date

import pytest

from pipelines import town_population as tp
from pipelines.town_population import _select_points, listing, parse_file

HEAD = "時点,町番号,町名,世帯数（世帯）,男（人）,女（人）"


def _csv(*lines: str) -> bytes:
    return "\r\n".join(lines).encode("utf-8-sig")


def _package(*names: str, license_id: str = "cc-by") -> dict:
    return {
        "license_id": license_id,
        "resources": [
            {"id": f"r{i}", "name": name, "format": "CSV", "url": f"https://example.test/{i}.csv"}
            for i, name in enumerate(names)
        ],
    }


def test_listing():
    files = listing(_package("令和2年\u3000町別人口及び世帯数", " 令和元年\u3000町別人口及び世帯数", "平成30年\u3000町別人口及び世帯数"))
    assert sorted(files) == [2018, 2019, 2020]


@pytest.mark.parametrize(
    "package, message",
    [
        (_package("令和2年　町別人口及び世帯数", license_id="notspecified"), "ライセンス"),
        (_package("令和2年　校区別人口及び世帯数"), "想定にない"),
        (_package("令和2年　町別人口及び世帯数", "令和2年町別人口及び世帯数"), "複数"),
        (_package("令和2年　町別人口及び世帯数", "平成30年　町別人口及び世帯数"), "そろって"),
    ],
)
def test_listing_rejects(package, message):
    with pytest.raises((ValueError, RuntimeError), match=message):
        listing(package)


@pytest.mark.parametrize("head", [HEAD, "時点,町番号,町名,世帯数(世帯),男(人),女(人)"])
def test_parse_file(head):
    data = _csv(head, "2021/1/1,100,東合川１丁目,3,2,4", "2021/2/1,100,東合川1丁目,3,2,5")
    assert parse_file(data, 2021) == {
        date(2021, 1, 1): [("東合川1丁目", [3, 2, 4])],
        date(2021, 2, 1): [("東合川1丁目", [3, 2, 5])],
    }


@pytest.mark.parametrize(
    "lines, message",
    [
        (["2020/1/1,100,旭町,1,2,3"], "時点"),
        (["2021/1/2,100,旭町,1,2,3"], "時点"),
        (["2021/1/1,100,旭町,x,2,3"], "数値"),
        (["2021/1/1,100,旭町,,2,3"], "数値"),
        (["2021/1/1,100,旭町,1,2"], "列の数"),
        (["2021/1/1,100,旭\ue92e町,1,2,3"], "町名"),
        (["2021/1/1,100,旭町,1,2,3", "2021/1/1,200,旭町,1,2,3"], "町名の行が複数"),
        (["2021/1/1,100,旭町,1,2,3", "2021/1/1,100,洗町,1,2,3"], "町番号の行が複数"),
        (["2021/2/1,100,旭町,1,2,3"], "続く月"),
    ],
)
def test_parse_file_rejects(lines, message):
    with pytest.raises(ValueError, match=message):
        parse_file(_csv(HEAD, *lines), 2021)


def test_select_points():
    points = [date(2024, 1, 1), date(2024, 2, 1), date(2025, 1, 1), date(2025, 10, 1)]
    assert _select_points(points) == [date(2024, 1, 1), date(2025, 1, 1), date(2025, 10, 1)]


def test_download(tmp_path, monkeypatch):
    package = _package("令和6年　町別人口及び世帯数", "令和7年　町別人口及び世帯数")
    bodies = {
        tp.PACKAGE_API: json.dumps({"success": True, "result": package}).encode(),
        "https://example.test/0.csv": _csv(HEAD, "2024/1/1,100,旭町,1,2,3", "2024/2/1,100,旭町,1,2,4"),
        "https://example.test/1.csv": _csv(HEAD, "2025/1/1,100,旭町,2,3,4", "2025/2/1,100,旭町,2,3,5"),
    }
    monkeypatch.setattr(tp, "_get", bodies.__getitem__)
    tp.download_town_population(str(tmp_path))
    rows = [json.loads(line) for line in (tmp_path / "town_population.ndjson").read_text().splitlines()]
    assert [(r["as_of_date"], r["population_total"], r["source_url"][-5:]) for r in rows] == [
        ("2024-01-01", "5", "0.csv"),
        ("2025-01-01", "7", "1.csv"),
        ("2025-02-01", "8", "1.csv"),
    ]
