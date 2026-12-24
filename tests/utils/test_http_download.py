"""Tests for src/utils/http_download.py: retrying transient failures (EBI's refused connections), directory listings, and atomic downloads."""

import errno
import hashlib
import http.client
import io
import ssl
import urllib.error
from pathlib import Path
from unittest.mock import patch

import pytest

from src.utils import http_download

# See tests/datahandlers/test_complexportal.py for where this listing was copied from.
COMPLEXTAB_LISTING = Path(__file__).parent.parent / "data" / "ebi_ftp" / "complextab_listing.html"

REFUSED = urllib.error.URLError(ConnectionRefusedError(111, "Connection refused"))


@pytest.fixture
def sleeps(monkeypatch):
    """Record the waits retry_transient_failures() asks for, without waiting."""
    recorded = []
    monkeypatch.setattr(http_download.time, "sleep", recorded.append)
    return recorded


def _failing_then(failures, result):
    """Return a function that raises each exception in failures in turn, then returns result."""
    remaining = list(failures)

    def func():
        if remaining:
            raise remaining.pop(0)
        return result

    return func


@pytest.mark.unit
@pytest.mark.parametrize(
    "exc, transient",
    [
        (REFUSED, True),
        (TimeoutError("read timed out"), True),
        (ConnectionResetError(104, "Connection reset by peer"), True),
        (urllib.error.HTTPError("https://ftp.ebi.ac.uk/x", 503, "Service Unavailable", {}, None), True),
        (urllib.error.HTTPError("https://ftp.ebi.ac.uk/x", 429, "Too Many Requests", {}, None), True),
        (urllib.error.HTTPError("https://ftp.ebi.ac.uk/x", 404, "Not Found", {}, None), False),
        (ssl.SSLEOFError(8, "EOF occurred in violation of protocol"), True),
        (http.client.IncompleteRead(b"", 1000), True),
        (http.client.RemoteDisconnected("Remote end closed connection without response"), True),
        (http_download.TruncatedDownloadError("received 300 of the 1000 bytes"), True),
        (ValueError("not a network error"), False),
        # Errors writing the local file: retrying would only report them minutes later.
        (FileNotFoundError(errno.ENOENT, "No such file or directory"), False),
        (PermissionError(errno.EACCES, "Permission denied"), False),
        (OSError(errno.ENOSPC, "No space left on device"), False),
    ],
)
def test_is_transient_error(exc, transient):
    assert http_download.is_transient_error(exc) is transient


@pytest.mark.unit
def test_retry_rides_out_refusals_with_doubling_waits(sleeps):
    result = http_download.retry_transient_failures("x", _failing_then([REFUSED, REFUSED, REFUSED], "body"))
    assert result == "body"
    delay = http_download.HTTP_RETRY_DELAY_SECS
    assert sleeps == [delay, 2 * delay, 4 * delay]


@pytest.mark.unit
def test_retry_gives_up_after_the_last_attempt(sleeps):
    with pytest.raises(urllib.error.URLError):
        http_download.retry_transient_failures("x", _failing_then([REFUSED] * http_download.HTTP_MAX_ATTEMPTS, "body"))
    assert len(sleeps) == http_download.HTTP_MAX_ATTEMPTS - 1


@pytest.mark.unit
def test_retry_does_not_retry_a_missing_file(sleeps):
    not_found = urllib.error.HTTPError("https://ftp.ebi.ac.uk/x", 404, "Not Found", {}, None)
    with pytest.raises(urllib.error.HTTPError):
        http_download.retry_transient_failures("x", _failing_then([not_found], "body"))
    assert sleeps == []


@pytest.mark.unit
def test_parse_directory_listing_returns_only_entries():
    """The real ComplexTAB listing yields its 30 TSVs, without the sort links or the parent directory."""
    entries = http_download.parse_directory_listing(COMPLEXTAB_LISTING.read_text())
    assert len(entries) == 30
    assert entries == sorted(entries)
    assert {"562.tsv", "9606_predicted.tsv", "2697049.tsv"} <= set(entries)
    assert not any(e.startswith(("?", "/")) for e in entries)


