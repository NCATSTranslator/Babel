"""Fetching files and Apache directory listings over HTTP(S), retrying the failures that pass on their own.

Written for EBI's FTP server, ftp.ebi.ac.uk, which several sources Babel downloads live on (ComplexPortal,
ChEMBL, ChEBI, UniChem, and the new Ensembl platform). The server is reachable over HTTPS as well as
FTP, and Babel uses both (docs/sources/DownloadPatterns.md); this module is for HTTPS. What the server does
not do reliably is accept connections: it refuses them ("Connection refused", Errno 61/111) in bursts that
can last minutes, which a single attempt, or a retry a few seconds later, does not survive. Every function
here retries such failures with doubling waits, so a caller gets either the file or an error that outlasted
every attempt.

Nothing here is specific to EBI, so other hosts use it too: PANTHER's server (pantherfamily.py) is the
second caller. The retry policy below was sized from EBI's bursts; a host that fails differently may want
its own numbers. This is its own module rather than part of src.utils.download because it needs
get_user_agent() from src.babel_utils, which itself imports src.utils.download.
"""

import hashlib
import http.client
import os
import ssl
import time
import urllib.error
import urllib.request
from collections.abc import Callable

from src.babel_utils import get_user_agent
from src.util import ensure_parent_dir, get_logger
from src.utils.directory_listing import parse_directory_listing
from src.utils.download import HTTP_TIMEOUT_SECS, atomic_hashed_write

logger = get_logger(__name__)

# Every request is tried this many times, waiting HTTP_RETRY_DELAY_SECS and then twice as long before
# each further attempt (30 s, 60 s, 120 s, 240 s), so it rides out a burst of refusals lasting up to
# about seven and a half minutes. In December 2026 an Ensembl download that retried every 30 seconds
# lost 7 of 342 files to bursts that outlasted two minutes (#1382), and the weekly network tests
# failed on ComplexPortal's listing when the server refused GitHub's runners. A Snakemake rule's
# `retries:` reruns the whole download after that.
HTTP_MAX_ATTEMPTS = 5
HTTP_RETRY_DELAY_SECS = 30


def is_transient_error(exc: BaseException) -> bool:
    """Return whether exc is worth retrying: a network failure or a server-side HTTP error.

    A 4xx response other than 429 (Too Many Requests) is not: a missing file stays missing, and
    retrying it would only delay the error by several minutes. Nor is an error writing the local
    file (a missing directory, a full disk): those are OSErrors too, so this names the network's
    subclasses rather than accepting every OSError. The cost is that a socket error outside them
    (EHOSTUNREACH partway through a body, say) fails at once, and is left to the rule's `retries:`.
    """
    if isinstance(exc, urllib.error.HTTPError):
        return exc.code >= 500 or exc.code == 429
    # URLError wraps every failure to connect ("Connection refused", DNS errors). While a body is
    # read, a dropped connection raises ConnectionError, TimeoutError (socket.timeout's name since
    # Python 3.10) or, over HTTPS, ssl.SSLError; HTTPException covers a cut-off response.
    return isinstance(
        exc, (urllib.error.URLError, ConnectionError, TimeoutError, ssl.SSLError, http.client.HTTPException)
    )


def retry_transient_failures[T](description: str, func: Callable[[], T]) -> T:
    """Return func(), retrying a transient failure (is_transient_error()) with doubling waits.

    func is called up to HTTP_MAX_ATTEMPTS times. Any other exception, and the last transient one,
    propagates. description names what is being fetched, for the log.
    """
    for attempt in range(1, HTTP_MAX_ATTEMPTS + 1):
        try:
            return func()
        except Exception as exc:
            if not is_transient_error(exc) or attempt == HTTP_MAX_ATTEMPTS:
                raise
            delay = HTTP_RETRY_DELAY_SECS * 2 ** (attempt - 1)
            logger.warning(
                "Fetching %s failed (attempt %d/%d), retrying in %d s: %s",
                description,
                attempt,
                HTTP_MAX_ATTEMPTS,
                delay,
                exc,
            )
            time.sleep(delay)
    raise AssertionError("unreachable: the last attempt returns or raises")


