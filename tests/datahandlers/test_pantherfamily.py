"""Tests for the PANTHER family download and labels.

The pipeline uses FTP (ftp.pantherdb.org), but FTP is often blocked by HPC firewalls.
PANTHER also exposes the same files over HTTPS. The network tests check both endpoints;
the unit tests pin, offline, which release is asked for, how the FTP network test tells a firewall from an upstream
change, the HTTPS fallback, and the source URL recorded in the labels' metadata.

Run the network tests with: uv run pytest --network tests/datahandlers/test_pantherfamily.py
"""

import contextlib
import ftplib
import re
import shutil
import subprocess
import urllib.error
import urllib.request

import pytest
import yaml

import src.datahandlers.pantherfamily as pantherfamily
from src.babel_utils import get_user_agent
from src.datahandlers.pantherfamily import FTP_HOST, HTTP_ROOT, family_file_location
from src.util import get_config
from src.utils import http_download

# The release a build downloads. The network tests check this one, so they fail before a build does.
VERSION = get_config()["panther_family_version"]
FTP_DIR, FTP_FILE = family_file_location(VERSION)
HTTP_URL = HTTP_ROOT + FTP_DIR + FTP_FILE


@pytest.mark.unit
def test_family_file_location_is_in_the_versioned_directory():
    """Should name a release's own directory, never current_release/, whose contents change with each release."""
    assert family_file_location("20.0") == (
        "/sequence_classifications/20.0/PANTHER_Sequence_Classification_files/",
        "PTHR20.0_human",
    )


@pytest.mark.unit
def test_pull_pantherfamily_downloads_the_version_asked_for(monkeypatch, tmp_path):
    """Should ask FTP for the version it is given."""
    calls = []
    monkeypatch.setattr(pantherfamily, "pull_via_ftp", lambda *args, **kwargs: calls.append(args))
    pantherfamily.pull_pantherfamily("19.0", tmp_path / "family.csv.source_url")
    assert calls == [(FTP_HOST, *family_file_location("19.0"))]


@pytest.mark.network
def test_panther_family_version_is_current():
    """config.yaml's panther_family_version should be PANTHER's current release.

    A superseded release stays in its own directory, so a build on one succeeds and quietly ships old families.
    If this fails, docs/sources/PANTHER/README.md says how to move to the new release.
    """
    names = http_download.list_http_directory(f"{HTTP_ROOT}{family_file_location('current_release')[0]}")
    human = [name for name in names if name.endswith("_human")]
    assert human == [FTP_FILE], f"PANTHER's current release has {human}, but config.yaml pins {FTP_FILE}"


class _FTPUnreachable(Exception):
    """The FTP control connection to FTP_HOST could not be opened (refused, timed out, or closed at once)."""


def _fetch_ftp_listing():
    """List the PANTHER release directory over FTP.

    Raises _FTPUnreachable when the connection itself fails -- the usual case on hosts
    where outbound FTP (port 21) is firewalled. Only the ftplib.FTP() constructor is
    wrapped: an error from login()/cwd()/nlst(), a socket error included (a reset
    connection, a data-channel timeout), propagates unchanged, because once the server
    has answered, a failure points at an upstream change rather than a firewall. A
    temporary 4xx reply (ftplib.error_temp, e.g. a "421 Too many users" greeting)
    propagates unchanged from either phase, for the caller to treat as transient.
    """
    try:
        ftp = ftplib.FTP(FTP_HOST, timeout=30)
    except ftplib.error_temp:
        raise
    except (OSError, EOFError) as e:
        raise _FTPUnreachable(e) from e
    try:
        ftp.login()
        ftp.cwd(FTP_DIR)
        return ftp.nlst()
    finally:
        with contextlib.suppress(ftplib.all_errors):
            ftp.quit()


def _assert_expected_file_listed(names):
    """The FTP listing must contain the PANTHER human family file.

    A listing that succeeds but misses the expected file is an upstream change (file
    moved, renamed, or dropped), never a network flake -- see issue #1102.
    """
    assert any(FTP_FILE in n for n in names), (
        f"Expected to find '{FTP_FILE}' in FTP listing of {FTP_HOST}{FTP_DIR}; got: {names[:10]}"
    )


