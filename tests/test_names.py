import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import names  # noqa: E402


def site(code, name, pref, url):
    return {"lg_code": code, "name": name, "prefecture_name": pref, "organization_type": "municipality", "url": url}


def test_shared_names_get_the_prefecture_then_the_kind():
    sites = [
        site("132063", "府中市", "東京都", "https://www.city.fuchu.tokyo.jp/"),
        site("342084", "府中市", "広島県", "https://www.city.fuchu.hiroshima.jp/"),
        site("343021", "府中町", "広島県", "https://www.town.fuchu.hiroshima.jp/"),
        site("402036", "久留米市", "福岡県", "https://www.city.kurume.fukuoka.jp/"),
        site("012122", "留萌市", "北海道", "https://www.e-rumoi.jp/"),
    ]
    got = {r["lg_code"]: r["dataset"] for r in names.names(sites, {}, {}) if r["lg_code"][2:5] != "000"}
    assert got == {
        "132063": "tokyo_fuchu",
        "342084": "hiroshima_fuchu_city",
        "343021": "hiroshima_fuchu_town",
        "402036": "kurume",
        "012122": "",
    }


def test_fixed_names_stay_and_others_move_aside():
    sites = [
        site("132128", "日野市", "東京都", "https://www.city.hino.lg.jp/"),
        site("314021", "日野町", "鳥取県", "https://www.town.hino.tottori.jp/"),
        site("253839", "日野町", "滋賀県", "https://www.town.shiga-hino.lg.jp/"),
    ]
    got = {r["lg_code"]: r["dataset"] for r in names.names(sites, {"314021": "tottori_hino"}, {"132128": "hino"})
           if r["lg_code"][2:5] != "000"}
    assert got == {"132128": "hino", "314021": "tottori_hino", "253839": "shiga_hino"}


def test_every_prefecture_is_named_pref_and_its_romaji():
    rows = [r for r in names.names([site("121002", "千葉市", "千葉県", "https://www.city.chiba.jp/")], {}, {})]
    got = {r["lg_code"]: r["dataset"] for r in rows}
    assert len(rows) == 48
    assert (got["130001"], got["010006"], got["120006"], got["121002"]) == ("pref_tokyo", "pref_hokkaido", "pref_chiba", "chiba")
