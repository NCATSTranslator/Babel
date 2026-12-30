"""Tests for src/utils/directory_listing.py: crawling an Apache or nginx autoindex listing over HTTP.

parse_directory_listing() itself is tested against a real EBI listing in tests/utils/test_http_download.py.
"""

import urllib.request

import pytest

from src.utils import directory_listing


class _Response:
    def __init__(self, body):
        self.body = body

    def read(self):
        return self.body.encode("utf-8")

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


@pytest.fixture
def serve(monkeypatch):
    """Serve {url -> listing HTML} to urlopen, failing on any URL not in it."""

    def install(listings):
        monkeypatch.setattr(urllib.request, "urlopen", lambda url, timeout: _Response(listings[url]))

    return install


@pytest.mark.unit
def test_crawl_returns_every_file_below_the_listing(serve):
    base = "https://example.org/build/duckdb/parquet/"
    serve(
        {
            base: '<a href="../">../</a><a href="?C=M">sort</a><a href="filename%3DCell/">x</a><a href="done">d</a>',
            base + "filename%3DCell/": '<a href="Node.parquet">n</a><a href="Edge.parquet">e</a>',
        }
    )
    assert directory_listing.crawl_directory_listing(base) == [
        base + "done",
        base + "filename%3DCell/Edge.parquet",
        base + "filename%3DCell/Node.parquet",
    ]


@pytest.mark.unit
def test_crawl_does_not_loop_or_leave_the_listing(serve):
    """A self link, a link that resolves back to a listing, or one back up the tree must not be followed."""
    base = "https://example.org/build/"
    serve(
        {
            base: '<a href="./">.</a><a href="sub/">sub/</a>',
            base + "sub/": '<a href="x/../">self</a><a href="x/../../">up</a><a href="x/../../other">o</a>'
            '<a href="file">f</a>',
        }
    )
    assert directory_listing.crawl_directory_listing(base) == [base + "sub/file"]


@pytest.mark.unit
def test_crawl_requires_a_directory_url():
    with pytest.raises(ValueError, match="must end in '/'"):
        directory_listing.crawl_directory_listing("https://example.org/build")


@pytest.mark.unit
def test_fetch_reads_one_page_only(serve):
    """Subdirectories are named but not read: `serve` has no page for them, so reading one would fail."""
    base = "https://example.org/build/duckdb/"
    serve({base: '<a href="../">../</a><a href="parquet/">p</a><a href="Concord.parquet">c</a>'})
    assert directory_listing.fetch_directory_listing(base) == ["Concord.parquet", "parquet/"]
