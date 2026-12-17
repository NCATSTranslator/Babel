"""Tests for the PANTHER family download: which release it asks for, and (network tests) that PANTHER serves it.

The pipeline uses FTP (ftp.pantherdb.org), but FTP is often blocked by HPC firewalls.
PANTHER also exposes the same files over HTTP; these tests check both endpoints.

Run with: uv run pytest --network tests/datahandlers/test_pantherfamily.py
"""

import ftplib
import urllib.error
import urllib.request

import pytest

import src.datahandlers.pantherfamily as pantherfamily
from src.babel_utils import get_user_agent
from src.datahandlers.pantherfamily import FTP_HOST, HTTP_ROOT, family_file_location
from src.util import get_config
from src.utils.ebi_ftp import list_ebi_directory

# The release a build downloads. The network tests check this one, so they fail before a build does.
VERSION = get_config()["panther_family_version"]
FTP_DIR, FTP_FILE = family_file_location(VERSION)

# The shortest row of 20.0/PANTHER_Sequence_Classification_files/PTHR20.0_human, verbatim.
FAMILY_ROW = "HUMAN|HGNC=24458|UniProtKB=O94850\tO94850\tDDN\tPTHR16757:SF1\tDENDRIN\tDENDRIN\t\t\t\t\t"


@pytest.mark.unit
def test_family_file_location_is_in_the_versioned_directory():
    """Should name a release's own directory, never current_release/, whose contents change with each release."""
    assert family_file_location("20.0") == (
        "/sequence_classifications/20.0/PANTHER_Sequence_Classification_files/",
        "PTHR20.0_human",
    )


@pytest.mark.unit
def test_pull_pantherfamily_downloads_the_version_asked_for(monkeypatch):
    """Should ask FTP for the version it is given."""
    calls = []
    monkeypatch.setattr(pantherfamily, "pull_via_ftp", lambda *args, **kwargs: calls.append(args))
    pantherfamily.pull_pantherfamily("19.0")
    assert calls == [(FTP_HOST, *family_file_location("19.0"))]


@pytest.mark.unit
def test_pull_labels_writes_both_labels_and_records_the_version(tmp_path):
    """Should label a row's family and subfamily, and name the version downloaded in the metadata."""
    infile = tmp_path / "family.csv"
    infile.write_text(FAMILY_ROW + "\n")
    labels, metadata = tmp_path / "labels", tmp_path / "metadata.yaml"
    pantherfamily.pull_labels(str(infile), str(labels), str(metadata), "20.0")
    subfamily, family_name, subfamily_name = FAMILY_ROW.split("\t")[3:6]
    assert labels.read_text().splitlines() == [
        f"PANTHER.FAMILY:{subfamily.split(':')[0]}\t{family_name}",
        f"PANTHER.FAMILY:{subfamily}\t{subfamily_name}",
    ]
    assert "/sequence_classifications/20.0/PANTHER_Sequence_Classification_files/PTHR20.0_human" in metadata.read_text()


@pytest.mark.network
def test_panther_family_version_is_current():
    """config.yaml's panther_family_version should be PANTHER's current release.

    A superseded release stays in its own directory, so a build on one succeeds and quietly ships old families.
    If this fails, docs/sources/PANTHER/README.md says how to move to the new release.
    """
    names = list_ebi_directory(f"{HTTP_ROOT}{family_file_location('current_release')[0]}")
    human = [name for name in names if name.endswith("_human")]
    assert human == [FTP_FILE], f"PANTHER's current release has {human}, but config.yaml pins {FTP_FILE}"


@pytest.mark.network
def test_panther_ftp_accessible():
    """PANTHER FTP endpoint should be reachable and list the expected file.

    This test is expected to fail on HPC nodes where outbound FTP (port 21) is
    firewalled — in that case the pipeline should use the HTTP endpoint instead.
    """
    try:
        ftp = ftplib.FTP(FTP_HOST, timeout=30)
        ftp.login()
        ftp.cwd(FTP_DIR)
        names = ftp.nlst()
        ftp.quit()
    except (TimeoutError, OSError) as e:
        pytest.xfail(f"FTP connection to {FTP_HOST} timed out or was refused — likely firewalled: {e}")
    except ftplib.all_errors as e:
        pytest.xfail(f"FTP error connecting to {FTP_HOST}: {e}")

    assert any(FTP_FILE in n for n in names), (
        f"Expected to find '{FTP_FILE}' in FTP listing of {FTP_HOST}{FTP_DIR}; got: {names[:10]}"
    )


@pytest.mark.network
def test_panther_http_accessible_with_user_agent():
    """PANTHER HTTP endpoint should be reachable with our User-Agent.

    This is the fallback when FTP is blocked (e.g. on HPC). If this test passes
    and test_panther_ftp_accessible xfails, the pull_pantherfamily() function
    falls back to HTTP automatically.
    """
    url = HTTP_ROOT + FTP_DIR + FTP_FILE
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
    is tried and produces a non-empty output file at the expected path.
    """

    def ftp_refused(*args, **kwargs):
        raise OSError("Connection refused (simulating HPC FTP firewall)")

    monkeypatch.setattr("src.datahandlers.pantherfamily.pull_via_ftp", ftp_refused)
    monkeypatch.setattr("src.datahandlers.pantherfamily.get_config", lambda: {"download_directory": str(tmp_path)})
    monkeypatch.setattr("src.datahandlers.pantherfamily.get_user_agent", lambda: "Babel/test")

    try:
        pantherfamily.pull_pantherfamily(VERSION)
    except (TimeoutError, urllib.error.URLError) as e:
        pytest.xfail(f"HTTP fallback also unreachable (no network?): {e}")

    outfile = tmp_path / "PANTHER.FAMILY" / "family.csv"
    assert outfile.exists(), f"Expected output file {outfile} was not created"
    assert outfile.stat().st_size > 0, f"Output file {outfile} is empty"
