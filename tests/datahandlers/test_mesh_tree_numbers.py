"""Unit tests for src/datahandlers/mesh/tree_numbers.py, the MeSH tree-number registry (#735)."""

import pytest

from src.categories import (
    ANATOMICAL_ENTITY,
    CELL,
    CELLULAR_COMPONENT,
    CHEMICAL_ENTITY,
    CHEMICAL_ROLE,
    COMPLEX_MOLECULAR_MIXTURE,
    DISEASE,
    ORGANISM_TAXON,
    PHENOTYPIC_FEATURE,
    POLYPEPTIDE,
    PROTEIN,
)
from src.datahandlers.mesh import tree_numbers
from src.datahandlers.mesh.tree_numbers import (
    EXCLUDE,
    DescriptorAssignment,
    PipelinePartition,
    TreeAssignment,
    ceded_trees,
    pipeline_spec,
    validate_partition,
    yielded_trees,
)
from src.util import get_config

PROTEIN_TREES = ["D12.776", "D05.500", "D05.875", "D08.811", "D08.622", "D08.244"]


def _range(letter, first, last):
    return [f"{letter}{i:02d}" for i in range(first, last + 1)]


# These are the arguments each write_mesh_ids() passed to mesh.write_ids() before the registry, written out
# literally. The registry must reproduce them, including meshmap's key order: write_ids() writes terms in the
# order the trees first reach them, and ids-file order is load-bearing for glom(). Two deliberate differences
# are noted where they occur: disease no longer claims the empty C13, and chemicals' six EXCLUDE keys moved.


@pytest.mark.unit
def test_chemicals_spec_matches_the_old_hand_written_arguments():
    """chemicals' spec should give the old types, ranks and SCR arguments, with meshmap keys in the order below.

    That order differs from the old code's in one place: the six protein EXCLUDE keys used to come before
    D12.125/D12.644 and now come after them. Neither can change ids-file order, because D01–D26 come first and
    already reach every term under those subtrees; the later keys only add types to terms already placed.
    """
    spec = pipeline_spec("chemicals")
    expected = {tree: CHEMICAL_ENTITY for tree in _range("D", 1, 26)}
    expected["D20"] = COMPLEX_MOLECULAR_MIXTURE
    expected["D12.125"] = POLYPEPTIDE
    expected["D12.644"] = POLYPEPTIDE
    expected.update({tree: EXCLUDE for tree in PROTEIN_TREES})
    assert spec.meshmap == expected
    assert list(spec.meshmap) == [*_range("D", 1, 26), "D12.125", "D12.644", *PROTEIN_TREES]
    assert spec.order == [EXCLUDE, POLYPEPTIDE, COMPLEX_MOLECULAR_MIXTURE, CHEMICAL_ENTITY]
    assert spec.extra_vocab == {"SCR_Chemical": CHEMICAL_ENTITY}
    assert sorted(spec.scr_exclude_trees) == sorted(PROTEIN_TREES)
    assert spec.scr_include_trees is None
    assert spec.pipeline == "chemicals"


@pytest.mark.unit
def test_protein_spec_matches_the_old_hand_written_arguments():
    """protein's spec should claim exactly its six D subtrees as PROTEIN, in the old order, and take only the
    SCR_Chemical records mapped to a descriptor in one of them."""
    spec = pipeline_spec("protein")
    assert list(spec.meshmap.items()) == [(tree, PROTEIN) for tree in PROTEIN_TREES]
    assert spec.order == [PROTEIN]
    assert spec.extra_vocab == {"SCR_Chemical": PROTEIN}
    assert spec.scr_include_trees == PROTEIN_TREES
    assert spec.scr_exclude_trees is None


