"""Tests for the PANTHER family download and labels.

The file comes over HTTPS only (docs/sources/PANTHER/README.md, "Download"). The network tests check that PANTHER
still serves it, and that the pinned release is the newest; the unit tests pin, offline, which release is asked for,
what happens when the download fails, and the source URL recorded in the labels' metadata.

Run the network tests with: uv run pytest --network tests/datahandlers/test_pantherfamily.py
"""

import re
import shutil
import subprocess
import urllib.error
import urllib.request

import pytest
import yaml

import src.datahandlers.pantherfamily as pantherfamily
from src.babel_utils import get_user_agent
from src.datahandlers.pantherfamily import family_file_location
from src.util import get_config
from src.utils import http_download

# The release a build downloads. The network tests check this one, so they fail before a build does.
VERSION = get_config()["panther_family_version"]
DIRECTORY_URL, FILE_NAME = family_file_location(VERSION)
URL = DIRECTORY_URL + FILE_NAME


@pytest.mark.unit
def test_family_file_location_is_in_the_versioned_directory():
    """Should name a release's own directory, never current_release/, whose contents change with each release."""
    assert family_file_location("20.0") == (
        "https://data.pantherdb.org/ftp/sequence_classifications/20.0/PANTHER_Sequence_Classification_files/",
        "PTHR20.0_human",
    )


@pytest.mark.network
def test_panther_family_version_is_current():
    """config.yaml's panther_family_version should be PANTHER's current release.

    A superseded release stays in its own directory, so a build on one succeeds and quietly ships old families.
    If this fails, docs/sources/PANTHER/README.md says how to move to the new release.
    """
    names = http_download.list_http_directory(family_file_location("current_release")[0])
    human = [name for name in names if name.endswith("_human")]
    assert human == [FILE_NAME], f"PANTHER's current release has {human}, but config.yaml pins {FILE_NAME}"


@pytest.mark.network
def test_panther_http_accessible_with_user_agent():
    """PANTHER should serve the file to our User-Agent.

    A server that can't be reached xfails; an HTTP error or an empty body fails, since either means PANTHER has changed
    something.
    """
    url = URL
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
def test_pull_pantherfamily_downloads_the_file(tmp_path, monkeypatch):
    """pull_pantherfamily() should download the pinned release's file to PANTHER.FAMILY/family.csv.

    A server that can't be reached xfails; any other failure, such as a 404, fails. Retry waits are skipped so an
    unreachable server doesn't take minutes.
    """
    monkeypatch.setattr(pantherfamily, "get_config", lambda: {"download_directory": str(tmp_path)})
    monkeypatch.setattr(http_download.time, "sleep", lambda _secs: None)

    try:
        pantherfamily.pull_pantherfamily(VERSION)
    except RuntimeError as e:
        if http_download.is_transient_error(e.__cause__):
            pytest.xfail(f"PANTHER unreachable (no network?): {e.__cause__}")
        raise

    assert (tmp_path / "PANTHER.FAMILY" / "family.csv").stat().st_size > 0


# DOWNLOADING (offline)


@pytest.fixture
def download_dir(monkeypatch, tmp_path):
    """Make pull_pantherfamily() download into tmp_path, and return it."""
    monkeypatch.setattr(pantherfamily, "get_config", lambda: {"download_directory": str(tmp_path)})
    return tmp_path


def _fail_download_with(monkeypatch, error):
    def download_fails(url, out_path):
        raise error

    monkeypatch.setattr(pantherfamily, "download_url", download_fails)


@pytest.mark.unit
def test_pull_pantherfamily_downloads_the_version_asked_for(monkeypatch, download_dir):
    """Should fetch the file of the version it is given, not of the pinned one, with download_url()."""
    calls = []
    monkeypatch.setattr(pantherfamily, "download_url", lambda url, out_path: calls.append((url, out_path)))
    pantherfamily.pull_pantherfamily("19.0")
    assert calls == [
        (
            "https://data.pantherdb.org/ftp/sequence_classifications/19.0/PANTHER_Sequence_Classification_files/"
            "PTHR19.0_human",
            str(download_dir / "PANTHER.FAMILY" / "family.csv"),
        )
    ]


