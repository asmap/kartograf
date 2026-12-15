import gzip
from io import BytesIO
from pathlib import Path

import pytest
import requests

from kartograf.collectors.routeviews import download, find_latest_pfx2as

# A verbatim copy of a CAIDA monthly directory listing
# (https://publicdata.caida.org/datasets/routing/routeviews-prefix2as/2026/08/)
LISTING_FIXTURE = Path(__file__).parent / "data" / "routeviews_listing.html"


def test_find_latest_pfx2as_real_listing():
    html = LISTING_FIXTURE.read_text()
    assert find_latest_pfx2as(html) == "routeviews-rv2-20260827-1200.pfx2as.gz"


def test_find_latest_pfx2as_ignores_other_links():
    html = (
        '<a href="../">Parent Directory</a>'
        '<a href="README.txt">README.txt</a>'
        '<a href="routeviews-rv2-20260101-1200.pfx2as.gz">first</a>'
        '<a href="routeviews-rv2-20260102-1200.pfx2as.gz">second</a>'
        '<a href="notes.md">notes</a>'
        '<a name="anchor-without-href">x</a>'
    )
    assert find_latest_pfx2as(html) == "routeviews-rv2-20260102-1200.pfx2as.gz"


def test_find_latest_pfx2as_no_match():
    assert find_latest_pfx2as('<html><body><a href="../">up</a></body></html>') == ""


@pytest.mark.parametrize("existing_archive", [False, True])
def test_download_rejects_http_errors_without_writing(monkeypatch, tmp_path, existing_archive):
    url = "https://example.com/routeviews.pfx2as.gz"
    archive = tmp_path / "routeviews.pfx2as.gz"
    if existing_archive:
        archive.write_bytes(b"previous download")

    response = requests.Response()
    response.status_code = 503
    response.url = url
    response.raw = BytesIO(b"Service Unavailable")
    monkeypatch.setattr(requests, "get", lambda *args, **kwargs: response)

    with pytest.raises(requests.HTTPError, match="503"):
        download(url, archive)

    assert response.raw.closed
    if existing_archive:
        assert archive.read_bytes() == b"previous download"
    else:
        assert not archive.exists()


def test_download_writes_successful_response(monkeypatch, tmp_path):
    archive = tmp_path / "routeviews.pfx2as.gz"
    payload = gzip.compress(b"192.0.2.0\t24\t64496\n")
    response = requests.Response()
    response.status_code = 200
    response.raw = BytesIO(payload)
    monkeypatch.setattr(requests, "get", lambda *args, **kwargs: response)

    download("https://example.com/routeviews.pfx2as.gz", archive)

    assert archive.read_bytes() == payload