@pytest.mark.unit
def test_anatomy_taxon_and_disease_specs_match_the_old_hand_written_arguments():
    """anatomy's, taxon's and disease's specs should reproduce the old meshmap (keys in order), type ranking and
    SCR arguments; none of the three cedes a tree, so none has an EXCLUDE rank."""
    anatomy = pipeline_spec("anatomy")
    expected = {tree: ANATOMICAL_ENTITY for tree in _range("A", 1, 20)}
    expected["A11"] = CELL
    expected["A11.284"] = CELLULAR_COMPONENT
    assert list(anatomy.meshmap.items()) == list(expected.items())
    assert anatomy.order == [CELLULAR_COMPONENT, CELL, ANATOMICAL_ENTITY]
    assert (anatomy.extra_vocab, anatomy.scr_include_trees, anatomy.scr_exclude_trees) == ({}, None, None)

    taxon = pipeline_spec("taxon")
    assert list(taxon.meshmap.items()) == [(tree, ORGANISM_TAXON) for tree in _range("B", 1, 5)]
    assert taxon.order == [ORGANISM_TAXON]
    assert taxon.extra_vocab == {"SCR_Organism": ORGANISM_TAXON}
    assert (taxon.scr_include_trees, taxon.scr_exclude_trees) == (None, None)

    disease = pipeline_spec("disease")
    # C13 is no longer claimed: it is empty in MeSH 2026, and the old code's claim on it wrote nothing.
    codes = ["C01", *_range("C", 4, 12), *_range("C", 14, 22), *_range("C", 24, 26)]
    assert list(disease.meshmap.items()) == [(c, DISEASE) for c in codes] + [("C23", PHENOTYPIC_FEATURE)]
    assert disease.order == [DISEASE, PHENOTYPIC_FEATURE]
    assert (disease.extra_vocab, disease.scr_include_trees, disease.scr_exclude_trees) == ({}, None, None)


@pytest.mark.unit
def test_chemicals_excludes_exactly_what_protein_owns():
    """The point of the registry: chemicals' EXCLUDE entries and SCR exclusions are derived from protein's
    section, so the two can't drift."""
    protein_owned = {a.tree for a in tree_numbers.MESH_PARTITION["protein"].trees}
    spec = pipeline_spec("chemicals")
    assert {tree for tree, t in spec.meshmap.items() if t == EXCLUDE} == protein_owned
    assert set(spec.scr_exclude_trees) == protein_owned
    for pipeline in ("anatomy", "chemical_role", "disease", "protein", "taxon"):
        assert ceded_trees(pipeline) == []


@pytest.mark.unit
def test_real_partition_is_valid_and_names_the_mesh_owning_pipelines():
    """The real registry should pass validate_partition(), and its pipelines should be exactly config.yaml's
    umls_mesh_owning_pipelines, since rule umls_mesh_ownership reads each one's ids/MESH by that name."""
    validate_partition()
    # Chemical role writes an ids/MESH but chooses its CUIs itself (chemical_role.write_umls_ids()).
    assert sorted(tree_numbers.MESH_PARTITION) == sorted(get_config()["umls_mesh_owning_pipelines"] + ["chemical_role"])


@pytest.mark.unit
def test_a_tree_owned_by_two_pipelines_is_rejected():
    """Two pipelines claiming the same tree should raise ValueError naming the tree, from validate_partition()
    and so from pipeline_spec(): ceded_trees() only excludes trees strictly inside another, so neither would
    give it up and its terms would go into both compendia."""
    partition = {
        "a": PipelinePartition(trees=(TreeAssignment("D12.776", PROTEIN),), order=(PROTEIN,)),
        "b": PipelinePartition(trees=(TreeAssignment("D12.776", CHEMICAL_ENTITY),), order=(CHEMICAL_ENTITY,)),
    }
    with pytest.raises(ValueError, match="D12.776"):
        validate_partition(partition)
    with pytest.raises(ValueError):
        pipeline_spec("a", partition)


@pytest.mark.unit
def test_a_tree_inside_another_pipelines_tree_is_excluded_from_it_but_a_sibling_is_not():
    """D12.776 lies inside D12, so the D12 owner excludes it. D120 merely shares a prefix with D12."""
    partition = {
        "outer": PipelinePartition(trees=(TreeAssignment("D12", CHEMICAL_ENTITY),), order=(CHEMICAL_ENTITY,)),
        "inner": PipelinePartition(
            trees=(TreeAssignment("D12.776", PROTEIN), TreeAssignment("D120", PROTEIN)), order=(PROTEIN,)
        ),
    }
    spec = pipeline_spec("outer", partition)
    assert spec.meshmap == {"D12": CHEMICAL_ENTITY, "D12.776": EXCLUDE}
    assert spec.order == [EXCLUDE, CHEMICAL_ENTITY]
    assert pipeline_spec("inner", partition).meshmap == {"D12.776": PROTEIN, "D120": PROTEIN}


