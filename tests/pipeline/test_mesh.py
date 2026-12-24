"""MeSH-specific pipeline tests (issue #675).

The generic non-empty and mutual-exclusivity tests for all five MeSH compendia
(chemicals, protein, anatomy, disease/phenotype, taxon) are in
test_vocabulary_partitioning.py.  This file contains the MeSH-specific
targeted tests that have no generic equivalent.

All pipeline tests are skipped by default unless PyTest is run with `--pipeline`.  Run with:
    uv run pytest tests/pipeline/test_mesh.py --pipeline --no-cov -v
"""

from collections import Counter

import pytest

from src.createcompendia.chemicals import is_cas
from src.datahandlers.mesh import read_mesh_ids_with_ncbitaxon, read_mesh_registry
from src.datahandlers.mesh.tree_numbers import MESH_PARTITION, UNCLAIMED_EMPTY_TREES
from tests.pipeline.conftest import get_curies_from_ids_file

# Lower bounds on the registry numbers MeSH's preferred concepts carry, at roughly 70% of the counts in
# the MeSH 2026 XML (desc2026/supp2026): 68,780 txid, 48,610 CAS and 17,954 other (mostly UNII). Low
# enough to survive normal churn between releases, high enough that a registry.tsv the XML parse left
# (nearly) empty fails loudly.
MIN_TXID_REGISTRY_NUMBERS = 50_000
MIN_CAS_REGISTRY_NUMBERS = 35_000
MIN_UNII_REGISTRY_NUMBERS = 12_000


@pytest.fixture(scope="session")
def mesh_registry_pairs(mesh_registry):
    """(MeSH CURIE, registry number) pairs from registry.tsv, which the taxon and chemical pipelines build
    their MeSH -> NCBITaxon, CAS and UNII concords from."""
    return read_mesh_registry(mesh_registry)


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
def test_mesh_registry_links_taxa_to_ncbitaxon(mesh_registry_pairs):
    """The MeSH registry should yield txid registry numbers, which the NCBI_MESH taxon concord is made from.

    A registry that yields none silently empties the MeSH -> NCBITaxon concord. The known pair is MeSH
    "Gymnopus dryophilus", which cites txid206318 in the MeSH 2026 XML.
    """
    txids = [reg for _, reg in mesh_registry_pairs if reg.startswith("txid")]
    assert len(txids) >= MIN_TXID_REGISTRY_NUMBERS, (
        f"only {len(txids):,} txid registry numbers in the MeSH registry (of {len(mesh_registry_pairs):,} in all)"
    )
    assert ("MESH:C000672803", "txid206318") in set(mesh_registry_pairs)


@pytest.mark.pipeline
def test_mesh_registry_has_cas_and_unii_numbers(mesh_registry_pairs):
    """The MeSH registry should yield CAS and UNII registry numbers for the chemical MeSH concords.

    chemicals.get_mesh_relationships() sorts the same registry into CAS and UNII concords, so it fails the
    same way the taxon concord does. The known pair is "Water", whose registry number is its UNII.
    """
    kinds = Counter(
        "txid" if reg.startswith("txid") else "EC" if reg.startswith("EC") else "CAS" if is_cas(reg) else "UNII"
        for _, reg in mesh_registry_pairs
    )
    assert kinds["CAS"] >= MIN_CAS_REGISTRY_NUMBERS, f"only {kinds['CAS']:,} CAS registry numbers: {dict(kinds)}"
    assert kinds["UNII"] >= MIN_UNII_REGISTRY_NUMBERS, f"only {kinds['UNII']:,} UNII registry numbers: {dict(kinds)}"
    assert ("MESH:D014867", "059QF0KO0R") in set(mesh_registry_pairs)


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
