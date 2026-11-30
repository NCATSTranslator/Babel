"""Tests for src/datahandlers/orphanet.py: the one place Babel's Orphanet CURIE form is decided."""

import pytest

from src.datahandlers.orphanet import is_orphanet_curie, normalize_orphanet_curie


@pytest.mark.unit
@pytest.mark.parametrize(
    "curie",
    [
        "orphanet:558",  # Babel's spelling before Biolink v4.4.5
        "Orphanet:558",  # MONDO and HP, and Text.opt_to_curie() of an orpha.net IRI
        "ORDO:558",  # DOID
        "ORDO:Orphanet_558",  # Biolink's own form, which must come back unchanged
    ],
)
def test_every_orphanet_spelling_becomes_biolinks(curie):
    """Every spelling should reach Biolink's ORDO:Orphanet_<n>, so the sources' Orphanet xrefs join the ingest's ids."""
    assert normalize_orphanet_curie(curie) == "ORDO:Orphanet_558"


@pytest.mark.unit
@pytest.mark.parametrize("curie", ["MONDO:0007947", "ORDO:", "no-colon"])
def test_other_curies_are_left_alone(curie):
    """A CURIE of another prefix, or one with no local id, is not an Orphanet term to rewrite."""
    assert normalize_orphanet_curie(curie) == curie


@pytest.mark.unit
def test_is_orphanet_curie_accepts_every_spelling_and_nothing_else():
    """EFO and CLO drop Orphanet xrefs with this; missing a spelling would let them back into the concords."""
    assert all(is_orphanet_curie(c) for c in ["Orphanet:558", "orphanet:558", "ORDO:Orphanet_558", "Orphanet_558"])
    assert not is_orphanet_curie("MONDO:0007947")
