import io
import zipfile

import pytest

from municipalities import read


@pytest.mark.parametrize("fmt", ["CSV", "XLSX"])
def test_single_zipped_table(monkeypatch, fmt):
    data = io.BytesIO()
    with zipfile.ZipFile(data, "w") as archive:
        archive.writestr("table." + fmt.lower(), b"contents")
    monkeypatch.setattr(read, "_fetch", lambda url: data.getvalue())
    url = "https://example.org/table.zip?download=1"
    assert read.download(url, fmt) == b"contents"
    assert read.download(url, "ZIP") == data.getvalue()
    with zipfile.ZipFile(data, "a") as archive:
        archive.writestr("other.csv", b"contents")
    with pytest.raises(ValueError, match="Expected one"):
        read.download(url, fmt)
