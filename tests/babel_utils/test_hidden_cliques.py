"""What write_compendium() does with a clique whose every label the SynonymFilter removes.

Such a clique keeps its labels and a preferred name in the compendium, which Node Normalization
serves, and gets no document in the synonym file, which Name Resolver loads: an identifier still
normalizes to something with a name, but a search doesn't offer a concept under a name we filter.
The number of cliques hidden this way goes in the compendium's metadata.

The labels and synonyms are those of the 2026jul22 build's Disease compendium.
"""

import json

import pytest
import yaml

import src.babel_utils as babel_utils
from src.babel_utils import choose_preferred_name
from src.categories import DISEASE
from src.predicates import HAS_EXACT_SYNONYM
from src.synonyms.filter import SynonymFilter

pytestmark = pytest.mark.unit

# Clique MONDO:0007479: every label and every synonym names the outdated term.
LEVI = {
    "MONDO:0007479": "dwarfism, Levi type",
    "MESH:C565081": "Dwarfism, Levi Type",
    "UMLS:C1851994": "Dwarfism, Levi Type",
}
LEVI_SYNONYMS = ["dwarfism Levi type", "SNUB-NOSED TYPE OF DWARFISM"]

# Clique MONDO:0008098: MONDO's label names the outdated term, MeSH's and UMLS's don't.
NIEVERGELT = {
    "MONDO:0008098": "mesomelic dwarfism, Nievergelt type",
    "MESH:C536120": "Nievergelt syndrome",
    "UMLS:C0432231": "Nievergelt syndrome",
}
NIEVERGELT_SYNONYMS = ["Nievergelt syndrome", "mesomelic dwarfism, Nievergelt type"]


@pytest.fixture
def dwarfism_filter(tmp_path, monkeypatch):
    """Make write_compendium() and choose_preferred_name() use a filter that removes "dwarfism" from diseases."""
    filter_file = tmp_path / "obsolete_synonyms.yaml"
    filter_file.write_text(
        'obsolete_synonyms:\n  - pattern: "\\\\bdwarfism\\\\b"\n    reason: outdated\n    only_for_types: [biolink:Disease]\n'
    )
    synonym_filter = SynonymFilter(filter_file)
    monkeypatch.setattr(babel_utils, "get_synonym_filter", lambda: synonym_filter)
    return synonym_filter


def _node(labels):
    return {"identifiers": [{"identifier": curie, "label": label} for curie, label in labels.items()], "type": DISEASE}


# choose_preferred_name()


def test_preferred_name_skips_a_filtered_label(dwarfism_filter):
    """Should pass over a filtered label for the next identifier's label when one survives."""
    assert choose_preferred_name(_node(NIEVERGELT), [DISEASE], {}, {}) == "Nievergelt syndrome"


def test_preferred_name_falls_back_to_a_filtered_label_when_none_survives(dwarfism_filter):
    """Should return the first label, filtered or not, for a clique create_node() left fully labelled
    because the filter would have taken every label: the compendium must name the clique."""
    assert choose_preferred_name(_node(LEVI), [DISEASE], {}, {}) == "dwarfism, Levi type"


# write_compendium()


@pytest.fixture
def written(fake_write_compendium_env, dwarfism_filter, monkeypatch):
    """Write both cliques through write_compendium() and return (compendium rows, synonym documents, metadata)."""
    synonyms = {"MONDO:0007479": LEVI_SYNONYMS, "MONDO:0008098": NIEVERGELT_SYNONYMS}

    class LabelledNodeFactory(babel_utils.NodeFactory):
        """The fake NodeFactory, labelling identifiers as create_node() would after apply_labels()."""

        def create_node(self, input_identifiers, node_type, labels, extra_prefixes):
            if not input_identifiers:
                return None
            kept = LEVI if "MONDO:0007479" in input_identifiers else {**NIEVERGELT, "MONDO:0008098": ""}
            return {"identifiers": [{"identifier": c, "label": kept[c]} for c in input_identifiers], "type": node_type}

    def get_synonyms(identifiers, node_types=None):
        names = [name for curie in identifiers for name in synonyms.get(curie, [])]
        return [(HAS_EXACT_SYNONYM, n) for n in names if not dwarfism_filter.should_suppress(n, "test", node_types)]

    monkeypatch.setattr(babel_utils, "NodeFactory", LabelledNodeFactory)
    fake_factories = babel_utils.SynonymFactory()  # the one namespace the fixture uses for every factory
    monkeypatch.setattr(fake_factories, "get_synonyms", get_synonyms)

    babel_utils.write_compendium([], [list(LEVI), list(NIEVERGELT)], "Disease.txt", DISEASE, icrdf_filename="icRDF.tsv")

    def read(directory):
        with open(fake_write_compendium_env / directory / "Disease.txt") as f:
            return [json.loads(line) for line in f]

    with open(fake_write_compendium_env / "metadata" / "Disease.txt.yaml") as f:
        metadata = yaml.safe_load(f)
    return read("compendia"), read("synonyms"), metadata


def test_hidden_clique_keeps_its_name_in_the_compendium(written):
    """Should write the clique with every label and a preferred name, though all are filtered names."""
    compendium, _, _ = written
    levi = next(clique for clique in compendium if clique["identifiers"][0]["i"] == "MONDO:0007479")
    assert levi["preferred_name"] == "dwarfism, Levi type"
    assert {i["i"]: i["l"] for i in levi["identifiers"]} == LEVI


def test_hidden_clique_is_left_out_of_the_synonym_file(written):
    """Should write a synonym document for the clique that keeps a name and none for the one that doesn't."""
    _, synonyms, _ = written
    assert [(doc["curie"], doc["preferred_name"], doc["names"]) for doc in synonyms] == [
        ("MONDO:0008098", "Nievergelt syndrome", ["Nievergelt syndrome"])
    ]


def test_hidden_cliques_are_counted_in_the_metadata(written):
    """Should record how many cliques were hidden, so the number is in the build's outputs and not only its log."""
    _, _, metadata = written
    assert metadata["counts"]["cliques_hidden_from_synonyms"] == 1