@pytest.mark.unit
def test_a_pipeline_owning_a_tree_inside_one_it_cedes_is_rejected():
    """Three levels of nesting should raise ValueError. Chemicals owns D12 and D12.776.100, protein owns D12.776:
    chemicals would mark D12.776 EXCLUDE, which outranks its own POLYPEPTIDE for D12.776.100, and protein would
    cede D12.776.100 back, so those terms would be in neither ids/MESH."""
    partition = {
        "chemicals": PipelinePartition(
            trees=(TreeAssignment("D12", CHEMICAL_ENTITY), TreeAssignment("D12.776.100", POLYPEPTIDE)),
            order=(POLYPEPTIDE, CHEMICAL_ENTITY),
        ),
        "protein": PipelinePartition(trees=(TreeAssignment("D12.776", PROTEIN),), order=(PROTEIN,)),
    }
    with pytest.raises(ValueError, match="D12.776.100"):
        validate_partition(partition)
    with pytest.raises(ValueError):
        pipeline_spec("protein", partition)


@pytest.mark.unit
def test_unclaimed_empty_trees_are_claimed_by_no_pipeline():
    """Every tree in UNCLAIMED_EMPTY_TREES (C13 today) should be owned by no pipeline: the pipeline test only
    checks that they are still empty, which means nothing for a tree a pipeline has since claimed."""
    claimed = {a.tree for section in tree_numbers.MESH_PARTITION.values() for a in section.trees}
    assert "C13" in tree_numbers.UNCLAIMED_EMPTY_TREES
    assert not claimed & set(tree_numbers.UNCLAIMED_EMPTY_TREES)


@pytest.mark.unit
def test_empty_range_codes_do_not_expect_terms():
    """The pipeline stability test asserts every expect_terms tree is populated, so codes NLM has left empty
    must be marked."""
    expect = {a.tree: a.expect_terms for section in tree_numbers.MESH_PARTITION.values() for a in section.trees}
    assert not expect["D07"] and not expect["D24"]
    assert "C13" not in expect
    assert expect["D12.776"] and expect["A11.284"] and expect["C23"]


@pytest.mark.unit
@pytest.mark.parametrize("pipeline", ["anatomy", "chemical_role", "chemicals", "disease", "protein", "taxon"])
def test_write_pipeline_ids_hands_the_spec_to_write_ids(pipeline, monkeypatch):
    """Every write_mesh_ids() goes through mesh.write_pipeline_ids(), so it must pass each part of the spec
    to write_ids() under the right keyword, with the pipeline's own name and the caller's registry."""
    from src.datahandlers import mesh

    calls = []
    monkeypatch.setattr(mesh, "write_ids", lambda meshmap, outfile, **kwargs: calls.append((meshmap, outfile, kwargs)))

    mesh.write_pipeline_ids(pipeline, "out", "registry.tsv")

    spec = pipeline_spec(pipeline)
    assert calls == [
        (
            spec.meshmap,
            "out",
            {
                "order": spec.order,
                "extra_vocab": spec.extra_vocab,
                "scr_exclude_trees": spec.scr_exclude_trees,
                "scr_include_trees": spec.scr_include_trees,
                "descriptors": spec.descriptors,
                "excluded_descriptors": spec.excluded_descriptors,
                "pipeline": pipeline,
                "mesh_registry": "registry.tsv",
            },
        )
    ]


