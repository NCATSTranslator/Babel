"""Unit tests for src/createcompendia/lifestage.py, the life-stage pipeline."""

import pytest

from src.categories import LIFE_STAGE
from src.createcompendia import lifestage
from src.prefixes import FBDV, HSAPDV, MESH, MMUSDV, UBERON, UMLS, WBLS, ZFS
from src.util import get_config
from tests.conftest import assert_taxa_file_valid

# CONFIGURATION


@pytest.mark.unit
def test_config_ids_are_exactly_the_sources_lifestage_writes():
    """config.yaml's lifestage_ids should be the UberGraph ontologies, ZFS, MESH and UMLS: each needs a rule that
    writes it, and a source left out of the list would be built but never glommed."""
    expected = {*lifestage.UBERGRAPH_STAGE_ROOTS, ZFS, MESH, UMLS}
    assert set(get_config()["lifestage_ids"]) == expected


@pytest.mark.unit
def test_every_species_ontology_has_a_taxon_and_uberon_has_none():
    """The five species-specific ontologies should each map to one NCBITaxon; UBERON's stages are pan-species."""
    assert set(lifestage.SPECIES_TAXA) == {HSAPDV, MMUSDV, ZFS, FBDV, WBLS}
    assert UBERON not in lifestage.SPECIES_TAXA
    assert all(taxon.startswith("NCBITaxon:") for taxon in lifestage.SPECIES_TAXA.values())


@pytest.mark.unit
def test_every_placeholder_stage_belongs_to_an_ontology_lifestage_reads():
    """Each excluded placeholder should be from an ontology this pipeline walks, or the exclusion is dead code."""
    read = {*lifestage.UBERGRAPH_STAGE_ROOTS, ZFS}
    assert all(curie.split(":")[0] in read for curie in lifestage.PLACEHOLDER_STAGES)


# TAXA FILES


@pytest.mark.unit
def test_write_taxa_gives_every_identifier_its_ontologys_species(tmp_path):
    """Each row of a species ontology's ids file should get that ontology's NCBITaxon, in ids-file order."""
    ids = tmp_path / "ids"
    ids.write_text(f"HsapDv:0000258\t{LIFE_STAGE}\nHsapDv:0000226\t{LIFE_STAGE}\n")
    taxa = tmp_path / "taxa"
    lifestage.write_taxa(HSAPDV, str(ids), str(taxa))
    rows = assert_taxa_file_valid(str(taxa))
    assert rows == [["HsapDv:0000258", "NCBITaxon:9606"], ["HsapDv:0000226", "NCBITaxon:9606"]]


@pytest.mark.unit
def test_write_taxa_rejects_an_identifier_of_another_prefix(tmp_path):
    """An identifier from another ontology in the ids file should raise rather than be given the wrong species."""
    ids = tmp_path / "ids"
    ids.write_text(f"MmusDv:0000110\t{LIFE_STAGE}\n")
    with pytest.raises(ValueError, match="not a HsapDv identifier"):
        lifestage.write_taxa(HSAPDV, str(ids), str(tmp_path / "taxa"))


@pytest.mark.unit
def test_write_taxa_refuses_uberon_and_empty_ids_files(tmp_path):
    """UBERON's stages have no single species, and an empty ids file means the walk found nothing: both raise."""
    ids = tmp_path / "ids"
    ids.write_text("")
    with pytest.raises(ValueError, match="not species-specific"):
        lifestage.write_taxa(UBERON, str(ids), str(tmp_path / "taxa"))
    with pytest.raises(ValueError, match="is empty"):
        lifestage.write_taxa(WBLS, str(ids), str(tmp_path / "taxa"))


# UBERGRAPH IDS


@pytest.mark.unit
def test_write_ubergraph_ids_rejects_an_ontology_not_read_from_ubergraph(tmp_path):
    """ZFS is read from zfs.owl, so asking UberGraph for it should raise before any query is sent."""
    with pytest.raises(ValueError, match="not read from UberGraph"):
        lifestage.write_ubergraph_ids(ZFS, str(tmp_path / "ids"))
