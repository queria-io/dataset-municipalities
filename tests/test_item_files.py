from municipalities import item_files

ITEMS = [
    {"id": "aed", "ods_no": 1, "keywords": ["AED"], "excludes": ["講習"]},
    {"id": "tourism", "ods_no": 2, "keywords": ["観光施設"], "excludes": [],
     "sources": [{"lg_code": "012025", "title": "登録した一覧", "page_url": "https://a.example/p",
                  "url": "https://a.example/t.csv", "format": "CSV"}]},
]
CODE = "082201"


def dataset(title, *files, host="catalog.example", code=CODE, modified="", formats=()):
    page = f"https://{host}/{title}"
    return (
        (code, title, page, list(formats) or ["CSV"], modified, host),
        [(code, title, page, name, url, url.rsplit(".", 1)[-1].upper(), day, None, None, host) for name, url, day in files],
    )


def chosen(*datasets, catalogs=("catalog.example",)):
    rows = item_files.rows([d for d, _ in datasets], [f for _, files in datasets for f in files], ITEMS, set(catalogs))
    assert len({row[:2] for row in rows if row[-1]}) == sum(row[-1] for row in rows)
    return [row for row in rows if row[0] == CODE], {row[:2]: row for row in rows if row[-1]}


def test_the_newest_file_of_a_matching_title_is_selected():
    rows, selected = chosen(
        dataset("AED設置箇所一覧", ("旧", "https://catalog.example/old.csv", "2024-01-01"),
                ("新", "https://catalog.example/new.csv", "2026-01-01"), modified="2026-01-01"),
        dataset("AED講習の日程", ("日程", "https://catalog.example/class.csv", "2026-12-01"), modified="2026-12-01"),
    )
    assert {row[5] for row in rows} == {"https://catalog.example/old.csv", "https://catalog.example/new.csv"}
    assert selected[CODE, "aed"][5] == "https://catalog.example/new.csv"


def test_a_standard_file_name_matches_under_any_title():
    rows, _ = chosen(dataset("標準オープンデータ", ("一覧", f"https://catalog.example/{CODE}_aed.csv", ""),
                             ("一覧", f"https://catalog.example/{CODE}_other.csv", "")))
    assert [(row[1], row[5], row[9]) for row in rows] == [("aed", f"https://catalog.example/{CODE}_aed.csv", "file_name")]


def test_a_file_named_for_another_item_is_left_out():
    rows, _ = chosen(dataset("観光施設とAED", ("一覧", f"https://town.example/{CODE}_tourism.csv", ""), host="town.example"))
    assert [row[1] for row in rows] == ["tourism"]


def test_each_file_of_a_website_page_is_matched_by_its_own_name():
    rows, _ = chosen(dataset("オープンデータ", ("AED一覧", "https://town.example/1.csv", ""),
                             ("公園一覧", "https://town.example/2.csv", ""), host="town.example"))
    assert [row[5] for row in rows] == ["https://town.example/1.csv"]


def test_the_date_beside_a_link_tells_the_newest_file_of_a_website_page():
    _, selected = chosen(dataset("オープンデータ", ("AED一覧（2026年4月1日現在）", "https://town.example/new.csv", ""),
                                 ("AED一覧（2025年4月1日現在）", "https://town.example/old.csv", ""), host="town.example"))
    assert selected[CODE, "aed"][5] == "https://town.example/new.csv"
    _, selected = chosen(dataset("オープンデータ", ("AED一覧（2025年4月1日現在）", "https://town.example/old.csv", ""),
                                 ("AED一覧（2026年4月1日現在）", "https://town.example/new.csv", ""), host="town.example"))
    assert selected[CODE, "aed"][5] == "https://town.example/new.csv"


def test_a_dataset_without_file_addresses_keeps_its_formats():
    _, selected = chosen(dataset("AED一覧", formats=("PDF", "CSV")))
    assert selected[CODE, "aed"][5:7] == (None, "CSV")


def test_a_registered_file_replaces_the_ones_found():
    rows, selected = chosen(dataset("観光施設", ("一覧", "https://catalog.example/t.csv", ""), code="012025"))
    assert rows == []
    assert [key for key in selected if key[0] == "012025"] == [("012025", "tourism")]
    assert selected["012025", "tourism"][5] == "https://a.example/t.csv"


def test_another_municipalitys_file_is_left_out():
    rows, _ = chosen(dataset("AED一覧", ("一覧", "https://catalog.example/012025_aed.csv", "")))
    assert rows == []
