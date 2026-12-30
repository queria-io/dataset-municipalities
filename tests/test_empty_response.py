from datetime import date

import pytest

from municipalities import read
from scripts import build_city


def test_an_empty_answer_for_a_registered_file_keeps_the_published_version(monkeypatch):
    monkeypatch.setattr(read, "_fetch", lambda url: b"")
    item = next(i for i in build_city.load_items() if i["id"] == "aed")
    with pytest.raises(read.EmptyResponse):
        build_city.judge_item({"lg_code": "084433"}, item, date.today())
