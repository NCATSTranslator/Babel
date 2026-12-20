"""
Unit tests for src/createcompendia/drugchemical.py.

These exercise _validate_and_apply_manual_concords, which validates manual
concord pairs against the chemical compendia and normalises their CURIEs, and
ConflationExclusionRecorder, which records every dropped subject/object pair to a
gzipped TSV so a missing cross-reference can be diagnosed from a past run. They also
check the checked-in manual concord file itself.
"""

import csv
import gzip
import logging
import re

import pytest

from src.createcompendia.drugchemical import (
    ConflationExclusionRecorder,
    _get_conflation_prefix_sort_order,
    _validate_and_apply_manual_concords,
)
from src.util import curie_format_problem

CONCORD_FILE = "input_data/manual_concords/drugchemical.tsv"
# What drugchemical.tsv's url column may cite, separated by "||": a GitHub issue, or a report in Translator's
# private Feedback tracker by number, optionally naming one comment.
GITHUB_ISSUE_URL = re.compile(r"https://github\.com/[\w.-]+/[\w.-]+/issues/\d+")
FEEDBACK_REPORT = re.compile(r"Translator Feedback report \d+( \(comment \d+\))?")

# A small preferred-CURIE map: each CURIE maps to its clique leader.
PREFERRED = {
    "CHEMBL:123": "CHEMBL:123",
    "DRUGBANK:DB001": "CHEMBL:123",  # alias → same leader as CHEMBL:123
    "CHEBI:456": "CHEBI:456",
}


@pytest.mark.unit
def test_valid_pair_is_normalised_and_appended():
    """A pair where both CURIEs are in the compendia is normalised and appended to pairs."""
    pairs: list[tuple[str, str]] = []
    skipped, applied_curies = _validate_and_apply_manual_concords(
        [("DRUGBANK:DB001", "CHEBI:456")], PREFERRED, pairs, CONCORD_FILE
    )
    assert skipped == 0
    assert pairs == [("CHEMBL:123", "CHEBI:456")]
    assert applied_curies == {"CHEMBL:123", "CHEBI:456"}


@pytest.mark.unit
def test_missing_subject_is_skipped_with_warning(caplog):
    """A pair whose subject is absent from the compendia is skipped; the subject CURIE appears in the warning."""
    pairs: list[tuple[str, str]] = []
    with caplog.at_level(logging.WARNING, logger="src.createcompendia.drugchemical"):
        skipped, _ = _validate_and_apply_manual_concords([("MISSING:001", "CHEBI:456")], PREFERRED, pairs, CONCORD_FILE)
    assert skipped == 1
    assert pairs == []
    assert "MISSING:001" in caplog.text
    assert CONCORD_FILE in caplog.text


@pytest.mark.unit
def test_missing_object_is_skipped_with_warning(caplog):
    """A pair whose object is absent from the compendia is skipped; the object CURIE appears in the warning."""
    pairs: list[tuple[str, str]] = []
    with caplog.at_level(logging.WARNING, logger="src.createcompendia.drugchemical"):
        skipped, _ = _validate_and_apply_manual_concords(
            [("CHEMBL:123", "MISSING:002")], PREFERRED, pairs, CONCORD_FILE
        )
    assert skipped == 1
    assert pairs == []
    assert "MISSING:002" in caplog.text
    assert CONCORD_FILE in caplog.text


@pytest.mark.unit
def test_both_missing_warns_for_each_and_counts_once(caplog):
    """When both CURIEs in a pair are absent, a warning is emitted for each but the pair is counted as one skip."""
    pairs: list[tuple[str, str]] = []
    with caplog.at_level(logging.WARNING, logger="src.createcompendia.drugchemical"):
        skipped, _ = _validate_and_apply_manual_concords(
            [("MISSING:001", "MISSING:002")], PREFERRED, pairs, CONCORD_FILE
        )
    assert skipped == 1
    assert pairs == []
    assert "MISSING:001" in caplog.text
    assert "MISSING:002" in caplog.text


