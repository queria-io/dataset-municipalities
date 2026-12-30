import duckdb
import pytest

from municipalities import national_keys, private_owner as owner


@pytest.mark.parametrize("source,expected", [
    *((name, "個人") for name in ("見本太郎", "見本　太郎", "見本氏", "見本家", "見本太郎（号○○）",
                               "保持者:見本太郎", "見本太郎、○○次郎", "○村　太郎", "見本寺田太郎")),
    ("見本市・見本太郎", "見本市・個人"),
    ("見本保存会（代表　見本太郎）", "見本保存会（代表　個人）"),
    ("見本神社　宮司　見本太郎", "見本神社　宮司　個人"),
    ("見本太郎　ほか2名", "個人　ほか2名"),
    ("見本氏保存会\n見本太郎・見本家保存会", "見本氏保存会\n個人・見本家保存会"),
    ("見本寺、株式会社見本", "見本寺、株式会社見本"),
    ("見本市　見本太郎", "見本市　個人"),
    *((name, name) for name in ("小中農教倶楽部外二名", "県立博物館蔵")),
    ("見本寺住職見本太郎", "見本寺住職個人"),
    ("見本太郎（○○）", "個人"),
    ("（株）見本・見本氏", "（株）見本・個人"),
    ("見本氏保存会（会長　見本次郎）", "見本氏保存会（会長　個人）"),
    ("見本町1-2-3　宗教法人　見本寺", "見本町1-2-3　宗教法人　見本寺"),
    ("見本太郎（別名（○○））", "個人"),
    ("見本家及び見本神社", "個人及び見本神社"),
    ("見本太郎　見本次郎、○○氏", "個人"),
    ("見本太郎（芸名：○○）", "個人"),
    ("個人", "個人"), ("", ""),
])
def test_owner(source, expected):
    assert owner.mask(source) == expected
    assert owner.mask(expected) == expected


def test_city_and_older_tables():
    row = {"所有者等": "見本太郎", "備考": "見本太郎", "_fixes": ["empty_code"]}
    assert owner.hide("aed", row) is row
    masked = owner.hide(owner.ITEM, row)
    assert masked == row | {"所有者等": "個人", "_fixes": ["empty_code", "private_owner"]}
    assert owner.hide(owner.ITEM, masked) == masked
    with duckdb.connect() as con:
        sql = """SELECT '見本太郎' AS 所有者等, '見本太郎' AS 備考, ['empty_code'] AS corrections"""
        for _ in range(2):
            sql = owner.hide_sql(con, sql, ["所有者等", "備考", "corrections"])
            assert con.execute(sql).fetchall() == [("個人", "見本太郎", masked["_fixes"])]


def test_collision_does_not_depend_on_owner():
    item = {"id": "cultural_property", "ods_no": 2, "row_name": "名称",
            "columns": [{"name": "名称"}, {"name": "所有者等"}]}

    def keys(value):
        rows = [{"名称": "見本", "所有者等": value} for _ in range(2)]
        national_keys.assign(item, "000000", rows)
        return {row["national_key"] for row in rows}

    assert len(keys("個人")) == 2
    assert keys("見本太郎") == keys("個人")


@pytest.mark.parametrize("source,expected", [
    *((f"見本太郎{join}見本館", f"個人{join}見本館") for join in ("ほか", "他", "外", "・")),
    ("見本太郎会長", "個人会長"),
    ("見本保存会代表者見本太郎", "見本保存会代表者個人"),
    ("見本保存会（代表者氏名見本太郎）", "見本保存会（代表者氏名個人）"),
    ("代表者氏名見本太郎", "代表者氏名個人"),
    ("見本家16戸", "個人16戸"),
    ("見本太郎（○○（地口絵））", "個人（地口絵）"),
    ("見本神社見本太郎", "見本神社個人"),
    ("見本太郎株式会社見本", "個人株式会社見本"),
    ("見本太郎見本株式会社", "個人見本株式会社"),
    ("見本太郎見本市", "個人見本市"),
    ("見本太郎見本保存会", "個人見本保存会"),
    ("見本寺（見本太郎）", "見本寺（個人）"),
    ("見本市　見本家", "個人"),
    ("見本市・見本家", "見本市・個人"),
    ("見本氏保存会・○○家保存会", "見本氏保存会・○○家保存会"),
    ("見本寺（国から委託管理）", "見本寺（国から委託管理）"),
    ("個人（6547点）・見本区（2151点）", "個人（6547点）・見本区（2151点）"),
    ("（石室）・（※個人所有）", "（石室）・（※個人所有）"),
    ("岩脈：見本市\n設置場所の所有者名：見本太郎", "岩脈：見本市\n設置場所の所有者名：個人"),
    ("無主物、削除、関係者、未確認、調査中、該当なし", "無主物、削除、関係者、未確認、調査中、該当なし"),
    ("○○・見本地区", "個人・見本地区"),
    ("見本太郎・見本次郎ほか見本寺", "個人ほか見本寺"),
    ("個　人", "個　人"),
    ("見本保存会（代表　見本光市）", "見本保存会（代表　個人）"),
    ("保持者：見本一省", "個人"),
    ("保持者：見本保存会", "保持者：見本保存会"),
    ("保持者：見本保存会、見本太郎", "保持者：見本保存会、個人"),
    ("保持者：見本太郎／見本神社", "個人／見本神社"),
    ("見本保存会（代表　小野　太郎）", "見本保存会（代表　個人）"),
    ("中村　光市", "個人"),
    ("見本太郎（株）見本", "個人（株）見本"),
    ("見本工業（株）見本太郎", "見本工業（株）個人"),
    ("見本（株）・見本太郎", "見本（株）・個人"),
    # Surnames that are also places
    ("大山　大山寺", "大山　大山寺"),
    ("見本神社（小野）", "見本神社（小野）"),
    ("中平・見本部落", "中平・見本部落"),
    ("大山・小野", "個人"),
    ("大山　太郎", "個人"),
])
def test_mixed_owners(source, expected):
    assert owner.mask(source) == expected
    assert owner.mask(expected) == expected


def test_reviewed_terms_are_preserved():
    for term in owner._TERMS:
        assert owner.mask(term) == term
