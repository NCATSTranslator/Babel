"""
Unit tests for src/createcompendia/drugchemical.py.

These exercise _validate_and_apply_manual_concords, which validates manual
concord pairs against the chemical compendia and normalises their CURIEs.
"""

import logging

import pytest

from src.createcompendia.drugchemical import _get_conflation_prefix_sort_order, _validate_and_apply_manual_concords

CONCORD_FILE = "input_data/manual_concords/drugchemical.tsv"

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
