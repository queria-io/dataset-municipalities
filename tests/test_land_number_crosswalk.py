import hashlib

import pytest

from municipalities.land_number_crosswalk import records


def test_preserves_notation_missing_lots_and_maps_only_selected_rows():
    data = (
        "区分,町名,番,住居番号,旧地番,摘要\n"
        "住,旭一丁目,1,2の1,009-A,不要な注記\n"
        "住,旭一丁目,1,2の1,009-B,\n"
        "住,旭一丁目,1,3,,\n"
        "区,旭一丁目,1,4,011,\n"
    ).encode("cp932")
    entry = {
        "url": "https://example.invalid/source.csv",
        "sha256": hashlib.sha256(data).hexdigest(),
        "format": "CSV",
        "header": ["区分", "町名", "番", "住居番号", "旧地番", "摘要"],
        "fields": {"residential_town": 1, "block_number": 2, "residence_number": 3, "land_number": 4},
        "filter": {0: "住"},
        "expected_rows": 3,
        "lg_code": "222127",
        "reference_date": "2026-04-14",
        "land_number_basis": "before_implementation",
        "license": "CC-BY-4.0",
    }
    names = [*entry["fields"], "local_government_code", "reference_date", "reference_month", "land_number_basis", "source_license"]
    rows = records(entry, data, names).rows
    assert [(r["residence_number"], r["land_number"]) for r in rows] == [
        ("2の1", "009-A"), ("2の1", "009-B"), ("3", None),
    ]
    assert rows[0]["land_number_basis"] == "before_implementation"
    assert rows[0]["reference_date"] == "2026-04-14"
    assert set(rows[0]) == {*names, "_fixes"}
    with pytest.raises(ValueError, match="checksum changed"):
        records(entry, data + b"unexpected", names)
    with pytest.raises(ValueError, match="row count"):
        records(entry | {"expected_rows": 4}, data, names)
