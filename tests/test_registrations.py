from municipalities.registrations import read_registrations


def test_prefecture_registrations_keep_existing_catalog_and_fill_missing_catalog(tmp_path):
    header = "lg_code,portal,portal_organization\n"
    (tmp_path / "names_manual.csv").write_text("lg_code,dataset,elsewhere\n")
    (tmp_path / "municipalities.csv").write_text(header + "173614,old.example,town\n173657,,\n")
    directory = tmp_path / "registrations"
    directory.mkdir()
    (directory / "17.csv").write_text(
        header + "173614,new.example,town\n173657,new.example,other\n173860,site+https://town.example/,\n"
    )

    assert {row["lg_code"]: row["portal"] for row in read_registrations(tmp_path)} == {
        "173614": "old.example",
        "173657": "new.example",
        "173860": "site+https://town.example/",
    }


def test_registrations_exclude_municipalities_published_elsewhere(tmp_path):
    header = "lg_code,portal,portal_organization\n"
    (tmp_path / "names_manual.csv").write_text("lg_code,dataset,elsewhere\n082201,tsukuba,1\n")
    directory = tmp_path / "registrations"
    directory.mkdir()
    (directory / "08.csv").write_text(header + "082201,prefecture.example,tsukuba\n")
    (tmp_path / "municipalities.csv").write_text(header)

    assert read_registrations(tmp_path) == []

    (tmp_path / "municipalities.csv").write_text(header + "082201,existing.example,tsukuba\n")

    assert read_registrations(tmp_path) == []
