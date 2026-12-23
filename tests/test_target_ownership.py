from scripts.targets import matcher
from municipalities import registry


def test_catalog_numbers_are_not_national_codes():
    match = matcher("岐阜県")
    assert match("40100", "恵那市") == "212105"
    assert match("40230", "羽島郡笠松町") == "213039"
    assert match("40230", "") is None
    assert match("402303", "") is None
    assert matcher(None)("402303", "糸島市") == "402303"
    assert matcher(None)("40230", "") is None
    assert matcher("熊本県")("takamori_town", "高森町") == "434281"
    assert matcher(None)("takamori_town", "高森町") is None
    assert matcher(None)("383864", "愛媛県久万高原町") == "383864"
    assert matcher("長野県")("x", "熊本県/高森町") == "434281"


def test_regional_and_shared_organizations():
    targets = {m["lg_code"]: m for m in registry.targets()}
    assert len([r for r in registry.names() if not registry.is_prefecture(r["lg_code"])]) == 1741
    for c, row in targets.items():
        if row["portal"] == "https://gifu-opendata.pref.gifu.lg.jp":
            assert row["prefecture"] == "岐阜県"
    for c in ("401005", "402109", "402206", "402303"):
        assert targets[c]["portal_organization"] == c
    assert targets["204030"]["portal"] != targets["434281"]["portal"]
    assert targets["213039"]["portal_organization"] == "40230"


def test_legacy_city_results_are_not_carried_forward(tmp_path):
    import duckdb
    from municipalities.rejected_sources import exclude_legacy, exclude_checks, rejected

    con = duckdb.connect()
    rules = rejected()
    for (code, item), urls in rules.items():
        for url, mixed in urls.items():
            con.execute("CREATE OR REPLACE TABLE raw AS SELECT ? AS source_url FROM range(?)",
                        [url, mixed or 1])
            query = exclude_legacy("SELECT * FROM raw", code, item)
            assert not con.execute(query).fetchall()
            if mixed:
                con.execute("CREATE OR REPLACE TABLE raw AS SELECT ? AS source_url", [url])
                assert con.execute(query).fetchall() == [(url,)]
    url = next(iter(rules["402303", "aed"]))
    con.execute("CREATE TABLE checks AS SELECT '402303' AS local_government_code, 'aed' AS item,"
                " ? AS url, 27 AS rows UNION ALL SELECT '213039', 'aed', ?, 27", [url, url])
    for table in ("checks_coverage", "checks_source", "checks_issue", "checks_original_rows"):
        con.execute("COPY checks TO ? (FORMAT parquet)", [str(tmp_path / f"{table}.parquet")])
    exclude_checks(con, tmp_path, ["original_rows"])
    for file in tmp_path.glob("*.parquet"):
        assert con.read_parquet(str(file)).project("local_government_code").fetchall() == [("213039",)]


def test_registry_does_not_assign_catalog_numbers_across_prefectures():
    import csv

    by_portal = {p["portal"]: p for p in csv.DictReader(open("portals.csv"))}
    for row in registry.targets():
        portal = by_portal.get(row["portal"])
        if not portal:
            continue
        if portal["lg_code"]:
            assert portal["lg_code"] == row["lg_code"]
        # Hiroshima's shared portal also hosts the surrounding municipalities.
        if portal["prefecture"] and portal["portal"] != "https://hiroshima-opendata.dataeye.jp":
            assert row["prefecture"] == portal["prefecture"]
