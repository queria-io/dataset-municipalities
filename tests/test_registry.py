from municipalities import registry


def test_a_municipality_named_by_an_items_source_is_built_without_a_catalog():
    adachi = next(t for t in registry.targets() if t["lg_code"] == "131211")
    assert (adachi["dataset"], adachi["portal"]) == ("adachi", "")


def test_one_another_repository_builds_is_left_out():
    assert "082201" not in {t["lg_code"] for t in registry.targets()}
