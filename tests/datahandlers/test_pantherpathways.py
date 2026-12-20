"""Tests for the PANTHER pathway download and labels: which release Babel asks for, and that PANTHER still serves it.

Run the network tests with: uv run pytest --network tests/datahandlers/test_pantherpathways.py
"""

import pytest

from src.datahandlers import pantherpathways
from src.util import get_config
from src.utils.http_download import list_http_directory

# The release a build downloads.
VERSION = get_config()["panther_pathway_version"]

# The shortest row of 3.6.8/SequenceAssociationPathway3.6.8.txt, verbatim.
PATHWAY_ROW = (
    "P00005\tAngiogenesis\tP00239\tEph\tRAT|RGD=2540|UniProtKB=P52796\tEphrin-B1\tISS\t\t\tPTHR11304:SF17\tEPHRIN-B1"
)


@pytest.mark.unit
def test_pathway_file_location_is_in_the_versioned_directory():
    """Should name a release's own directory, never current_release/, whose contents change with each release."""
    assert pantherpathways.pathway_file_location("3.6.8") == (
        "https://data.pantherdb.org/ftp/pathway/3.6.8/",
        "SequenceAssociationPathway3.6.8.txt",
    )


@pytest.mark.unit
def test_pull_panther_pathways_downloads_the_version_asked_for(monkeypatch):
    """Should download the version it is given, under the name the rule declares as its output."""
    calls = []
    monkeypatch.setattr(pantherpathways, "pull_via_urllib", lambda *args, **kwargs: calls.append((args, kwargs)))
    pantherpathways.pull_panther_pathways("3.6.7")
    assert calls == [
        (pantherpathways.pathway_file_location("3.6.7"), {"decompress": False, "subpath": "PANTHER.PATHWAY"})
    ]


@pytest.mark.unit
def test_make_pathway_labels_writes_each_pathway_once(tmp_path):
    """Should write one label for a pathway, however many proteins the file lists in it."""
    infile, labels = tmp_path / "pathways.txt", tmp_path / "labels"
    infile.write_text(f"{PATHWAY_ROW}\n{PATHWAY_ROW}\n")
    pantherpathways.make_pathway_labels(str(infile), str(labels))
    pathway, name = PATHWAY_ROW.split("\t")[:2]
    assert labels.read_text() == f"PANTHER.PATHWAY:{pathway}\t{name}\n"


@pytest.mark.network
def test_panther_pathway_version_is_served_and_current():
    """config.yaml's panther_pathway_version should be served from its own directory, and be PANTHER's current release.

    A superseded release stays in its own directory, so a build on one succeeds and quietly ships old pathways.
    If this fails, docs/sources/PANTHER/README.md says how to move to the new release.
    """
    directory, name = pantherpathways.pathway_file_location(VERSION)
    assert name in list_http_directory(directory)
    current = [
        entry
        for entry in list_http_directory("https://data.pantherdb.org/ftp/pathway/current_release/")
        if entry.startswith("SequenceAssociationPathway")
    ]
    assert current == [name], f"PANTHER's current pathway release has {current}, but config.yaml pins {name}"
