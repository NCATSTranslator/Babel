"""Tests that write_compendium() writes each synonym record's types through synonym_record_types().

The clique is UMLS:C0733999 "Scapular line" with FMA:14613, the same clique tests/synonyms/test_synonymconflation.py
copies from an anatomy build; the factories are the in-memory fakes from conftest.py.
"""

import json
from types import SimpleNamespace

import pytest

import src.babel_utils as babel_utils
from src.categories import ANATOMICAL_ENTITY, PUBLICATION, SMALL_MOLECULE
from tests.synonyms.test_record_types import ANATOMICAL_ENTITY_ANCESTORS

HAS_EXACT_SYNONYM = "http://www.geneontology.org/formats/oboInOwl#hasExactSynonym"


# SYNONYM RECORD TYPES


@pytest.mark.unit
def test_synonym_record_types_leave_out_ontology_class(fake_write_compendium_env, monkeypatch):
    """Should write the anatomy clique's synonym record with its type first and every ancestor except OntologyClass,
    while the compendium line keeps the clique's type unchanged."""
    # The class write_compendium() will use: conftest.py is imported under more than one module name, so patching an
    # imported FakeNodeFactory could patch a different copy.
    monkeypatch.setattr(babel_utils.NodeFactory, "ancestors", {ANATOMICAL_ENTITY: ANATOMICAL_ENTITY_ANCESTORS})
    synonyms = SimpleNamespace(
        get_synonyms=lambda *args, **kwargs: [
            (HAS_EXACT_SYNONYM, "Scapular line"),
            (HAS_EXACT_SYNONYM, "Linea scapularis"),
        ],
        close=lambda: None,
    )
    monkeypatch.setattr(babel_utils, "SynonymFactory", lambda *args: synonyms)

    babel_utils.write_compendium(
        [],
        [{"UMLS:C0733999", "FMA:14613"}],
        "AnatomicalEntity.txt",
        ANATOMICAL_ENTITY,
        labels={"UMLS:C0733999": "Scapular line"},
        icrdf_filename="icRDF.tsv",
    )

    (record,) = [
        json.loads(line)
        for line in (fake_write_compendium_env / "synonyms" / "AnatomicalEntity.txt").read_text().splitlines()
    ]
    assert record["types"] == [
        "AnatomicalEntity",
        "PhysicalEssence",
        "OrganismalEntity",
        "SubjectOfInvestigation",
        "BiologicalEntity",
        "ThingWithTaxon",
        "NamedThing",
        "Entity",
        "PhysicalEssenceOrOccurrent",
    ]
    (clique,) = [
        json.loads(line)
        for line in (fake_write_compendium_env / "compendia" / "AnatomicalEntity.txt").read_text().splitlines()
    ]
    assert clique["type"] == ANATOMICAL_ENTITY


# SUPPLIED LABELS AS NAMES


def _written_records(output_dir, monkeypatch, cliques, names_on_file, **kwargs):
    """Write `cliques` with a synonym factory that finds only `names_on_file` ({CURIE: name}), and return the synonym
    records."""

    def get_synonyms(identifiers, node_types=None):
        return {(HAS_EXACT_SYNONYM, names_on_file[curie]) for curie in identifiers if curie in names_on_file}

    monkeypatch.setattr(babel_utils, "SynonymFactory", lambda *args: SimpleNamespace(get_synonyms=get_synonyms))
    babel_utils.write_compendium([], cliques, "Out.txt", SMALL_MOLECULE, icrdf_filename="icRDF.tsv", **kwargs)
    return [json.loads(line) for line in (output_dir / "synonyms" / "Out.txt").read_text().splitlines()]


@pytest.mark.unit
@pytest.mark.parametrize(
    "names_on_file, expected_names",
    [
        # Nothing else in the clique has a name: without the supplied one, there would be no record at all.
        ({}, ["trans-geranoyl-CoA"]),
        # Another member has a name, which used to be the only one in the record. The CID is made up.
        ({"PUBCHEM.COMPOUND:1": "geranoyl"}, ["geranoyl", "trans-geranoyl-CoA"]),
        # The files have the same name: it is listed once.
        ({"CHEBI:747450": "trans-geranoyl-CoA"}, ["trans-geranoyl-CoA"]),
    ],
)
def test_a_supplied_label_is_among_the_names(fake_write_compendium_env, monkeypatch, names_on_file, expected_names):
    """A name passed in `labels` should be searchable, not only the clique's preferred name: Name Resolver finds a
    clique by the synonym record's names. chemicals.read_missing_chebi_labels() relies on this."""
    (record,) = _written_records(
        fake_write_compendium_env,
        monkeypatch,
        [["CHEBI:747450", "PUBCHEM.COMPOUND:1"]],
        names_on_file,
        labels={"CHEBI:747450": "trans-geranoyl-CoA", "CHEBI:28675": "dextrin"},
    )

    assert record["preferred_name"] == "trans-geranoyl-CoA"
    assert record["names"] == expected_names
    assert record["shortest_name_length"] == len(expected_names[0])


@pytest.mark.unit
def test_a_suppressed_supplied_label_is_not_among_the_names(fake_write_compendium_env, monkeypatch):
    """create_node() blanks a label that SynonymFilter suppresses, and the raw one must not come back as a name."""
    create_node = babel_utils.NodeFactory.create_node

    def create_node_suppressing(self, input_identifiers, node_type, labels, extra_prefixes):
        return create_node(self, input_identifiers, node_type, dict.fromkeys(labels, ""), extra_prefixes)

    monkeypatch.setattr(babel_utils.NodeFactory, "create_node", create_node_suppressing)
    monkeypatch.setattr(babel_utils, "choose_preferred_name", lambda *args: "geranoyl")

    (record,) = _written_records(
        fake_write_compendium_env,
        monkeypatch,
        [["CHEBI:747450", "PUBCHEM.COMPOUND:1"]],
        {"PUBCHEM.COMPOUND:1": "geranoyl"},
        labels={"CHEBI:747450": "obsolete name"},
    )

    assert record["names"] == ["geranoyl"]


@pytest.mark.unit
def test_a_cliques_own_labels_are_not_names(fake_write_compendium_env, monkeypatch):
    """TypedClique.labels carries Publication's titles, which are kept out of the synonym file on purpose: with them
    in, it would hold a record for every paper."""
    title = "Renal tubular acidosis: an immunopathological study on four patients."
    clique = babel_utils.TypedClique(PUBLICATION, ["PMID:5202740"], {"PMID:5202740": title})

    assert _written_records(fake_write_compendium_env, monkeypatch, [clique], {}) == []
