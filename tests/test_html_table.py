from datetime import date

import pytest

from municipalities import read
from scripts import build_city


HEADER = ["品目", "区分"]
TABLE = """<table><tr><th>品目</th><th>区分</th></tr>
<tr><td><b>紙</b>&amp;布</td><td>資源<br>回収</td></tr></table>"""


def test_exact_header_selects_repeated_tables_in_document_order():
    page = TABLE.replace("区分", "別の表") + TABLE + TABLE.replace("紙", "古紙")
    result = read.read(page.encode(), "HTML", html_header=HEADER)
    assert result.rows == [HEADER, ["紙&布", "資源 回収"], ["古紙&布", "資源 回収"]]


@pytest.mark.parametrize("page", [
    TABLE.replace("区分", "変更"),
    TABLE.replace("<td>", '<td colspan="2">'),
    TABLE.replace("<td>資源<br>回収</td>", ""),
    TABLE.replace("紙", TABLE),
    TABLE.removesuffix("</table>"),
    TABLE.split("<tr><td>")[0] + "</table>",
])
def test_ambiguous_or_empty_table_fails(page):
    with pytest.raises(ValueError):
        read.read(page.encode(), "HTML", html_header=HEADER)


def test_header_is_required():
    with pytest.raises(ValueError, match="header"):
        read.read(TABLE.encode(), "HTML")


def test_taketoyo_reads_only_configured_table_and_stops_on_change(monkeypatch):
    item = next(i for i in build_city.load_items() if i["id"] == "garbage_separation")
    page = """<table><tr><th>ごみの名称</th><th>分別区分</th><th>収集に出す際の注意</th></tr>
    <tr><td>紙</td><td>古紙</td><td>束ねる</td></tr></table>"""

    def fetch(url, *, same_origin):
        assert url.startswith("https://www.town.taketoyo.lg.jp/") and same_origin
        return page.encode()

    monkeypatch.setattr(read.site, "get_bytes", fetch)
    source, result = build_city.judge_item({"lg_code": "234478"}, item, date.today())
    assert source.license == "JP-PDL-1.0"
    row, = result.rows
    assert (row["品目"], row["分別区分"], row["注意点"]) == ("紙", "古紙", "束ねる")
    assert row["national_key"].startswith("234478:garbage_separation:")
    page += page.replace("ごみの名称", "名称")
    with pytest.raises(ValueError, match="Partial HTML header"):
        build_city.judge_item({"lg_code": "234478"}, item, date.today())
    page = TABLE
    with pytest.raises(ValueError, match="header"):
        build_city.judge_item({"lg_code": "234478"}, item, date.today())
    page = ""
    with pytest.raises(OSError):
        build_city.judge_item({"lg_code": "234478"}, item, date.today())
