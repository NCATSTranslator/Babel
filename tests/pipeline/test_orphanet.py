"""Pipeline tests for the Orphanet data handler, over the full nomenclature pack.

Checks the findings in docs/sources/Orphanet/README.md that decide what the parser writes: only
codes with an active Totalstatus reach the labels file, and the code Orphanet says to use in place
of a deprecated one is among them. Run with:
    uv run pytest tests/pipeline/test_orphanet.py --pipeline --no-cov -v
"""

import re
import xml.etree.ElementTree as ET
from zipfile import ZipFile

import pytest

from src.datahandlers.orphanet import ACTIVE_STATUSES, find_nomenclature_xml, read_statuses
from tests.conftest import assert_labels_file_valid, assert_synonyms_file_valid

# The all-capitals markers Orphanet puts in front of the names of inactive codes.
INACTIVE_NAME_MARKER = re.compile(r"^(OBSOLETE|NON RARE IN EUROPE):")

# Babel's CURIE for an OrphaCode (docs/sources/Orphanet/README.md), spelled out here rather than taken from the
# handler's normalize_orphanet_curie(), so the test checks the handler's output against the file.
CURIE_FORMAT = "ORDO:Orphanet_{}"


@pytest.fixture(scope="module")
def nomenclature_records(orphanet_pipeline_outputs):
    """Each Disorder of the pack's XML as (CURIE, Totalstatus, [(association type, target CURIE)]).

    Read straight from the XML, not through the handler's parser, so the test compares the handler's
    output against the file rather than against itself.
    """
    with ZipFile(orphanet_pipeline_outputs["pack"]) as pack:
        root = ET.fromstring(pack.read(find_nomenclature_xml(pack.namelist())))
    records = []
    for disorder in root.find("DisorderList").findall("Disorder"):
        associations = [
            (
                a.findtext("DisorderDisorderAssociationType/Name"),
                CURIE_FORMAT.format(a.findtext("TargetDisorder/OrphaCode")),
            )
            for a in disorder.findall("DisorderDisorderAssociationList/DisorderDisorderAssociation")
            if a.find("RootDisorder") is not None and a.find("RootDisorder").get("cycle")
        ]
        records.append(
            (CURIE_FORMAT.format(disorder.findtext("OrphaCode")), disorder.findtext("Totalstatus"), associations)
        )
    return records


@pytest.mark.pipeline
def test_orphanet_labels_hold_exactly_the_active_codes(orphanet_pipeline_outputs, nomenclature_records):
    """The labels file, from which ids/Orphanet is made, should hold every active code and nothing else."""
    labels = dict(assert_labels_file_valid(orphanet_pipeline_outputs["labels"]))
    active = {curie for curie, status, _ in nomenclature_records if status in ACTIVE_STATUSES}
    assert set(labels) == active
    marked = {curie: name for curie, name in labels.items() if INACTIVE_NAME_MARKER.match(name)}
    assert not marked, f"labels carrying an inactive code's marker: {sorted(marked.items())[:10]}"


@pytest.mark.pipeline
def test_orphanet_synonyms_are_of_active_codes(orphanet_pipeline_outputs):
    """Every synonym row should belong to a code in the labels file."""
    labels = dict(assert_labels_file_valid(orphanet_pipeline_outputs["labels"]))
    synonyms = assert_synonyms_file_valid(orphanet_pipeline_outputs["synonyms"])
    assert {curie for curie, _, _ in synonyms} == set(labels)


@pytest.mark.pipeline
def test_orphanet_replacements_of_deprecated_codes_are_ingested(orphanet_pipeline_outputs, nomenclature_records):
    """Each deprecated code was "Moved to" the code to use instead, which should be in the labels file.

    Skipping deprecated codes is safe because their replacements are kept; if a release ever moved a
    code to another inactive one, that would no longer hold.
    """
    labels = dict(assert_labels_file_valid(orphanet_pipeline_outputs["labels"]))
    moved_to = {
        curie: [target for kind, target in associations if kind == "Moved to"]
        for curie, status, associations in nomenclature_records
        if status == "Inactive: Deprecated"
    }
    not_one = {curie: targets for curie, targets in moved_to.items() if len(targets) != 1}
    assert not not_one, f"deprecated codes not Moved to exactly one other code: {sorted(not_one.items())[:10]}"
    missing = [(curie, targets[0]) for curie, targets in moved_to.items() if targets[0] not in labels]
    assert not missing, f"deprecated codes moved to a code that isn't ingested: {missing[:10]}"


@pytest.mark.pipeline
def test_orphanet_statuses_hold_every_code(orphanet_pipeline_outputs, nomenclature_records):
    """The statuses file, which the MONDO_Orphanet concord picks retired codes by, should hold every code."""
    statuses = read_statuses(orphanet_pipeline_outputs["statuses"])
    assert statuses == {curie: status for curie, status, _ in nomenclature_records}