@pytest.mark.network
def test_panther_ftp_accessible():
    """PANTHER FTP endpoint should be reachable and list the expected file.

    A connection that cannot be opened is an expected xfail on firewalled hosts (HPC
    nodes), where the pipeline falls back to HTTP instead, and so is a temporary 4xx
    reply, which FTP defines as worth retrying later. Any other failure once the server
    has answered -- or a listing missing the expected file -- fails outright: that is
    the signal that ftp.pantherdb.org changed upstream, which a blanket xfail would
    hide (issue #1102).
    """
    try:
        names = _fetch_ftp_listing()
    except _FTPUnreachable as e:
        pytest.xfail(f"FTP connection to {FTP_HOST} refused or timed out -- likely firewalled: {e}")
    except ftplib.error_temp as e:
        pytest.xfail(f"{FTP_HOST} sent a temporary FTP error -- try again later: {e}")
    except ftplib.all_errors as e:
        pytest.fail(
            f"Connected to {FTP_HOST}, but the FTP session failed -- possible upstream change at ftp.pantherdb.org: {e}"
        )
    _assert_expected_file_listed(names)


@pytest.mark.network
def test_panther_http_accessible_with_user_agent():
    """PANTHER HTTP endpoint should be reachable with our User-Agent.

    This is the fallback when FTP is blocked (e.g. on HPC). If this test passes
    and test_panther_ftp_accessible xfails, the pull_pantherfamily() function
    falls back to HTTP automatically.
    """
    url = HTTP_URL
    req = urllib.request.Request(url, headers={"User-Agent": get_user_agent()})
    try:
        with urllib.request.urlopen(req, timeout=60) as resp:
            chunk = resp.read(1024)
        assert len(chunk) > 0, "PANTHER HTTP endpoint returned an empty body"
    except urllib.error.HTTPError as e:
        pytest.fail(f"PANTHER HTTP URL {url} returned HTTP {e.code} with User-Agent '{get_user_agent()}'")
    except (TimeoutError, urllib.error.URLError) as e:
        pytest.xfail(f"PANTHER HTTP endpoint unreachable: {e}")


@pytest.mark.network
def test_pull_pantherfamily_falls_back_to_http_when_ftp_blocked(tmp_path, monkeypatch):
    """pull_pantherfamily() must fall back to HTTP when FTP is blocked (HPC firewall scenario).

    Simulates the HPC environment where port 21 is refused, confirms the HTTP mirror
    is tried and produces a non-empty output file at the expected path. An unreachable
    mirror xfails (no network here); any other failure of the mirror, such as a 404,
    fails. Retry waits are skipped so an unreachable mirror doesn't take minutes.
    """

    def ftp_refused(*args, **kwargs):
        raise OSError("Connection refused (simulating HPC FTP firewall)")

    monkeypatch.setattr("src.datahandlers.pantherfamily.pull_via_ftp", ftp_refused)
    monkeypatch.setattr("src.datahandlers.pantherfamily.get_config", lambda: {"download_directory": str(tmp_path)})
    monkeypatch.setattr(http_download.time, "sleep", lambda _secs: None)

    source_url_file = tmp_path / "family.csv.source_url"
    try:
        pantherfamily.pull_pantherfamily(VERSION, source_url_file)
    except RuntimeError as e:
        if http_download.is_transient_error(e.__cause__):
            pytest.xfail(f"HTTP fallback also unreachable (no network?): {e.__cause__}")
        raise

    outfile = tmp_path / "PANTHER.FAMILY" / "family.csv"
    assert outfile.exists(), f"Expected output file {outfile} was not created"
    assert outfile.stat().st_size > 0, f"Output file {outfile} is empty"
    assert source_url_file.read_text().strip() == HTTP_URL


