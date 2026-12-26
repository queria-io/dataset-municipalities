from scripts import check_published as check

ITEMS = [{"id": "aed", "sources": [
    {"lg_code": "082201", "url": "https://a.example/old.csv"},
    {"lg_code": "082201", "url": "https://a.example/new.csv"},
    {"lg_code": "012025", "url": "https://b.example/aed.csv"},
    {"lg_code": "013030", "page_url": "https://c.example/"},
]}]


def test_the_last_registered_file_is_expected_of_the_municipalities_with_a_dataset():
    assert check.registered(ITEMS, {"082201", "013030"}) == {("082201", "aed"): "https://a.example/new.csv"}


def test_a_municipality_built_before_the_registration_is_listed():
    expected = check.registered(ITEMS, {"082201", "012025"})
    used = {("082201", "aed"): "https://a.example/old.csv", ("012025", "aed"): "https://b.example/aed.csv"}
    assert check.not_built(expected, used) == [("082201", "aed")]


def test_a_municipality_missing_from_the_national_table_is_listed():
    tables = {("082201", "aed"): "https://a.example/new.csv", ("012025", "aed"): "https://b.example/aed.csv",
              ("012025", "park"): "https://b.example/park.csv"}
    assert check.not_collected(tables, "aed", {"https://b.example/aed.csv"}) == ["082201"]
