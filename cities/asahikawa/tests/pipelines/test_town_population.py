"""旭川市「旭川市の世帯数及び人口」の取得処理のテスト。"""

from datetime import date

import pytest

from pipelines import town_population as tp

URL = tp.FILE_PREFIX + "a.csv"


def _metadata(*rows: tuple[str, str, str]) -> bytes:
    lines = ["タイトル,URL,ライセンス"] + [",".join(row) for row in rows]
    return "\r\n".join(lines).encode("cp932")


def test_listing_reads_the_date_from_the_title():
    data = _metadata(
        ("旭川市の世帯数及び人口（平成28年1月）", URL, tp.LICENSE),
        ("旭川市の世帯数及び人口（令和元年5月）", URL + "x.csv", tp.LICENSE),
    )
    assert tp.listing(data) == {date(2016, 1, 1): URL, date(2019, 5, 1): URL + "x.csv"}


@pytest.mark.parametrize(
    "rows,error",
    [
        ([("旭川市の世帯数及び人口（令和3年1月）", URL, "CC-BY-NC")], RuntimeError),
        ([("旭川市の世帯数及び人口", URL, tp.LICENSE)], ValueError),
        ([("旭川市（令和3年1月）", "https://example.com/a.csv", tp.LICENSE)], ValueError),
        ([("旭川市（令和3年1月）", URL, tp.LICENSE), ("旭川市（令和3年1月）", URL + "x.csv", tp.LICENSE)], ValueError),
        ([], RuntimeError),
    ],
)
def test_listing_rejects_unexpected_rows(rows, error):
    with pytest.raises(error):
        tp.listing(_metadata(*rows))


@pytest.mark.parametrize(
    "encoding,variant",
    # 異体字の指定は CP932 に無いので、UTF-8 のファイルにだけ現れる
    [("cp932", ""), ("utf-8-sig", "\U000e0105")],
)
def test_town_rows_sum_the_rows_of_an_address(encoding, variant):
    text = f"住所,地区,世帯数,人口\r\n曙１条１丁目,西,1,2\r\n宮下通３丁目,西,3,4\r\n曙{variant}１条１丁目,西区,5,6\r\n"
    rows = tp.town_rows(text.encode(encoding), date(2025, 1, 1), URL)
    assert [(r["row_order"], r["street_address"], r["household_total"], r["population_total"]) for r in rows] == [
        (1, "曙1条1丁目", "6", "8"),
        (2, "宮下通3丁目", "3", "4"),
    ]
    assert {(r["row_type"], r["population_male"], r["population_female"]) for r in rows} == {("町丁", "", "")}


@pytest.mark.parametrize(
    "text",
    [
        "住所,地区,世帯数,男,女\r\n宮下通,西,1,2,3",
        "住所,地区,世帯数,人口\r\n宮下通,西,1,x",
        "住所,地区,世帯数,人口\r\n,西,1,2",
        "住所,地区,世帯数,人口\r\n",
    ],
)
def test_town_rows_reject_unexpected_files(text):
    with pytest.raises(ValueError):
        tp.town_rows(text.encode("cp932"), date(2025, 1, 1), URL)


def test_select_points():
    points = [date(2016, 1, 1), date(2016, 7, 1), date(2017, 2, 1), date(2025, 5, 1)]
    assert tp._select_points(points) == [date(2016, 1, 1), date(2017, 2, 1), date(2025, 5, 1)]


def test_download_stops_on_a_wrong_file(tmp_path, monkeypatch):
    """読めないファイルがあれば、最新の時点でも止まり、何も出力しない。"""
    metadata = _metadata(
        ("旭川市（令和3年1月）", URL, tp.LICENSE), ("旭川市（令和3年5月）", URL + "x.csv", tp.LICENSE)
    )
    good = "住所,地区,世帯数,人口\r\n宮下通,西,1,2".encode("cp932")
    contents = {tp.METADATA_URL: metadata, URL: good, URL + "x.csv": b"<html>"}
    monkeypatch.setattr(tp, "_get", contents.__getitem__)
    with pytest.raises(ValueError, match="見出し"):
        tp.download_town_population(str(tmp_path))
    assert not list(tmp_path.glob("*.ndjson"))
