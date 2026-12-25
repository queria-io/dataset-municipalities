import pytest

from municipalities import file_dates


@pytest.fixture(autouse=True)
def no_published_dates(monkeypatch):
    """The tests do not read the published list of files."""
    monkeypatch.setattr(file_dates, "listed", lambda code: {})
