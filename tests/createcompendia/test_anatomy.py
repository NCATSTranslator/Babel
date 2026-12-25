"""Tests for src/createcompendia/anatomy.py."""

import pytest

import src.datahandlers.obo as obo
from src.categories import ANATOMICAL_ENTITY, CELL, CELLULAR_COMPONENT, GROSS_ANATOMICAL_STRUCTURE
from src.createcompendia import anatomy
from src.createcompendia.anatomy import (
    biolink_types_registering,
    build_wikidata_cell_relationships,
    check_po_curies_are_kept,
    classify_anatomy_clique,
    fetch_po_names,
    joins_animal_anatomy_to_plant_structure,
    match_plant_part_names,
    normalize_plant_part_name,
    read_plant_structure_ids,
    write_plant_structures,
)
from src.prefixes import CL, PO, UMLS, WIKIDATA
from src.ubergraph import ANNOTATION_EXACT_SYNONYM, ANNOTATION_LABEL
from src.util import get_config

# WIKIDATA CELL RELATIONSHIPS


@pytest.mark.network
def test_build_wikidata_cell_relationships(tmp_path):
    """The Wikidata CL/UMLS SPARQL endpoint should still answer and yield usable concord rows."""
    build_wikidata_cell_relationships(str(tmp_path), str(tmp_path / "wikidata.yaml"))

    lines = (tmp_path / WIKIDATA).read_text().splitlines()
    assert len(lines) > 100, "Expected thousands of unique UMLS/CL pairs, got a near-empty concord"
    for line in lines:
        umls_curie, relation, cl_curie = line.split("\t")
        assert umls_curie.startswith(f"{UMLS}:")
        assert relation == "eq"
        assert cl_curie.startswith(f"{CL}:")


# ONTOLOGY ROOTS AND TYPES


class _FakeSubclassUberGraph:
    """Stand-in for src.ubergraph.UberGraph returning a fixed subclass closure per root (each including the
    root itself, as UberGraph's does)."""

    def __init__(self, closures):
        self._closures = closures

    def get_subclasses_of(self, iri):
        return [{"descendent": curie} for curie in self._closures.get(iri, [])]


@pytest.mark.unit
@pytest.mark.parametrize("prefix", sorted(anatomy.ANATOMY_OBO_SOURCES))
def test_each_subtype_root_gets_its_type(prefix, tmp_path, monkeypatch):
    """Every subtype root in ANATOMY_OBO_SOURCES should be written with its own type, though it is also under
    the source's root. write_obo_ids() keeps whichever of a term's types comes first in its order, so a
    subtype less specific than its root's type would silently lose to it."""
    source = anatomy.ANATOMY_OBO_SOURCES[prefix]
    root, subtype_roots = source["root"], source["subtype_roots"]
    closures = {root: [root, *subtype_roots]} | {subtype_root: [subtype_root] for subtype_root in subtype_roots}
    monkeypatch.setattr(obo, "UberGraph", lambda: _FakeSubclassUberGraph(closures))
    outfile = tmp_path / "ids"

    anatomy.write_obo_ids(anatomy._obo_id_roots(prefix), str(outfile))

    assert dict(line.split("\t") for line in outfile.read_text().splitlines()) == {
        root: source["type"],
        **subtype_roots,
    }


@pytest.mark.unit
def test_write_po_ids_types_spaces_and_substances_as_anatomical_entity(tmp_path, monkeypatch):
    """A PO space or substance (under the root but not under "plant structure") should be AnatomicalEntity,
    a plant structure GrossAnatomicalStructure and a plant cell Cell. The closures are a hand-made stand-in
    for UberGraph's, using real PO terms: PO:0025538 "plant sap", PO:0025034 "leaf", PO:0004006 "mesophyll
    cell"."""
    closures = {
        "PO:0025131": ["PO:0025131", "PO:0025538", "PO:0009011", "PO:0025034", "PO:0009002", "PO:0004006"],
        "PO:0009011": ["PO:0009011", "PO:0025034", "PO:0009002", "PO:0004006"],
        "PO:0009002": ["PO:0009002", "PO:0004006"],
    }
    monkeypatch.setattr(obo, "UberGraph", lambda: _FakeSubclassUberGraph(closures))
    outfile = tmp_path / "PO"

    anatomy.write_po_ids(str(outfile))

    types = dict(line.split("\t") for line in outfile.read_text().splitlines())
    assert types["PO:0025538"] == ANATOMICAL_ENTITY
    assert types["PO:0025034"] == GROSS_ANATOMICAL_STRUCTURE
    assert types["PO:0004006"] == CELL


