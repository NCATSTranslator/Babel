"""Tests for src/createcompendia/genomicfeature.py."""

import pytest

from src.categories import EXON, GENE, GENOMIC_ENTITY, REGULATORY_REGION, TRANSCRIPTION_FACTOR_BINDING_SITE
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


@pytest.mark.unit
def test_build_compendia_writes_one_file_per_type_including_empty_ones(tmp_path, monkeypatch):
    """Each ids-file row becomes its own clique in its type's compendium, and every type in
    GENOMIC_FEATURE_TYPES gets a write_compendium() call even with no rows, since Snakemake expects
    every configured output. NCIT stays only through extra_prefixes, as none of these classes
    registers it."""
    calls = {}

    def fake_write_compendium(metadata_yamls, cliques, ofname, node_type, labels, extra_prefixes, icrdf_filename):
        calls[ofname] = (node_type, cliques, extra_prefixes)

    monkeypatch.setattr(genomicfeature, "write_compendium", fake_write_compendium)
    ids = tmp_path / "NCIT"
    ids.write_text(f"NCIT:C13231\t{EXON}\nNCIT:C13296\t{REGULATORY_REGION}\nNCIT:C13297\t{REGULATORY_REGION}\n")

    genomicfeature.build_compendia([str(ids)], [], "icRDF.tsv")

    assert list(calls) == get_config()["genomicfeature_outputs"]
    assert calls["Exon.txt"] == (EXON, {frozenset({"NCIT:C13231"})}, ["NCIT"])
    assert calls["RegulatoryRegion.txt"][1] == {frozenset({"NCIT:C13296"}), frozenset({"NCIT:C13297"})}
    assert calls["TranscriptionFactorBindingSite.txt"][1] == set()


@pytest.mark.unit
def test_build_compendia_refuses_a_type_it_does_not_write(tmp_path, monkeypatch):
    """An ids-file type with no configured output would otherwise be dropped without a word."""
    monkeypatch.setattr(genomicfeature, "write_compendium", lambda *args, **kwargs: None)
    ids = tmp_path / "NCIT"
    ids.write_text(f"NCIT:C13231\t{GENE}\n")
    with pytest.raises(ValueError, match="biolink:Gene"):
        genomicfeature.build_compendia([str(ids)], [], "icRDF.tsv")
