"""How NodeFactory.apply_labels() treats labels the SynonymFilter removes.

A filtered label is blanked so long as the clique keeps another label. When the filter would take every
label a clique has, the labels stay: Node Normalization still has to say what the identifier is, and
write_compendium() keeps such a clique out of the synonym files instead (tests/babel_utils/
test_hidden_cliques.py).

The labels are the ones the 2026jul22 build's Disease compendium gives these identifiers.
"""

import pytest

import src.node as node_module
from src.categories import DISEASE
from src.LabeledID import LabeledID
from src.node import NodeFactory
from src.synonyms.filter import SynonymFilter

pytestmark = pytest.mark.unit

DISEASE_ANCESTORS = [DISEASE, "biolink:DiseaseOrPhenotypicFeature", "biolink:NamedThing"]

# Clique MONDO:0007479: every label names the outdated term.
LEVI_LABELS = {
    "MONDO:0007479": "dwarfism, Levi type",
    "MESH:C565081": "Dwarfism, Levi Type",
    "UMLS:C1851994": "Dwarfism, Levi Type",
}

# Clique MONDO:0008098: MONDO's label names the outdated term, MeSH's and UMLS's don't.
NIEVERGELT_LABELS = {
    "MONDO:0008098": "mesomelic dwarfism, Nievergelt type",
    "MESH:C536120": "Nievergelt syndrome",
    "UMLS:C0432231": "Nievergelt syndrome",
}


@pytest.fixture
def factory(tmp_path, monkeypatch):
    """A NodeFactory with in-memory labels and a one-entry filter, needing no Biolink Model."""
    filter_file = tmp_path / "obsolete_synonyms.yaml"
    filter_file.write_text(
        "obsolete_synonyms:\n"
        '  - pattern: "\\\\bdwarfism\\\\b"\n    reason: outdated\n    only_for_types: [biolink:Disease]\n'
    )
    monkeypatch.setattr(node_module, "get_synonym_filter", lambda: SynonymFilter(filter_file))
    fac = object.__new__(NodeFactory)
    fac.label_dir = None
    fac.common_labels = {}
    fac.extra_labels = {"MONDO": {}, "MESH": {}, "UMLS": {}}
    for labels in (LEVI_LABELS, NIEVERGELT_LABELS):
        for curie, label in labels.items():
            fac.extra_labels[curie.split(":")[0]][curie] = label
    return fac


def test_filtered_label_is_blanked_when_another_label_survives(factory):
    """Should blank only the filtered label, leaving the clique's other labels to name it."""
    labeled = factory.apply_labels(
        list(NIEVERGELT_LABELS), {}, node_types=DISEASE_ANCESTORS, keep_labels_if_all_filtered=True
    )
    assert labeled == [
        LabeledID(identifier="MONDO:0008098", label=""),
        LabeledID(identifier="MESH:C536120", label="Nievergelt syndrome"),
        LabeledID(identifier="UMLS:C0432231", label="Nievergelt syndrome"),
    ]


def test_labels_are_kept_when_the_filter_would_take_all_of_them(factory):
    """Should keep every label of a clique that has no label the filter leaves, so the compendium
    still names it."""
    labeled = factory.apply_labels(
        list(LEVI_LABELS), {}, node_types=DISEASE_ANCESTORS, keep_labels_if_all_filtered=True
    )
    assert labeled == [LabeledID(identifier=curie, label=label) for curie, label in LEVI_LABELS.items()]


def test_labels_are_blanked_by_default_even_when_none_survives(factory):
    """Should blank every filtered label when not asked to keep them: write_compendium() labels a
    clique's additional identifiers in a separate call, which must not be mistaken for a whole clique."""
    labeled = factory.apply_labels(list(LEVI_LABELS), {}, node_types=DISEASE_ANCESTORS)
    assert [labeled_id.label for labeled_id in labeled] == ["", "", ""]


def test_unlabeled_identifiers_do_not_count_as_surviving_labels(factory):
    """Should still keep the filtered labels when the clique's only other identifiers have no label."""
    curies = [*LEVI_LABELS, "OMIM:127100"]
    factory.extra_labels["OMIM"] = {}
    labeled = factory.apply_labels(curies, {}, node_types=DISEASE_ANCESTORS, keep_labels_if_all_filtered=True)
    assert labeled[:3] == [LabeledID(identifier=curie, label=label) for curie, label in LEVI_LABELS.items()]
    assert labeled[3] == "OMIM:127100"


def test_a_label_on_an_identifier_that_will_not_be_written_does_not_count(factory):
    """Should keep the filtered labels when the only label the filter leaves is on an identifier whose
    prefix create_node() is about to drop, since that label never reaches the compendium."""
    factory.extra_labels["VENOM"] = {"VENOM:1": "Short stature"}
    labeled = factory.apply_labels(
        [*LEVI_LABELS, "VENOM:1"],
        {},
        node_types=DISEASE_ANCESTORS,
        keep_labels_if_all_filtered=True,
        written_prefixes=["MONDO", "MESH", "UMLS"],
    )
    assert labeled[:3] == [LabeledID(identifier=curie, label=label) for curie, label in LEVI_LABELS.items()]
