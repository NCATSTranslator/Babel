"""Unit tests for src/datahandlers/mesh/tree_numbers.py, the MeSH tree-number registry (#735)."""

import pytest

from src.categories import (
    ANATOMICAL_ENTITY,
    CELL,
    CELLULAR_COMPONENT,
    CHEMICAL_ENTITY,
    COMPLEX_MOLECULAR_MIXTURE,
    DISEASE,
    FOOD,
    ORGANISM_TAXON,
    PHENOTYPIC_FEATURE,
    POLYPEPTIDE,
    PROTEIN,
)
from src.datahandlers.mesh import tree_numbers
from src.datahandlers.mesh.tree_numbers import (
    EXCLUDE,
    PipelinePartition,
    TreeAssignment,
    ceded_trees,
    pipeline_spec,
    validate_partition,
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
    for pipeline in ("anatomy", "disease", "protein", "taxon"):
        assert ceded_trees(pipeline) == []


@pytest.mark.unit
def test_real_partition_is_valid_and_names_the_mesh_owning_pipelines():
    """The real registry should pass validate_partition(), and its pipelines should be exactly config.yaml's
    umls_mesh_owning_pipelines, since rule umls_mesh_ownership reads each one's ids/MESH by that name."""
    validate_partition()
    assert sorted(tree_numbers.MESH_PARTITION) == sorted(get_config()["umls_mesh_owning_pipelines"])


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
@pytest.mark.parametrize("pipeline", ["anatomy", "chemicals", "disease", "protein", "taxon", "food"])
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
                "pipeline": pipeline,
                "mesh_registry": "registry.tsv",
                "ceded_to": spec.ceded_to,
            },
        )
    ]


# FOOD: J02, carve-outs, and the descriptors every other pipeline cedes to it


@pytest.mark.unit
def test_food_spec_takes_j02_less_its_carve_outs():
    """Food's spec should type J02 Food and mark each carve-out EXCLUDE, ranked first; it cedes nothing itself."""
    spec = pipeline_spec("food")
    assert spec.meshmap["J02"] == FOOD
    carve_outs = {tree for tree, t in spec.meshmap.items() if t == EXCLUDE}
    assert {"J02.500.428", "J02.500.681", "J02.500.514", "J02.750"} <= carve_outs
    assert spec.order == [EXCLUDE, FOOD]
    assert spec.ceded_to == ()


@pytest.mark.unit
@pytest.mark.parametrize("pipeline", ["anatomy", "chemicals", "disease", "protein", "taxon"])
def test_every_other_pipeline_cedes_what_food_selects(pipeline):
    """Every other pipeline should be handed food's own meshmap (J02 and its carve-outs) to exclude, so a
    descriptor MeSH also files in J02 is written only by food, and a carved-out one stays with its other owner."""
    food = pipeline_spec("food")
    ((ceded_meshmap, ceded_order),) = pipeline_spec(pipeline).ceded_to
    assert ceded_meshmap == food.meshmap
    assert ceded_order == [EXCLUDE, FOOD]


@pytest.mark.unit
def test_validate_partition_rejects_a_carve_out_outside_the_pipelines_trees():
    """An excluded tree that isn't inside the pipeline's own trees would exclude nothing it selects, so it is a
    typo or a stale entry and should be refused."""
    partition = {
        "food": PipelinePartition(
            trees=(TreeAssignment("J02", FOOD),), order=(FOOD,), excluded_trees=(TreeAssignment("D12.776", EXCLUDE),)
        )
    }
    with pytest.raises(ValueError, match="not inside one of its trees"):
        validate_partition(partition)