@pytest.mark.unit
def test_parse_directory_listing_keeps_subdirectories_and_drops_external_links():
    html = """
    <a href="?C=N;O=D">Name</a> <a href="/pub/databases/">Parent Directory</a> <a href="../">Up</a>
    <a href="current/">current/</a> <a href="species.json">species.json</a>
    <a href="https://www.ebi.ac.uk/">EBI</a> <a href="mailto:helpdesk@example.org">Help</a>
    """
    assert http_download.parse_directory_listing(html) == ["current/", "species.json"]


@pytest.mark.unit
def test_list_http_directory_requires_a_trailing_slash():
    with pytest.raises(ValueError, match="must end in '/'"):
        http_download.list_http_directory("https://ftp.ebi.ac.uk/pub/databases/intact/complex/current/complextab")


@pytest.mark.unit
def test_download_url_writes_the_file_and_returns_its_sha1(tmp_path):
    source = tmp_path / "source.tsv"
    source.write_bytes(b"#Complex ac\tRecommended name\n" * 1000)
    out_path = tmp_path / "out.tsv"

    sha1 = http_download.download_url(source.as_uri(), str(out_path))

    assert out_path.read_bytes() == source.read_bytes()
    assert sha1 == hashlib.sha1(source.read_bytes()).hexdigest()


@pytest.mark.unit
def test_download_url_hashes_with_the_algorithm_asked_for(tmp_path):
    source = tmp_path / "source.tsv"
    source.write_bytes(b"#Complex ac\tRecommended name\n")
    checked = []
    md5 = http_download.download_url(source.as_uri(), str(tmp_path / "out.tsv"), "md5", checked.append)
    assert md5 == hashlib.md5(source.read_bytes()).hexdigest()
    assert checked == [md5]


@pytest.mark.unit
def test_download_url_neither_keeps_nor_retries_a_file_its_check_rejects(tmp_path, sleeps):
    source = tmp_path / "source.tsv"
    source.write_bytes(b"#Complex ac\tRecommended name\n")
    out_path = tmp_path / "out.tsv"

    def reject(digest):
        raise RuntimeError(f"unexpected digest {digest}")

    with pytest.raises(RuntimeError, match="unexpected digest"):
        http_download.download_url(source.as_uri(), str(out_path), check_digest=reject)
    assert list(tmp_path.iterdir()) == [source]
    assert sleeps == []


@pytest.mark.unit
def test_download_url_does_not_retry_a_local_write_error(tmp_path, sleeps):
    source = tmp_path / "source.tsv"
    source.write_bytes(b"#Complex ac\tRecommended name\n")
    with pytest.raises(FileNotFoundError):
        http_download.download_url(source.as_uri(), str(tmp_path / "missing" / "out.tsv"))
    assert sleeps == []


@pytest.mark.unit
def test_download_url_retries_and_leaves_nothing_when_every_attempt_fails(tmp_path, sleeps):
    out_path = tmp_path / "out.tsv"
    with patch.object(http_download, "_open", side_effect=REFUSED) as mock_open, pytest.raises(urllib.error.URLError):
        http_download.download_url("https://ftp.ebi.ac.uk/pub/x.tsv", str(out_path))
    assert mock_open.call_count == http_download.HTTP_MAX_ATTEMPTS
    assert list(tmp_path.iterdir()) == []


def _http_response(body: bytes, content_length: int) -> http.client.HTTPResponse:
    """Return a parsed http.client.HTTPResponse whose body is body, declaring content_length bytes.

    A real HTTPResponse rather than a stub, so the tests exercise how http.client itself behaves when
    the connection closes before content_length bytes have arrived.
    """

    class _Socket:
        def makefile(self, *args, **kwargs):
            head = f"HTTP/1.1 200 OK\r\nContent-Length: {content_length}\r\n\r\n".encode()
            return io.BytesIO(head + body)

    response = http.client.HTTPResponse(_Socket())
    response.begin()
    return response