@pytest.mark.unit
def test_mixed_pairs_counts_correctly(caplog):
    """Skipped pairs do not prevent valid pairs from being appended; counts are independent."""
    pairs: list[tuple[str, str]] = []
    concords = [
        ("CHEMBL:123", "CHEBI:456"),  # valid
        ("MISSING:001", "CHEBI:456"),  # bad subject
        ("CHEMBL:123", "MISSING:002"),  # bad object
    ]
    with caplog.at_level(logging.WARNING, logger="src.createcompendia.drugchemical"):
        skipped, _ = _validate_and_apply_manual_concords(concords, PREFERRED, pairs, CONCORD_FILE)
    assert skipped == 2
    assert pairs == [("CHEMBL:123", "CHEBI:456")]


@pytest.mark.unit
def test_aliases_normalizing_to_same_curie_are_skipped(caplog):
    """A pair whose two CURIEs both map to the same preferred CURIE is skipped as a self-pair."""
    pairs: list[tuple[str, str]] = []
    # CHEMBL:123 and DRUGBANK:DB001 both map to CHEMBL:123 in PREFERRED.
    with caplog.at_level(logging.WARNING, logger="src.createcompendia.drugchemical"):
        skipped, applied_curies = _validate_and_apply_manual_concords(
            [("CHEMBL:123", "DRUGBANK:DB001")], PREFERRED, pairs, CONCORD_FILE
        )
    assert skipped == 1
    assert pairs == []
    assert applied_curies == set()
    assert "CHEMBL:123" in caplog.text


def _read_exclusions(path):
    """Read a gzipped exclusion-report TSV back into a list of dict rows."""
    with gzip.open(path, "rt", newline="") as inf:
        return list(csv.DictReader(inf, dialect=csv.excel_tab))


@pytest.mark.unit
def test_exclusion_recorder_writes_header_rows_and_counts(tmp_path):
    """The recorder writes a header, one row per dropped pair, and tracks per-(source, reason) counts."""
    outfile = tmp_path / "excluded_pairs.tsv.gz"
    with ConflationExclusionRecorder(outfile) as recorder:
        recorder.record(source="RXNORM", reason="rxcui_not_in_any_clique", subject="RXCUI:1", obj="RXCUI:2")
        recorder.record(source="RXNORM", reason="rxcui_not_in_any_clique", subject="RXCUI:3", obj="RXCUI:4")
        recorder.record(
            source="PUBCHEM_RXNORM",
            reason="non_chemical_type",
            subject="CHEBI:5",
            obj="PUBCHEM.COMPOUND:6",
            subject_type="biolink:Gene",
            detail="subject type is not a biolink:ChemicalEntity descendant",
        )
        assert recorder.total() == 3

    rows = _read_exclusions(outfile)
    assert len(rows) == 3
    assert set(rows[0].keys()) == set(ConflationExclusionRecorder.COLUMNS)
    assert rows[0]["source"] == "RXNORM"
    assert rows[0]["subject"] == "RXCUI:1"
    assert rows[2]["subject_type"] == "biolink:Gene"
    assert rows[2]["object"] == "PUBCHEM.COMPOUND:6"
    assert recorder.counts[("RXNORM", "rxcui_not_in_any_clique")] == 2
    assert recorder.counts[("PUBCHEM_RXNORM", "non_chemical_type")] == 1


@pytest.mark.unit
def test_validate_records_missing_curie_exclusion(tmp_path):
    """When a manual concord CURIE is absent from the compendia, a row is recorded with the missing CURIE."""
    outfile = tmp_path / "excluded_pairs.tsv.gz"
    pairs: list[tuple[str, str]] = []
    with ConflationExclusionRecorder(outfile) as recorder:
        _validate_and_apply_manual_concords([("MISSING:001", "CHEBI:456")], PREFERRED, pairs, CONCORD_FILE, recorder)
    rows = _read_exclusions(outfile)
    assert len(rows) == 1
    assert rows[0]["reason"] == "manual_concord_not_in_compendium"
    assert "MISSING:001" in rows[0]["detail"]