@pytest.mark.unit
@pytest.mark.parametrize(
    "download_error",
    [
        urllib.error.URLError(ConnectionRefusedError(111, "Connection refused")),
        urllib.error.HTTPError(URL, 404, "Not Found", {}, None),
    ],
    ids=["unreachable", "not-found"],
)
def test_pull_pantherfamily_reports_a_failed_download_with_a_manual_command(monkeypatch, download_dir, download_error):
    """A failed download should raise RuntimeError naming the wget command, chained to the cause."""
    _fail_download_with(monkeypatch, download_error)
    with pytest.raises(RuntimeError, match="To download manually: .*wget") as excinfo:
        pantherfamily.pull_pantherfamily(VERSION)
    assert excinfo.value.__cause__ is download_error


@pytest.mark.unit
@pytest.mark.parametrize("wget_succeeds", [True, False])
def test_manual_download_command_creates_the_output_only_if_wget_succeeds(monkeypatch, download_dir, wget_succeeds):
    """The command in the error should leave get_pantherfamily's output, so a restarted build accepts it.

    A failed wget -O leaves an empty file, which Snakemake would accept too, so then there should be no output. Runs the command itself, with a stand-in for wget, after removing the output directory as Snakemake does when the
    rule fails.
    """
    _fail_download_with(monkeypatch, urllib.error.URLError(ConnectionRefusedError(111, "Connection refused")))
    with pytest.raises(RuntimeError) as excinfo:
        pantherfamily.pull_pantherfamily(VERSION)
    command = re.search(r"To download manually: (.*)", str(excinfo.value)).group(1)

    family_dir = download_dir / "PANTHER.FAMILY"
    shutil.rmtree(family_dir)
    # Called as: wget URL -O FILE
    fake_wget = 'echo "downloaded from $1" > "$3"' if wget_succeeds else ': > "$3"; return 4'
    result = subprocess.run(["sh", "-c", f"wget() {{ {fake_wget}; }}; {command}"])

    assert (result.returncode == 0) == wget_succeeds
    outfile = family_dir / "family.csv"
    assert outfile.exists() == wget_succeeds
    if wget_succeeds:
        assert outfile.read_text().strip() == f"downloaded from {URL}"


@pytest.mark.unit
def test_pull_pantherfamily_lets_a_local_write_error_through(monkeypatch, download_dir):
    """An error writing the local file is not the download failing, so it should propagate unchanged."""
    disk_full = OSError(28, "No space left on device")
    _fail_download_with(monkeypatch, disk_full)
    with pytest.raises(OSError) as excinfo:
        pantherfamily.pull_pantherfamily(VERSION)
    assert excinfo.value is disk_full


# LABELS AND PROVENANCE (offline)


# Line 2 of PTHR19.0_human (UniProtKB:Q9NS28, RGS18) as downloaded from PANTHER on 2026-12-14, copied verbatim.
# Re-derive with: grep -P '\tPTHR10845:SF155\t' PTHR19.0_human
PTHR19_HUMAN_RGS18_ROW = "HUMAN|HGNC=14261|UniProtKB=Q9NS28\tQ9NS28\tRGS18\tPTHR10845:SF155\tREGULATOR OF G PROTEIN SIGNALING\tREGULATOR OF G-PROTEIN SIGNALING 18\t\t\t\tG-protein modulator#PC00022;protein-binding activity modulator#PC00095;GTPase-activating protein#PC00257\tHeterotrimeric G-protein signaling pathway-Gi alpha and Gs alpha mediated pathway#P00026>RGS#P00704;Heterotrimeric G-protein signaling pathway-Gq alpha and Go alpha mediated pathway#P00027>RGS#P00731;Inflammation mediated by chemokine and cytokine signaling pathway#P00031>RGS#P00833\n"


@pytest.mark.unit
def test_pull_labels_records_the_url_of_the_release(tmp_path):
    """pull_labels() should write labels, and name as their source the URL of the release it is given."""
    infile = tmp_path / "family.csv"
    infile.write_text(PTHR19_HUMAN_RGS18_ROW)
    labels, metadata_yaml = tmp_path / "labels", tmp_path / "metadata.yaml"

    pantherfamily.pull_labels(str(infile), "19.0", str(labels), str(metadata_yaml))

    assert labels.read_text() == (
        "PANTHER.FAMILY:PTHR10845\tREGULATOR OF G PROTEIN SIGNALING\n"
        "PANTHER.FAMILY:PTHR10845:SF155\tREGULATOR OF G-PROTEIN SIGNALING 18\n"
    )
    metadata = yaml.safe_load(metadata_yaml.read_text())
    assert [source["url"] for source in metadata["sources"]] == [
        "https://data.pantherdb.org/ftp/sequence_classifications/19.0/PANTHER_Sequence_Classification_files/"
        "PTHR19.0_human"
    ]