# PLANT PART NAME MATCHING


@pytest.mark.unit
@pytest.mark.parametrize(
    ("name", "expected"),
    [
        ("Plant Leaves", "leaf"),  # MESH:D018515
        ("leaf", "leaf"),  # PO:0025034
        ("Root Nodules, Plant", "root nodule"),  # MESH:D053204
        ("Plant, Whole", "whole"),  # NCIT:C79659
        ("whole plant", "whole"),  # PO:0000003
        ("Plant Stomata", "stoma"),  # MESH:D054046
        ("Plant Epidermis", "epidermi"),  # MESH:D019441; over-trimmed, but the same on both sides
        ("plant epidermis", "epidermi"),  # PO:0005679
        ("Bud", "bud"),  # NCIT:C79622; three letters, so not singularized
    ],
)
def test_normalize_plant_part_name(name, expected):
    """normalize_plant_part_name() should send a MeSH or NCIt name and the PO name for the same structure
    to the same key."""
    assert normalize_plant_part_name(name) == expected


@pytest.mark.unit
def test_match_plant_part_names_pairs_equal_names_by_label_or_synonym():
    """A vocabulary term should pair with the PO term whose label or exact synonym has the same name."""
    po_names = {
        "PO:0025034": {"leaf"},
        "PO:0005848": {"secondary xylem", "wood", "portion of secondary xylem tissue"},
        "PO:0009005": {"root"},
    }
    vocabulary_names = {"MESH:D018515": "Plant Leaves", "MESH:D014934": "Wood", "MESH:D038821": "Mycorrhizae"}

    assert match_plant_part_names(po_names, vocabulary_names) == {
        "MESH:D018515": "PO:0025034",
        "MESH:D014934": "PO:0005848",
    }


@pytest.mark.unit
def test_match_plant_part_names_drops_ambiguous_matches_both_ways():
    """A name that fits two PO terms, and a PO term two vocabulary terms claim, should both go unmatched
    rather than have a winner picked. The CURIEs and names here are made up to force each case."""
    po_names = {"PO:1": {"blade"}, "PO:2": {"blade"}, "PO:3": {"stem"}}
    vocabulary_names = {"NCIT:A": "Blade", "NCIT:B": "Stem", "NCIT:C": "Stems"}

    assert match_plant_part_names(po_names, vocabulary_names) == {}


@pytest.mark.unit
def test_match_plant_part_names_skips_a_rejected_pair_before_counting_claims():
    """A rejected pair should not be written, and should not stop another vocabulary term from claiming
    the same PO term. The names are made up to force the case."""
    po_names = {"PO:1": {"fiber"}}
    vocabulary_names = {"NCIT:A": "Fiber", "NCIT:B": "Fibers"}

    assert match_plant_part_names(po_names, vocabulary_names) == {}
    assert match_plant_part_names(po_names, vocabulary_names, rejected={("NCIT:A", "PO:1")}) == {"NCIT:B": "PO:1"}


@pytest.mark.unit
def test_rejected_pairs_name_an_ncit_or_mesh_term_then_a_po_term():
    """Every PO_LABEL_MATCH_REJECTED_PAIRS entry should be (vocabulary CURIE, PO CURIE), the order
    match_plant_part_names() looks pairs up in; the other order would silently reject nothing."""
    for curie, po_curie in anatomy.PO_LABEL_MATCH_REJECTED_PAIRS:
        assert curie.split(":")[0] in {"MESH", "NCIT"}, curie
        assert po_curie.startswith(f"{PO}:"), po_curie


class _FakeAnnotationUberGraph:
    """Stand-in for src.ubergraph.UberGraph whose get_subclass_annotations() returns a fixed dict."""

    def __init__(self, annotations):
        self._annotations = annotations

    def get_subclass_annotations(self, root, properties):
        return self._annotations


@pytest.mark.unit
def test_fetch_po_names_cleans_synonyms(monkeypatch):
    """fetch_po_names() should return each term's label plus its English exact synonyms, untagged."""
    annotations = {
        "PO:0005848": {
            ANNOTATION_LABEL: {"secondary xylem"},
            ANNOTATION_EXACT_SYNONYM: {"wood (exact)", "xilema secundario (Spanish, exact)"},
        }
    }
    monkeypatch.setattr(anatomy, "UberGraph", lambda: _FakeAnnotationUberGraph(annotations))

    assert fetch_po_names({"PO:0005848"}) == {"PO:0005848": {"secondary xylem", "wood"}}