# FTP session behavior (offline)
#
# The xfail-vs-fail distinction above cannot be exercised in CI by hitting
# ftp.pantherdb.org, so these tests drive _fetch_ftp_listing() through a stub
# FTP server and call the real test function to pin each branch.


class _StubFTP:
    """ftplib.FTP stand-in with scriptable connection/session behavior.

    connect_error is raised from the constructor (simulating a refused/timed-out
    connection); session_error is raised from login()/cwd()/nlst() (simulating a
    session that fails after connecting). Otherwise nlst() returns `listing`.
    """

    def __init__(self, listing=None, connect_error=None, session_error=None):
        if connect_error is not None:
            raise connect_error
        self._listing = listing if listing is not None else []
        self._session_error = session_error

    def login(self):
        self._raise_session_error()

    def cwd(self, _directory):
        self._raise_session_error()

    def nlst(self):
        self._raise_session_error()
        return self._listing

    def quit(self):
        pass

    def _raise_session_error(self):
        if self._session_error is not None:
            raise self._session_error


def _ftp_refused(*args, **kwargs):
    raise OSError("Connection refused (simulating firewalled FTP)")


def _ftp_session_fails(*args, **kwargs):
    return _StubFTP(session_error=ftplib.error_perm("550 No such file or directory (simulating upstream move)"))


@pytest.mark.unit
def test_panther_ftp_accessible_xfails_when_ftp_refused(monkeypatch):
    """A refused FTP connection must xfail (firewalled host), not fail.

    This pins the deliberate HPC behavior: on a firewalled host the pipeline falls
    back to HTTP instead of erroring.
    """
    monkeypatch.setattr(ftplib, "FTP", _ftp_refused)
    with pytest.raises(pytest.xfail.Exception):
        test_panther_ftp_accessible()


@pytest.mark.unit
def test_panther_ftp_session_failure_after_connect_fails_not_xfails(monkeypatch):
    """A session error after connecting must fail, not xfail.

    The old blanket xfail reported an upstream change (moved directory, dropped
    file) the same way it reports a firewalled host. Failing keeps the signal that
    ftp.pantherdb.org changed (issue #1102).
    """
    monkeypatch.setattr(ftplib, "FTP", _ftp_session_fails)
    with pytest.raises(pytest.fail.Exception, match="possible upstream change"):
        test_panther_ftp_accessible()


@pytest.mark.unit
@pytest.mark.parametrize(
    "session_error",
    [
        ConnectionResetError("Connection reset by peer (simulating a dropped session)"),
        TimeoutError("timed out (simulating a data channel that stopped answering)"),
    ],
)
def test_panther_ftp_socket_error_after_connect_fails_not_xfails(monkeypatch, session_error):
    """A socket error *after* connecting must fail, even though it is an OSError.

    Only the connection itself is a firewall symptom; telling the two apart by
    exception type alone would xfail these, hiding the upstream change they may mean.
    """
    monkeypatch.setattr(ftplib, "FTP", lambda *args, **kwargs: _StubFTP(session_error=session_error))
    with pytest.raises(pytest.fail.Exception, match="possible upstream change"):
        test_panther_ftp_accessible()


@pytest.mark.unit
@pytest.mark.parametrize(
    "stub_kwargs",
    [
        {"connect_error": ftplib.error_temp("421 Too many users (simulating a busy greeting)")},
        {"session_error": ftplib.error_temp("421 Too many users (simulating a busy session)")},
    ],
    ids=["greeting", "session"],
)
def test_panther_ftp_temporary_error_xfails(monkeypatch, stub_kwargs):
    """A temporary 4xx reply must xfail, whether it comes as the greeting or later in the session.

    FTP defines 4xx replies as transient, so a busy server is not an upstream change.
    """
    monkeypatch.setattr(ftplib, "FTP", lambda *args, **kwargs: _StubFTP(**stub_kwargs))
    with pytest.raises(pytest.xfail.Exception, match="temporary FTP error"):
        test_panther_ftp_accessible()