def _open(url):
    request = urllib.request.Request(url, headers={"User-Agent": get_user_agent()})
    # HTTP_TIMEOUT_SECS limits each wait for the server, not the whole request, so a large file (EBI's run to
    # hundreds of MB) needs no longer one. A request that times out raises TimeoutError, which is_transient_error()
    # retries like a refused connection.
    return urllib.request.urlopen(request, timeout=HTTP_TIMEOUT_SECS)


def fetch_url_bytes(url: str) -> bytes:
    """Return the body at url, retrying transient failures. For listings and files small enough to hold in memory."""

    def fetch():
        with _open(url) as response:
            return response.read()

    return retry_transient_failures(url, fetch)


class TruncatedDownloadError(http.client.HTTPException):
    """A response body ended before the length its Content-Length header declared.

    A subclass of HTTPException, so is_transient_error() retries it like any other cut-off response.
    """


def check_received_length(url: str, headers, received: int) -> None:
    """Raise TruncatedDownloadError unless received is the length headers' Content-Length declares.

    This check is needed because http.client's HTTPResponse.read(amt) returns b"" when the server
    closes the connection before Content-Length bytes have arrived, rather than raising
    IncompleteRead (CPython leaves that out for compatibility), so a loop reading the body in chunks
    ends as if the file were whole. A response without Content-Length is chunked, and http.client
    raises IncompleteRead itself when a chunked body is cut short, so there is nothing to check.
    """
    content_length = headers.get("Content-Length")
    if content_length is None:
        return
    expected = int(content_length)
    if received != expected:
        raise TruncatedDownloadError(f"{url}: received {received} of the {expected} bytes its Content-Length declared")


def list_http_directory(url: str) -> list[str]:
    """Return the entries of the HTTP directory listing at url, which must end in "/": see parse_directory_listing().

    An FTP listing is the alternative: see docs/sources/DownloadPatterns.md for when to use which,
    and for what to do if a host's listing format (EBI's, say) changes.
    """
    if not url.endswith("/"):
        raise ValueError(f"A directory URL must end in '/': {url}")
    return parse_directory_listing(fetch_url_bytes(url).decode("utf-8"))


def download_url(
    url: str, out_path: str, algorithm: str = "sha1", check_digest: Callable[[str], None] | None = None
) -> str:
    """Download url to out_path, retrying transient failures; return the file's hex digest.

    The digest is SHA-1 unless algorithm names another hashlib one. check_digest, if given, is called with it
    before the file is moved to out_path, and rejects the file by raising. That error is not retried: every
    byte the server declared has arrived by then, so the likelier causes are a file or a published checksum
    that is wrong upstream, which waiting several minutes does not mend.

    The file is written through atomic_hashed_write(), so out_path appears only once the whole file
    has arrived (check_received_length() says why that needs checking), and each retry starts from an
    empty file. The parent directory must exist.
    """
    logger.info("Downloading %s to %s", url, out_path)

    def download():
        with _open(url) as response, atomic_hashed_write(out_path, algorithm) as (write, digest):
            received = 0
            while chunk := response.read(1024 * 1024):
                write(chunk)
                received += len(chunk)
            check_received_length(url, response.headers, received)
            if check_digest is not None:
                check_digest(digest.hexdigest())
        return digest.hexdigest()

    return retry_transient_failures(url, download)


def has_sha256(path: str, sha256: str) -> bool:
    """Return whether there is a file at path with this SHA-256 (lowercase hex)."""
    if not os.path.exists(path):
        return False
    with open(path, "rb") as inf:
        return hashlib.file_digest(inf, "sha256").hexdigest() == sha256


def download_pinned_url(url: str, out_path: str, sha256: str) -> None:
    """Make out_path the file at url whose SHA-256 is sha256, downloading it only if it isn't there already.

    For a frozen file that config.yaml pins by URL and SHA-256: a file of an old release, or a dated snapshot. A
    file already at out_path is kept only if it has that SHA-256, since its path doesn't say which one it was
    downloaded for: reusing it because it exists would build from the old file, without an error, after the pin
    is moved. The download raises RuntimeError, leaving nothing at out_path, if the server sends any other file.
    """
    if has_sha256(out_path, sha256):
        return

    def check_sha256(actual):
        if actual != sha256:
            raise RuntimeError(f"{url} has SHA-256 {actual}, but config.yaml pins {sha256}")

    ensure_parent_dir(out_path)
    download_url(url, out_path, "sha256", check_sha256)