@pytest.mark.unit
def test_fetch_po_names_raises_for_a_term_ubergraph_no_longer_has(monkeypatch):
    """A CURIE from a stale ids/PO that UberGraph no longer has under the PO root should raise a
    RuntimeError naming the rule to rerun, not a bare KeyError."""
    annotations = {"PO:0005848": {ANNOTATION_LABEL: {"secondary xylem"}, ANNOTATION_EXACT_SYNONYM: set()}}
    monkeypatch.setattr(anatomy, "UberGraph", lambda: _FakeAnnotationUberGraph(annotations))

    with pytest.raises(RuntimeError, match="write_po_ids"):
        fetch_po_names({"PO:0005848", "PO:9999999"})


@pytest.mark.unit
def test_classify_anatomy_clique_trusts_po_over_a_majority():
    """A clique holding a PO term should take PO's type even when MeSH and UMLS outvote it, so the xylem
    clique is typed biolink:GrossAnatomicalStructure, as PO says, rather than biolink:AnatomicalEntity."""
    clique = frozenset({"PO:0005352", "MESH:D052584", "UMLS:C1720877"})
    types = {
        "PO:0005352": GROSS_ANATOMICAL_STRUCTURE,
        "MESH:D052584": ANATOMICAL_ENTITY,
        "UMLS:C1720877": ANATOMICAL_ENTITY,
    }

    assert classify_anatomy_clique(clique, types) == GROSS_ANATOMICAL_STRUCTURE


# PO CURIES AND BIOLINK TYPES


@pytest.mark.unit
def test_biolink_types_registering_po_in_the_pinned_model():
    """The pinned Biolink Model (config.yaml: biolink_version) should register PO for every anatomy type
    but CellularComponent. If this fails after a Biolink update, revisit check_po_curies_are_kept()'s
    docstring and ANATOMY_OBO_SOURCES' PO entry, which rely on it."""
    anatomy_types = {ANATOMICAL_ENTITY, CELL, CELLULAR_COMPONENT, GROSS_ANATOMICAL_STRUCTURE}

    assert biolink_types_registering(PO, anatomy_types) == {ANATOMICAL_ENTITY, CELL, GROSS_ANATOMICAL_STRUCTURE}


@pytest.mark.unit
def test_check_po_curies_are_kept_raises_for_a_po_curie_its_type_would_drop():
    """A PO CURIE in a clique typed by a GO member (CellularComponent, which does not register PO) should
    fail the build, naming the CURIE. The clique is made up: GO:0090406 "pollen tube" with PO:0025195
    "pollen tube cell", as if a PO synonym had joined them."""
    po_types = {ANATOMICAL_ENTITY, CELL, GROSS_ANATOMICAL_STRUCTURE}
    typed_sets = {
        CELLULAR_COMPONENT: {frozenset({"GO:0090406", "MESH:D053205", "PO:0025195"})},
        GROSS_ANATOMICAL_STRUCTURE: {frozenset({"PO:0005352", "MESH:D052584"})},
    }

    with pytest.raises(RuntimeError, match="PO:0025195"):
        check_po_curies_are_kept(typed_sets, po_types)


@pytest.mark.unit
def test_check_po_curies_are_kept_passes_po_in_a_type_that_registers_it():
    """PO CURIEs in cliques of types that register PO, and a CellularComponent clique with no PO member,
    should pass."""
    po_types = {ANATOMICAL_ENTITY, CELL, GROSS_ANATOMICAL_STRUCTURE}
    typed_sets = {
        CELLULAR_COMPONENT: {frozenset({"GO:0090406", "MESH:D053205"})},
        ANATOMICAL_ENTITY: {frozenset({"PO:0025538"})},
        GROSS_ANATOMICAL_STRUCTURE: {frozenset({"PO:0005352", "MESH:D052584"})},
    }

    check_po_curies_are_kept(typed_sets, po_types)


# ANIMAL ANATOMY VS PLANT STRUCTURES