@pytest.mark.unit
def test_panther_ftp_listing_missing_file_fails(monkeypatch):
    """A successful listing without the expected file must fail.

    Negative control for _assert_expected_file_listed(): if ftp.pantherdb.org drops
    or renames the family file, the test fails instead of passing silently.
    """
    monkeypatch.setattr(ftplib, "FTP", lambda *args, **kwargs: _StubFTP(listing=["README.txt", "PTHR18.0_human"]))
    with pytest.raises(AssertionError, match=FTP_FILE):
        test_panther_ftp_accessible()


@pytest.mark.unit
def test_panther_ftp_accessible_passes_when_file_listed(monkeypatch):
    """A reachable endpoint listing the expected file passes with no xfail."""
    monkeypatch.setattr(ftplib, "FTP", lambda *args, **kwargs: _StubFTP(listing=["README.txt", FTP_FILE]))
    test_panther_ftp_accessible()  # must not raise


# HTTP fallback (offline)


def _ftp_blocked(monkeypatch, tmp_path):
    """Make pull_pantherfamily() see a refused FTP connection and download into tmp_path."""

    def ftp_refused(*args, **kwargs):
        raise OSError("Connection refused (simulating HPC FTP firewall)")

    monkeypatch.setattr(pantherfamily, "pull_via_ftp", ftp_refused)
    monkeypatch.setattr(pantherfamily, "get_config", lambda: {"download_directory": str(tmp_path)})


@pytest.mark.unit
def test_pull_pantherfamily_downloads_the_mirror_through_download_url(monkeypatch, tmp_path):
    """When FTP is refused, the HTTP mirror is fetched with download_url(), into the FTP download's path."""
    _ftp_blocked(monkeypatch, tmp_path)
    calls = []
    monkeypatch.setattr(pantherfamily, "download_url", lambda url, out_path: calls.append((url, out_path)))
    source_url_file = tmp_path / "family.csv.source_url"
    pantherfamily.pull_pantherfamily(VERSION, source_url_file)
    assert calls == [(HTTP_URL, str(tmp_path / "PANTHER.FAMILY" / "family.csv"))]
    assert source_url_file.read_text().strip() == HTTP_URL


@pytest.mark.unit
@pytest.mark.parametrize(
    "mirror_error",
    [
        urllib.error.URLError(ConnectionRefusedError(111, "Connection refused")),
        urllib.error.HTTPError(HTTP_URL, 404, "Not Found", {}, None),
    ],
    ids=["unreachable", "not-found"],
)
def test_pull_pantherfamily_reports_a_failed_mirror_with_a_manual_command(monkeypatch, tmp_path, mirror_error):
    """A mirror that fails after FTP has too raises RuntimeError naming the wget command, chained to the cause."""
    _ftp_blocked(monkeypatch, tmp_path)

    def mirror_fails(url, out_path):
        raise mirror_error

    monkeypatch.setattr(pantherfamily, "download_url", mirror_fails)
    with pytest.raises(RuntimeError, match="To download manually: .*wget") as excinfo:
        pantherfamily.pull_pantherfamily(VERSION, tmp_path / "family.csv.source_url")
    assert excinfo.value.__cause__ is mirror_error


@pytest.mark.unit
def test_manual_download_command_creates_every_output_of_the_rule(monkeypatch, tmp_path):
    """The command in the error leaves both of get_pantherfamily's outputs, so a restarted build accepts them.

    Runs the command itself, with a stand-in for wget, after removing the output directory as Snakemake does when the
    rule fails.
    """
    _ftp_blocked(monkeypatch, tmp_path)

    def mirror_fails(url, out_path):
        raise urllib.error.URLError(ConnectionRefusedError(111, "Connection refused"))

    monkeypatch.setattr(pantherfamily, "download_url", mirror_fails)
    family_dir = tmp_path / "PANTHER.FAMILY"
    source_url_file = family_dir / "family.csv.source_url"
    with pytest.raises(RuntimeError) as excinfo:
        pantherfamily.pull_pantherfamily(VERSION, source_url_file)
    command = re.search(r"To download manually: (.*)", str(excinfo.value)).group(1)

    shutil.rmtree(family_dir)
    fake_wget = 'wget() { echo "downloaded from $1" > "$3"; }; '  # Called as: wget URL -O FILE
    subprocess.run(["sh", "-c", fake_wget + command], check=True)

    assert (family_dir / "family.csv").read_text().strip() == f"downloaded from {HTTP_URL}"
    assert source_url_file.read_text().strip() == HTTP_URL


