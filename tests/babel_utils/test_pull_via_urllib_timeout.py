"""Tests for the timeout on pull_via_urllib(): a server that stops responding fails the download instead of hanging it.

The server is a stub on this machine, because the point is what a real socket does when nothing arrives (#1478). The
FTP equivalents are in tests/test_ftp.py.
"""

import http.server
import threading

import pytest

import src.babel_utils as babel_utils
from src.babel_utils import pull_via_urllib
from src.util import get_config

# Short, so that the tests are quick; the real one is src.utils.download.HTTP_TIMEOUT_SECS.
TEST_TIMEOUT_SECS = 1


class _StubHTTPServer:
    """An HTTP server whose response body is written by the send_body function it is given.

    ``send_body`` is called with the response's file and the event that is set when the test ends. A send_body that
    waits for the event is a server that has gone quiet.
    """

    def __init__(self, content_length, send_body):
        stopped = self.stopped = threading.Event()

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                self.send_response(200)
                self.send_header("Content-Length", str(content_length))
                self.end_headers()
                send_body(self.wfile, stopped)

            def log_message(self, format, *args):
                pass

        self.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.server.daemon_threads = True
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}/"
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    def stop(self):
        self.stopped.set()
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=5)


@pytest.fixture
def stub_http(monkeypatch, tmp_path):
    """Return a function that starts a _StubHTTPServer and returns its base URL.

    Downloads go to tmp_path and pull_via_urllib()'s wait between attempts is skipped. Each test passes
    TEST_TIMEOUT_SECS as pull_via_urllib()'s timeout.
    """
    servers = []

    def start(content_length, send_body):
        server = _StubHTTPServer(content_length, send_body)
        servers.append(server)
        return server.url

    # Overlay the real config rather than stubbing one: get_user_agent() reads build.branch and babel.github_url.
    config = {**get_config(), "download_directory": str(tmp_path)}
    monkeypatch.setattr(babel_utils, "get_config", lambda: config)
    monkeypatch.setattr(babel_utils.time, "sleep", lambda seconds: None)
    yield start
    for server in servers:
        server.stop()


@pytest.mark.unit
@pytest.mark.timeout(10)
def test_pull_via_urllib_fails_when_the_server_goes_quiet(stub_http, tmp_path):
    """A server that stops partway through a file should fail the download, and leave no partial file behind."""

    def go_quiet(wfile, stopped):
        wfile.write(b"x" * 1000)
        wfile.flush()
        stopped.wait()

    url = stub_http(100_000, go_quiet)

    with pytest.raises(RuntimeError, match="Could not download"):
        pull_via_urllib(url, "file.gz", decompress=False, subpath="out", timeout=TEST_TIMEOUT_SECS)

    assert list((tmp_path / "out").iterdir()) == []


@pytest.mark.unit
@pytest.mark.timeout(10)
def test_pull_via_urllib_allows_a_download_longer_than_the_timeout(stub_http, tmp_path):
    """The timeout should limit each wait for data, not the whole download: a slow server still sends its file."""

    def send_slowly(wfile, stopped):
        for _ in range(5):
            # Not time.sleep(), which the fixture replaces: babel_utils.time is the time module itself.
            stopped.wait(TEST_TIMEOUT_SECS * 0.3)
            wfile.write(b"x" * 100)
            wfile.flush()

    url = stub_http(500, send_slowly)

    out_path = pull_via_urllib(url, "file.gz", decompress=False, subpath="out", timeout=TEST_TIMEOUT_SECS)

    assert out_path == str(tmp_path / "out" / "file.gz")
    assert (tmp_path / "out" / "file.gz").read_bytes() == b"x" * 500
