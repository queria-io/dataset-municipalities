from pathlib import Path

from scripts import targets

ROOT = Path(__file__).resolve().parent.parent


def test_an_id_that_looks_like_another_prefectures_code_is_matched_by_name():
    match = targets.matcher("岐阜県")
    assert match("40210", "海津市") == "212211"
    assert match("40230", "羽島郡笠松町") == "213039"
    assert targets.matcher(None)("40210", "八女市") == "402109"


def test_a_name_two_prefectures_share_is_the_one_of_the_catalogs_prefecture():
    assert targets.matcher("熊本県")("takamori_town", "高森町") == "434281"


def test_no_two_municipalities_are_registered_with_the_same_page_or_organization():
    from municipalities.registrations import read_registrations

    codes = [row["lg_code"] for row in read_registrations(ROOT)]
    assert codes == sorted(set(codes))
    seen: dict[tuple[str, str], str] = {}
    for row in read_registrations(ROOT):
        if not row["portal"]:
            continue
        for organization in row["portal_organization"].split("|"):
            key = (row["portal"], organization)
            assert seen.setdefault(key, row["lg_code"]) == row["lg_code"], key