@pytest.mark.unit
def test_pull_pantherfamily_lets_a_local_write_error_through(monkeypatch, tmp_path):
    """An error writing the local file is not the mirror failing, so it propagates unchanged."""
    _ftp_blocked(monkeypatch, tmp_path)
    disk_full = OSError(28, "No space left on device")

    def write_fails(url, out_path):
        raise disk_full

    monkeypatch.setattr(pantherfamily, "download_url", write_fails)
    with pytest.raises(OSError) as excinfo:
        pantherfamily.pull_pantherfamily(VERSION, tmp_path / "family.csv.source_url")
    assert excinfo.value is disk_full


# Provenance (offline)


@pytest.mark.unit
def test_pull_pantherfamily_records_the_ftp_url_when_ftp_works(monkeypatch, tmp_path):
    """A successful FTP download records the FTP URL, and never touches the mirror."""
    monkeypatch.setattr(pantherfamily, "pull_via_ftp", lambda *args, **kwargs: None)
    monkeypatch.setattr(pantherfamily, "get_config", lambda: {"download_directory": str(tmp_path)})
    monkeypatch.setattr(pantherfamily, "download_url", lambda *args: pytest.fail("mirror used although FTP worked"))
    source_url_file = tmp_path / "family.csv.source_url"
    pantherfamily.pull_pantherfamily(VERSION, source_url_file)
    assert source_url_file.read_text().strip() == f"ftp://{FTP_HOST}{FTP_DIR}{FTP_FILE}"


# Line 2 of PTHR19.0_human (UniProtKB:Q9NS28, RGS18) as downloaded from PANTHER on 2026-12-14, copied verbatim.
# Re-derive with: grep -P '\tPTHR10845:SF155\t' PTHR19.0_human
PTHR19_HUMAN_RGS18_ROW = "HUMAN|HGNC=14261|UniProtKB=Q9NS28\tQ9NS28\tRGS18\tPTHR10845:SF155\tREGULATOR OF G PROTEIN SIGNALING\tREGULATOR OF G-PROTEIN SIGNALING 18\t\t\t\tG-protein modulator#PC00022;protein-binding activity modulator#PC00095;GTPase-activating protein#PC00257\tHeterotrimeric G-protein signaling pathway-Gi alpha and Gs alpha mediated pathway#P00026>RGS#P00704;Heterotrimeric G-protein signaling pathway-Gq alpha and Go alpha mediated pathway#P00027>RGS#P00731;Inflammation mediated by chemokine and cytokine signaling pathway#P00031>RGS#P00833\n"


@pytest.mark.unit
def test_pull_labels_records_the_url_the_file_came_from(tmp_path):
    """pull_labels() writes labels and names, as the source, the URL pull_pantherfamily() recorded."""
    infile = tmp_path / "family.csv"
    infile.write_text(PTHR19_HUMAN_RGS18_ROW)
    source_url_file = tmp_path / "family.csv.source_url"
    mirror_url = HTTP_URL
    source_url_file.write_text(mirror_url + "\n")
    labels, metadata_yaml = tmp_path / "labels", tmp_path / "metadata.yaml"

    pantherfamily.pull_labels(str(infile), str(source_url_file), str(labels), str(metadata_yaml))

    assert labels.read_text() == (
        "PANTHER.FAMILY:PTHR10845\tREGULATOR OF G PROTEIN SIGNALING\n"
        "PANTHER.FAMILY:PTHR10845:SF155\tREGULATOR OF G-PROTEIN SIGNALING 18\n"
    )
    metadata = yaml.safe_load(metadata_yaml.read_text())
    assert [source["url"] for source in metadata["sources"]] == [mirror_url]
