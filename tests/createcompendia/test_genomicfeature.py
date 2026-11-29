"""Tests for src/createcompendia/genomicfeature.py."""

import pytest

from src.categories import GENOMIC_ENTITY, REGULATORY_REGION, TRANSCRIPTION_FACTOR_BINDING_SITE
from src.createcompendia import genomicfeature
from src.util import get_config


class _FakeSubclassUberGraph:
    """Stand-in for src.ubergraph.UberGraph returning a fixed subclass closure (root included) per CURIE."""

    def __init__(self, closures):
        self._closures = closures

    def get_subclasses_of(self, iri):
        return [{"descendent": curie} for curie in self._closures.get(iri, [])]


@pytest.mark.unit
def test_most_specific_root_decides_the_type():
    """NCIT:C13662 "Androgen Response Element" is under both NCIT:C13734 "Regulatory Element" and NCIT:C13372
    "Response Element"; the more specific root should win, so it is a TranscriptionFactorBindingSite. Likewise
    NCIT:C13716 "Internal Ribosome Entry Site" takes its own root's placeholder GenomicEntity, not RegulatoryRegion.
    A non-NCIT descendant is never written."""
    closures = {
        "NCIT:C13734": ["NCIT:C13734", "NCIT:C13296", "NCIT:C13372", "NCIT:C13662", "NCIT:C13716", "SO:0000165"],
        "NCIT:C13372": ["NCIT:C13372", "NCIT:C13662"],
        "NCIT:C13716": ["NCIT:C13716"],
    }

    types = genomicfeature.ncit_genomic_feature_types(_FakeSubclassUberGraph(closures))

    assert types == {
        "NCIT:C13734": REGULATORY_REGION,
        "NCIT:C13296": REGULATORY_REGION,
        "NCIT:C13372": TRANSCRIPTION_FACTOR_BINDING_SITE,
        "NCIT:C13662": TRANSCRIPTION_FACTOR_BINDING_SITE,
        "NCIT:C13716": GENOMIC_ENTITY,
    }


@pytest.mark.unit
def test_config_outputs_match_the_types_written():
    """build_compendia() writes one file per GENOMIC_FEATURE_TYPES entry, and Snakemake expects exactly
    config.yaml's genomicfeature_outputs, so the two lists must agree."""
    expected = [f"{t.split(':')[-1]}.txt" for t in genomicfeature.GENOMIC_FEATURE_TYPES]
    assert get_config()["genomicfeature_outputs"] == expected