@pytest.mark.unit
def test_chemical_role_takes_d27_and_yields_every_other_pipelines_tree():
    """Chemical role owns D27 alone and marks every tree another pipeline owns EXCLUDE, so a D27 descriptor also
    filed under D01-D26 (High Fructose Corn Syrup) or a disease tree stays with that pipeline. It takes no SCRs."""
    spec = pipeline_spec("chemical_role")
    others = {
        a.tree
        for pipeline, section in tree_numbers.MESH_PARTITION.items()
        if pipeline != "chemical_role"
        for a in section.trees
    }
    assert {tree: t for tree, t in spec.meshmap.items() if t != EXCLUDE} == {"D27": CHEMICAL_ROLE}
    assert {tree for tree, t in spec.meshmap.items() if t == EXCLUDE} == others
    assert spec.order == [EXCLUDE, CHEMICAL_ROLE]
    assert (spec.extra_vocab, spec.scr_include_trees, spec.scr_exclude_trees) == ({}, None, None)


@pytest.mark.unit
def test_yielding_changes_nothing_for_the_other_pipelines():
    """Only the yielding pipeline's spec changes: no other pipeline's meshmap mentions D27, and none yields."""
    for pipeline in tree_numbers.MESH_PARTITION:
        if pipeline != "chemical_role":
            assert "D27" not in pipeline_spec(pipeline).meshmap
            assert yielded_trees(pipeline) == []


@pytest.mark.unit
def test_a_yielding_pipeline_inside_another_pipelines_tree_is_rejected():
    """A yield_shared pipeline owning a tree inside another's would yield every descriptor in it, so
    validate_partition() should refuse the layout rather than leave the tree selecting nothing."""
    partition = {
        "chemicals": PipelinePartition(trees=(TreeAssignment("D12", CHEMICAL_ENTITY),), order=(CHEMICAL_ENTITY,)),
        "role": PipelinePartition(
            trees=(TreeAssignment("D12.776", CHEMICAL_ROLE),), order=(CHEMICAL_ROLE,), yield_shared=True
        ),
    }
    with pytest.raises(ValueError, match="yields shared descriptors"):
        validate_partition(partition)


# DESCRIPTORS GIVEN BY NAME


@pytest.mark.unit
def test_named_descriptors_go_to_chemical_role_and_leave_every_other_pipeline():
    """The three roles MeSH files outside D27 should be chemical role's and excluded everywhere else, or chemicals would
    keep "Biomarkers" (D23) as well. Pinned, because each one is a curated decision."""
    named = {"MESH:D015415", "MESH:D000078622", "MESH:D019587"}  # Biomarkers, Nutrients, Dietary Supplements
    assert pipeline_spec("chemical_role").descriptors == dict.fromkeys(named, CHEMICAL_ROLE)
    assert pipeline_spec("chemical_role").excluded_descriptors == frozenset()
    for pipeline in tree_numbers.MESH_PARTITION:
        if pipeline != "chemical_role":
            spec = pipeline_spec(pipeline)
            assert (spec.descriptors, spec.excluded_descriptors) == ({}, named)


def _partition_naming(descriptor_type, other_descriptors=()):
    """A two-pipeline partition whose "role" section names MESH:D015415 with ``descriptor_type``."""
    named = DescriptorAssignment("MESH:D015415", descriptor_type, "Biomarkers")
    return {
        "chemicals": PipelinePartition(
            trees=(TreeAssignment("D23", CHEMICAL_ENTITY),), order=(CHEMICAL_ENTITY,), descriptors=other_descriptors
        ),
        "role": PipelinePartition(
            trees=(TreeAssignment("D27", CHEMICAL_ROLE),), order=(CHEMICAL_ROLE,), descriptors=(named,)
        ),
    }


@pytest.mark.unit
def test_a_descriptor_named_by_two_pipelines_is_rejected():
    """Each pipeline would write it and also be told to exclude it, so validate_partition() should refuse."""
    also = (DescriptorAssignment("MESH:D015415", CHEMICAL_ENTITY, "Biomarkers"),)
    with pytest.raises(ValueError, match="MESH:D015415 is given by name to both chemicals and role"):
        validate_partition(_partition_naming(CHEMICAL_ROLE, also))


@pytest.mark.unit
def test_a_named_descriptor_needs_a_type_its_pipeline_ranks():
    """write_ids() sorts a term's types by ``order``, so a type missing from it should be refused up front."""
    validate_partition(_partition_naming(CHEMICAL_ROLE))
    with pytest.raises(ValueError, match="not in its order"):
        validate_partition(_partition_naming(CHEMICAL_ENTITY))
