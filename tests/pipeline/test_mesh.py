"""MeSH-specific pipeline tests (issue #675).

The generic non-empty and mutual-exclusivity tests for all six MeSH-owning pipelines
(chemicals, protein, anatomy, disease/phenotype, taxon) are in
test_vocabulary_partitioning.py.  This file contains only the MeSH-specific
targeted tests that have no generic equivalent.

All pipeline tests are skipped by default unless PyTest is run with `--pipeline`.  Run with:
    uv run pytest tests/pipeline/test_mesh.py --pipeline --no-cov -v
"""

import pytest

from src.datahandlers.mesh import read_mesh_ids_with_ncbitaxon
from src.datahandlers.mesh.tree_numbers import MESH_PARTITION, NUCLEIC_ACID_SCRS, UNCLAIMED_EMPTY_TREES
from tests.pipeline.conftest import get_curies_from_ids_file

# The SCR_Chemical records mapped to both a protein tree and D13.444 Nucleic Acids that are not nucleic acids, so they
# stay with protein: proteins, peptides, complexes and mixtures, judged from each record's MeSH name, note and entry
# terms like the ones in NUCLEIC_ACID_SCRS.
REVIEWED_NOT_NUCLEIC_ACIDS = {
    "MESH:C000705227": "miPEP165a peptide, Arabidopsis",
    "MESH:C000722680": "mipep858a peptide, Arabidopsis",
    "MESH:C025207": "eIF-2 Met-tRNA(f)(met) GDPCP",
    "MESH:C029194": "asparaginyl-tRNA synthetase",
    "MESH:C049779": "RNA-biotin-avidin-adduct",
    "MESH:C054231": "RNA-proteolipid complex",
    "MESH:C063089": "Copia protein, Drosophila",
    "MESH:C069633": "TnsB protein, E coli",
    "MESH:C074138": "zfpA protein, Pisum sativum",
    "MESH:C074940": "TnsC protein, E coli",
    "MESH:C075413": "COXIII protein, Oryza sativa",
    "MESH:C087356": "transcription factor TFIIIR, Bombyx mori",
    "MESH:C098908": "TnsA protein, E coli",
    "MESH:C099786": "LtrB protein, Lactococcus lactis",
    "MESH:C108868": "hupfer protein, Beauveria bassiana",
    "MESH:C492050": "Ssa2 protein, mouse",
    "MESH:C492051": "Ro60 autoantigen, Xenopus",
    "MESH:C492052": "rop-1 protein, C elegans",
    "MESH:C574727": "CL-1222",
    "MESH:C588266": "COLCA1 protein, human",
}


@pytest.mark.pipeline
def test_chemicals_excludes_protein_and_macromolecule_descriptor_trees(mesh_pipeline_outputs, excluded_mesh_tree_terms):
    """Chemicals must not contain D05 protein subtrees, D08 protein subtrees, or D12.776.

    Excluded from chemicals (→ protein compendium):
    - D05.500 Multiprotein Complexes, D05.875 Protein Aggregates
    - D08.811 Enzymes, D08.622 Enzyme Precursors, D08.244 Cytochromes
    - D12.776 Proteins

    Included in chemicals (NOT excluded):
    - D08.211 Coenzymes (e.g. NAD, Coenzyme A) — non-protein small molecules
    - D05.374 Micelles, D05.750 Polymers, D05.937 Smart Materials — included as
      CHEMICAL_ENTITY for now (TODO: assign a more specific Biolink type)

    The mutual-exclusivity test in test_vocabulary_partitioning.py only checks pairwise
    overlap between compendia; this test checks exclusion against the full tree.
    """
    chem_ids = get_curies_from_ids_file(mesh_pipeline_outputs["chemicals"])
    overlap = chem_ids & excluded_mesh_tree_terms
    assert len(overlap) == 0, (
        f"Found {len(overlap)} D05/D08/D12.776 descriptor terms in chemicals output: {sorted(overlap)[:10]}"
    )


@pytest.mark.pipeline
def test_every_mesh_record_with_an_ncbitaxon_registry_number_is_taxon_only(mesh_pipeline_outputs, mesh_registry):
    """Every MeSH record NLM gives an NCBI Taxon registry number ("txid...") should be in the taxon ids/MESH and
    in no other pipeline's (#1240). Another pipeline claiming one would put its MeSH ID in two compendia, the
    second time through the NCBI_MESH concord into an NCBITaxon-led clique. Against MeSH 2026 there were 8 such
    SCR_Chemical virus records, e.g. MESH:C000626778 "maize chlorotic mottle virus"."""
    with_ncbitaxon = read_mesh_ids_with_ncbitaxon(mesh_registry)
    assert with_ncbitaxon, "No MeSH records with an NCBI Taxon registry number; has the registry format changed?"
    missing_from_taxon = with_ncbitaxon - get_curies_from_ids_file(mesh_pipeline_outputs["taxon"])
    assert not missing_from_taxon, f"{len(missing_from_taxon)} not in taxon: {sorted(missing_from_taxon)[:10]}"
    for pipeline, ids_file in mesh_pipeline_outputs.items():
        if pipeline != "taxon":
            claimed = with_ncbitaxon & get_curies_from_ids_file(ids_file)
            assert not claimed, f"{pipeline} claims {len(claimed)}: {sorted(claimed)[:10]}"