@pytest.mark.unit
def test_download_url_retries_a_body_cut_off_before_its_content_length(tmp_path, sleeps):
    """http.client's read(amt) returns b"" when the connection drops early, rather than raising."""
    body = b"#Complex ac\tRecommended name\n" * 1000
    out_path = tmp_path / "out.tsv"
    responses = [_http_response(body[:300], len(body)), _http_response(body, len(body))]

    with patch.object(http_download, "_open", side_effect=responses):
        sha1 = http_download.download_url("https://ftp.ebi.ac.uk/pub/x.tsv", str(out_path))

    assert out_path.read_bytes() == body
    assert sha1 == hashlib.sha1(body).hexdigest()
    assert sleeps == [http_download.HTTP_RETRY_DELAY_SECS]


@pytest.mark.unit
def test_download_url_leaves_nothing_when_every_body_is_cut_off(tmp_path, sleeps):
    out_path = tmp_path / "out.tsv"
    responses = [_http_response(b"x" * 300, 1000) for _ in range(http_download.HTTP_MAX_ATTEMPTS)]

    with (
        patch.object(http_download, "_open", side_effect=responses),
        pytest.raises(http_download.TruncatedDownloadError, match="received 300 of the 1000 bytes"),
    ):
        http_download.download_url("https://ftp.ebi.ac.uk/pub/x.tsv", str(out_path))

    assert list(tmp_path.iterdir()) == []


@pytest.mark.network
def test_list_http_directory_reads_a_live_listing():
    """ftp.ebi.ac.uk's listing format is still one parse_directory_listing() understands."""
    entries = http_download.list_http_directory(
        "https://ftp.ebi.ac.uk/pub/databases/intact/complex/current/complextab/"
    )
    assert "9606.tsv" in entries


@pytest.mark.unit
def test_download_pinned_url_keeps_a_file_with_the_pinned_sha256(tmp_path):
    """A file already there with the pinned SHA-256 should be kept, without asking the server."""
    out_path = tmp_path / "pinned.tsv"
    out_path.write_bytes(b"HP:0000016\tSCTID:267064002\n")
    http_download.download_pinned_url(
        (tmp_path / "gone.tsv").as_uri(), str(out_path), hashlib.sha256(out_path.read_bytes()).hexdigest()
    )
    assert out_path.read_bytes() == b"HP:0000016\tSCTID:267064002\n"


@pytest.mark.unit
def test_download_pinned_url_replaces_a_file_the_pin_has_moved_from(tmp_path):
    """A file already there with another SHA-256 was downloaded for an older pin, so it should be replaced."""
    source = tmp_path / "source.tsv"
    source.write_bytes(b"new\n")
    out_path = tmp_path / "sub" / "pinned.tsv"
    out_path.parent.mkdir()
    out_path.write_bytes(b"old\n")
    http_download.download_pinned_url(source.as_uri(), str(out_path), hashlib.sha256(b"new\n").hexdigest())
    assert out_path.read_bytes() == b"new\n"


@pytest.mark.unit
def test_download_pinned_url_rejects_a_file_with_another_sha256(tmp_path, sleeps):
    """Should raise, leave nothing behind, and not retry, if the server sends a file other than the pinned one."""
    source = tmp_path / "source.tsv"
    source.write_bytes(b"changed upstream\n")
    out_path = tmp_path / "sub" / "pinned.tsv"
    with pytest.raises(RuntimeError, match="SHA-256"):
        http_download.download_pinned_url(source.as_uri(), str(out_path), "0" * 64)
    assert not out_path.exists()
    assert sleeps == []
