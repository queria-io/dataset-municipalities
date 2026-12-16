from municipalities import registry


def test_a_municipality_named_by_an_items_source_is_built_without_a_catalog():
    adachi = next(t for t in registry.targets() if t["lg_code"] == "131211")
    assert (adachi["dataset"], adachi["portal"]) == ("adachi", "")


def test_tsukuba_is_built_here_from_the_city_website():
    tsukuba = next(t for t in registry.targets() if t["lg_code"] == "082201")
    assert tsukuba["dataset"] == "tsukuba"
    assert tsukuba["portal"].startswith("site+https://www.city.tsukuba.lg.jp/")