@pytest.mark.pipeline
def test_every_mesh_tree_the_registry_depends_on_is_populated(mesh_tree_terms):
    """Every tree src/datahandlers/mesh/tree_numbers.py marks expect_terms should hold at least one term in the
    real download. If NLM renames or empties a branch a pipeline depends on (say D12.776 Proteins), this fails
    rather than that pipeline's ids/MESH silently shrinking. Codes that are empty today (D07, D24 and others) are
    marked expect_terms=False and not checked."""
    empty = sorted(
        {
            (pipeline, assignment.tree)
            for pipeline, section in MESH_PARTITION.items()
            for assignment in section.trees
            if assignment.expect_terms and not mesh_tree_terms[assignment.tree]
        }
    )
    assert not empty, f"MeSH trees the registry expects to hold terms are empty: {empty}"


@pytest.mark.pipeline
def test_every_mesh_tree_left_unclaimed_for_being_empty_is_still_empty(mesh_tree_terms):
    """Each tree in UNCLAIMED_EMPTY_TREES (C13 today) should still hold no terms. No pipeline claims these trees,
    so a descriptor NLM files under one would otherwise drop out of every compendium unnoticed; this fails
    instead, and the tree should be given to the pipeline that ought to own it."""
    populated = {tree: len(mesh_tree_terms[tree]) for tree in UNCLAIMED_EMPTY_TREES if mesh_tree_terms[tree]}
    assert not populated, f"MeSH trees no pipeline claims now hold terms (tree: count): {populated}"


@pytest.mark.pipeline
def test_chemical_role_takes_d27_descriptors_no_other_pipeline_has(mesh_pipeline_outputs, mesh_tree_terms):
    """Chemical role's ids/MESH should be D27 descriptors only, and none that another pipeline's ids/MESH has:
    D000928 "Antidepressive Agents" (D27 only) is a role, while D005938 "Glucocorticoids" (D06 and D27) stays a
    chemical. test_vocabulary_partitioning checks the pairwise overlaps; this checks the tree and the examples."""
    role_ids = get_curies_from_ids_file(mesh_pipeline_outputs["chemical_role"])
    assert role_ids <= mesh_tree_terms["D27"]
    assert "MESH:D000928" in role_ids
    assert "MESH:D005938" not in role_ids
    assert "MESH:D005938" in get_curies_from_ids_file(mesh_pipeline_outputs["chemicals"])


@pytest.mark.pipeline
def test_every_scr_mapped_to_both_a_protein_and_a_nucleic_acid_has_been_judged(mesh_scrs_on_both_sides):
    """The SCR_Chemical records MeSH maps to both a protein tree and D13.444 Nucleic Acids should be exactly the ones
    in NUCLEIC_ACID_SCRS and REVIEWED_NOT_NUCLEIC_ACIDS, under the same names (#567). A new record needs adding to one
    of them; a missing or renamed one needs judging again, since NLM has changed what it is or what it is mapped to."""
    judged = NUCLEIC_ACID_SCRS | REVIEWED_NOT_NUCLEIC_ACIDS
    assert not NUCLEIC_ACID_SCRS.keys() & REVIEWED_NOT_NUCLEIC_ACIDS.keys()
    unjudged = {scr: name for scr, name in mesh_scrs_on_both_sides.items() if scr not in judged}
    assert not unjudged, f"Add each to NUCLEIC_ACID_SCRS or REVIEWED_NOT_NUCLEIC_ACIDS: {unjudged}"
    changed = {scr: (name, mesh_scrs_on_both_sides.get(scr)) for scr, name in judged.items()}
    changed = {scr: names for scr, names in changed.items() if names[0] != names[1]}
    assert not changed, f"Renamed, remapped or deleted by NLM (listed name, current name): {changed}"


@pytest.mark.pipeline
def test_nucleic_acid_scrs_are_chemicals_and_not_protein(mesh_pipeline_outputs):
    """Every record in NUCLEIC_ACID_SCRS should be in chemicals' ids/MESH and in no other pipeline's, and every one in
    REVIEWED_NOT_NUCLEIC_ACIDS in protein's."""
    ids = {pipeline: get_curies_from_ids_file(ids_file) for pipeline, ids_file in mesh_pipeline_outputs.items()}
    listed = set(NUCLEIC_ACID_SCRS)
    assert {pipeline: len(listed & claimed) for pipeline, claimed in ids.items() if listed & claimed} == {
        "chemicals": len(listed)
    }
    assert set(REVIEWED_NOT_NUCLEIC_ACIDS) <= ids["protein"]