@pytest.mark.unit
def test_validate_records_self_pair_exclusion(tmp_path):
    """A manual concord whose CURIEs collapse to the same leader is recorded as a self-pair."""
    outfile = tmp_path / "excluded_pairs.tsv.gz"
    pairs: list[tuple[str, str]] = []
    with ConflationExclusionRecorder(outfile) as recorder:
        # CHEMBL:123 and DRUGBANK:DB001 both normalize to CHEMBL:123.
        _validate_and_apply_manual_concords(
            [("CHEMBL:123", "DRUGBANK:DB001")], PREFERRED, pairs, CONCORD_FILE, recorder
        )
    rows = _read_exclusions(outfile)
    assert len(rows) == 1
    assert rows[0]["reason"] == "manual_concord_self_pair"
    assert rows[0]["subject"] == "CHEMBL:123"


class FakeToolkit:
    """Returns the same element from every get_element() call, as a bmt Toolkit does."""

    def __init__(self, id_prefixes):
        self.element = {"id_prefixes": id_prefixes}

    def get_element(self, name):
        assert name == "biolink:ChemicalEntity"
        return self.element


@pytest.mark.unit
def test_conflation_prefix_sort_order_puts_rxcui_last():
    """The Biolink Model's order is kept, with RXCUI after every prefix it lists."""
    assert _get_conflation_prefix_sort_order(FakeToolkit(["CHEBI", "UNII"])) == {"CHEBI": 0, "UNII": 1, "RXCUI": 2}


@pytest.mark.unit
def test_conflation_prefix_sort_order_leaves_the_toolkit_unchanged():
    """get_biolink_model_toolkit() gives every caller in the process one Toolkit, so adding RXCUI to its list would
    make the Biolink Model appear to register RXCUI for ChemicalEntity in whatever ran next."""
    toolkit = FakeToolkit(["CHEBI", "UNII"])
    _get_conflation_prefix_sort_order(toolkit)
    assert toolkit.get_element("biolink:ChemicalEntity")["id_prefixes"] == ["CHEBI", "UNII"]


@pytest.mark.unit
def test_conflation_prefix_sort_order_requires_prefixes():
    with pytest.raises(RuntimeError, match="ChemicalEntity prefix order"):
        _get_conflation_prefix_sort_order(FakeToolkit([]))


# THE CHECKED-IN MANUAL CONCORD FILE


@pytest.mark.unit
def test_every_manual_concord_row_is_well_formed_and_cites_where_it_was_reported():
    """Every row of the checked-in file should have exactly the five header columns, two well-formed
    CURIEs, and in its url column only GitHub issue URLs or Translator Feedback report numbers.

    The citation is what says why the row exists and when it can be removed, and build_conflation()
    reads only subject and object, so it would accept a row without one. A Feedback report is cited by
    number because its tracker is private (input_data/manual_concords/README.md). A short or over-long
    row (a stray tab in the notes) is what csv.DictReader reports as a None value or a None key.
    """
    with open(CONCORD_FILE) as f:
        rows = list(csv.DictReader(f, dialect=csv.excel_tab))
    assert rows, f"{CONCORD_FILE} has no rows"
    for line_number, row in enumerate(rows, start=2):
        where = f"{CONCORD_FILE} line {line_number}: {row}"
        assert list(row) == ["subject", "predicate", "object", "notes", "url"], where
        assert None not in row.values(), where
        for curie in (row["subject"], row["object"]):
            assert curie_format_problem(curie) is None, where
        assert row["predicate"].startswith("skos:"), where
        urls = row["url"].split("||")
        assert all(GITHUB_ISSUE_URL.fullmatch(url) or FEEDBACK_REPORT.fullmatch(url) for url in urls), where
