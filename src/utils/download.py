"""Download helpers: atomic, hashed writes, shared by pull_via_ftp() in src.babel_utils (including its decompressed
output), the MeSH HTTPS downloader and src.utils.http_download; and running wget for pull_via_wget() so that a failure can
say what went wrong."""

import ftplib
import hashlib
import os
import re
import subprocess
from contextlib import contextmanager


@contextmanager
def atomic_hashed_write(out_path, algorithm="sha1"):
    """Yield ``(write, digest)`` for saving a download to out_path.

    write(chunk) appends chunk to out_path.part and adds it to digest, a hashlib object for ``algorithm`` (SHA-1 by
    default; Ensembl publishes MD5s), so a caller that verifies or records the checksum need not read the file again.
    out_path.part is renamed to out_path only if the with block exits cleanly, and is removed otherwise, so an
    interrupted or rejected download (raise inside the block to reject one) never leaves a partial file under the name
    a later run, or a Snakemake rerun, checks for.
    """
    part_path = f"{out_path}.part"
    digest = hashlib.new(algorithm)
    try:
        with open(part_path, "wb") as outf:

            def write(chunk):
                digest.update(chunk)
                outf.write(chunk)

            yield write, digest
        os.replace(part_path, out_path)
    finally:
        if os.path.exists(part_path):
            os.remove(part_path)


# How long an FTP connection waits for the server before raising TimeoutError. ftplib sets no limit of its own, so
# without this a server that goes quiet partway through a file hangs the rule, and its `retries:` never run (#1472).
# The limit is on each wait, not on the whole download, so a large file needs no longer one. A minute is far longer
# than a working server pauses for, and short enough that a rule's retries soon follow. Connecting tries each of a
# host's addresses in turn, so a host with two that are both silent takes twice as long to fail.
FTP_TIMEOUT_SECS = 60


def connect_ftp(host: str, timeout: float | None = None) -> ftplib.FTP:
    """Connect to an FTP server, without logging in. Use this, not ftplib.FTP(), which waits for the server for ever.

    timeout is how many seconds each wait for the server may last before TimeoutError is raised; None means
    FTP_TIMEOUT_SECS. It is read here, on each call, rather than as the parameter's default, which Python fixes when
    the function is defined: tests/test_ftp.py shortens it by monkeypatching FTP_TIMEOUT_SECS.
    """
    return ftplib.FTP(host, timeout=FTP_TIMEOUT_SECS if timeout is None else timeout)


# How long an HTTP request waits for the server before failing: pass it as `timeout=` to every requests call and every
# urllib open. Neither library sets a limit of its own, so without one a server that goes quiet partway through a file
# hangs the rule, and its `retries:` never run (#1478). Ruff's S113 rule catches a requests.get() or requests.post()
# without one, but not a requests.Session call or a urllib one.
#
# Both libraries apply it to each wait (for the connection, and for each read), not to the whole download, so a large
# file needs no longer one. It is longer than FTP_TIMEOUT_SECS because several callers send queries that the server
# works on before it answers anything (a SPARQL query, KEGG's and PubChem's REST APIs, the UMLS download API). Five
# minutes matches pull_via_wget()'s read timeout. A download that needs another value passes it as `timeout=` to
# pull_via_urllib(), pull_via_ftp() or ThrottledRequester (src.babel_utils), as to connect_ftp(): each treats None,
# its default, as this constant, read at call time, so a test can also shorten it with monkeypatch.
HTTP_TIMEOUT_SECS = 300


def retrieve_ftp_file(ftp, ftpfile, out_path) -> str:
    """Download ftpfile (relative to ftp's working directory, or absolute) to out_path; return its SHA-1 hex digest.

    ftp is an open, logged-in ftplib.FTP. The file is written through atomic_hashed_write().
    """
    with atomic_hashed_write(out_path) as (write, sha1):
        ftp.retrbinary(f"RETR {ftpfile}", write)
    return sha1.hexdigest()


def run_wget(command_line: list[str]) -> tuple[int, str]:
    """Run a wget command line; return its exit status and everything it wrote to stderr.

    wget writes its progress and every request it makes to stderr. That output is passed through to this process's
    stderr as it arrives, so a long download still shows its progress in a Snakemake log, and is also kept, so that
    describe_wget_redirect_failure() can read it if wget fails.
    """
    process = subprocess.Popen(command_line, stderr=subprocess.PIPE)
    output = bytearray()
    # read1() returns whatever is available rather than waiting for a full line: wget redraws its progress bar
    # with carriage returns, so a line can take as long as the download.
    for chunk in iter(lambda: process.stderr.read1(65536), b""):
        os.write(2, chunk)
        output += chunk
    return process.wait(), output.decode("utf-8", errors="replace")


# The line wget writes as it starts each request (`--2026-12-11 18:26:45--  (try: 2)  http://...`), and the line
# that ends with the server's answer (`... awaiting response... 301 Moved Permanently`, or `... No data received.`).
# These are wget's English messages: under a locale that translates them nothing matches, and
# describe_wget_redirect_failure() finds no redirect to describe.
WGET_REQUEST_LINE = re.compile(r"^--\d{4}-\d\d-\d\d \d\d:\d\d:\d\d--\s+(?:\(try:\s*\d+\)\s+)?(\S+)$")
WGET_RESPONSE_LINE = re.compile(r"awaiting response\.\.\. (.+?)\.?$")


def describe_wget_redirect_failure(wget_output: str, url: str) -> str | None:
    """Describe the last request in wget's output that failed after being redirected to, or None if none was.

    A redirect is easy to remove by asking for its target in the first place (a directory URL without its trailing
    slash costs an extra request that some servers answer with a 301), so when the redirect came from `url`, the URL
    wget was asked for, the description suggests that.
    """
    redirected_from = {}  # the URL a redirect led to -> (the URL redirected, its HTTP status line)
    following = None  # the redirect wget has just announced it is following
    current_url = last_response = None
    failure = None  # (url, response) of the last request that failed
    for line in wget_output.splitlines():
        if match := WGET_REQUEST_LINE.match(line):
            current_url = match.group(1)
            if following:
                redirected_from[current_url] = following
                following = None
        elif match := WGET_RESPONSE_LINE.search(line):
            response = match.group(1)
            if response[:1] not in ("2", "3"):
                failure = (current_url, response)
            last_response = response
        elif line.startswith("Location: ") and line.endswith("[following]"):
            following = (current_url, last_response)

    if failure is None or failure[0] not in redirected_from:
        return None
    target, response = failure
    source, redirect_status = redirected_from[target]
    if response[:1].isdigit():
        response = f"HTTP {response}"
    description = (
        f"Request {source} was redirected via HTTP {redirect_status} to {target}, which failed with {response}."
    )
    if source == url:
        description += f" Changing the URL to {target} could prevent the redirect."
    return description