@pytest.mark.unit
@pytest.mark.parametrize(
    ("subject", "obj", "expected"),
    [
        ("UBERON:0010008", "MESH:D018548", True),  # "placental cotyledon" -> MeSH "Cotyledon" (seed leaf)
        ("UBERON:0010008", "UMLS:C0242769", True),  # the same, through the CUI that follows MESH:D018548
        ("MESH:D058506", "UBERON:0000312", True),  # either way round
        ("PO:0020030", "MESH:D018548", False),  # PO is the plant ontology
        ("GO:0090406", "MESH:D053205", False),  # "pollen tube": GO applies to plants
        ("UBERON:0010008", "NCIT:C34135", False),  # an animal term to a non-plant target
        ("EMAPA:0", "NCIT:C79615", True),  # an NCIt plant part, "Bark" (made-up pair: none exists today)
        ("UBERON:0010008", "UMLS:C2700441", True),  # the CUI holding NCIT:C79615 (made-up pair)
    ],
)
def test_joins_animal_anatomy_to_plant_structure(subject, obj, expected):
    """A concord pair between a UBERON or EMAPA term and a plant structure (or its CUI) should be
    flagged for skipping, whichever way round it is written, and nothing else should be."""
    plant_structure_ids = frozenset(
        {"MESH:D018548", "UMLS:C0242769", "MESH:D058506", "MESH:D053205", "NCIT:C79615", "UMLS:C2700441"}
    )

    assert joins_animal_anatomy_to_plant_structure(subject, obj, plant_structure_ids) is expected


@pytest.mark.unit
def test_read_plant_structure_ids_adds_the_cuis_that_follow_a_descriptor(tmp_path):
    """read_plant_structure_ids() should return the listed descriptors plus every CUI mesh_ownership
    gives to one of them, and nothing for a CUI following some other descriptor. The ownership rows are
    copied from a local build's intermediate/umls/mesh_ownership.tsv."""
    plant_structures = tmp_path / "plant_structures.tsv"
    plant_structures.write_text("MESH:D018548\tCotyledon\n")
    ownership = tmp_path / "mesh_ownership.tsv"
    ownership.write_text(
        "UMLS:C0242769\tanatomy\tMESH:D018548\tbiolink:AnatomicalEntity\n"
        "MESH:C000612320\ttaxon\tMESH:C000612320\tbiolink:OrganismTaxon\n"
    )

    assert read_plant_structure_ids(str(plant_structures), str(ownership)) == {"MESH:D018548", "UMLS:C0242769"}
    assert read_plant_structure_ids(None, str(ownership)) == frozenset()


@pytest.mark.unit
def test_write_plant_structures_adds_the_cui_holding_each_ncit_plant_part(tmp_path):
    """write_plant_structures() should list the MeSH descriptors and NCIt plant parts, and each plant part's
    CUI under the part's name, so read_plant_structure_ids() returns all three. NCIT:C79615 "Bark" is on
    UMLS:C2700441 in UMLS 2026AA's MRCONSO (its NCI/PT atom)."""
    outfile = tmp_path / "plant_structures.tsv"

    write_plant_structures(
        str(outfile),
        {"MESH:D018548": "Cotyledon"},
        {"NCIT:C79615": "Bark", "NCIT:C79617": "Bark, Stem"},
        {"NCIT:C79615": "UMLS:C2700441", "NCIT:C12345": "UMLS:C0000001"},
    )

    assert outfile.read_text() == (
        "MESH:D018548\tCotyledon\nNCIT:C79615\tBark\nNCIT:C79617\tBark, Stem\nUMLS:C2700441\tBark\n"
    )
    assert read_plant_structure_ids(str(outfile), None) == {
        "MESH:D018548",
        "NCIT:C79615",
        "NCIT:C79617",
        "UMLS:C2700441",
    }


# CONCORD ORDER


@pytest.mark.unit
def test_a_name_match_never_breaks_a_umls_equivalence(tmp_path):
    """When UMLS puts a MeSH and an NCIt term on one CUI and their names match different PO terms, the build
    should refuse one name match and keep UMLS's clique whole. That depends on config.yaml's anatomy_concords
    listing PO after UMLS: glom() refuses whichever row comes second. The CURIEs are made up, because no real
    clique has this conflict (docs/sources/PO/replay/)."""
    rows = {
        "UMLS": "UMLS:C1\teq\tMESH:D1\nUMLS:C1\teq\tNCIT:C1\n",
        "PO": "PO:1\tlabel_match\tMESH:D1\nPO:2\tlabel_match\tNCIT:C1\n",
    }
    ids = tmp_path / "ids_PO"
    ids.write_text(f"PO:1\t{GROSS_ANATOMICAL_STRUCTURE}\nPO:2\t{GROSS_ANATOMICAL_STRUCTURE}\n")
    concords = []
    for name in get_config()["anatomy_concords"]:
        path = tmp_path / name
        path.write_text(rows.get(name, ""))
        concords.append(str(path))

    dicts, _ = anatomy.compute_cliques_for_impact_report(concords, [str(ids)], badxrefs="")

    assert dicts["UMLS:C1"] == {"UMLS:C1", "MESH:D1", "NCIT:C1", "PO:1"}
    assert dicts["PO:2"] == {"PO:2"}
