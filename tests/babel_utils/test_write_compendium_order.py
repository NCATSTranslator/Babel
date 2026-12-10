"""Tests that write_compendium() writes the same bytes whatever order its inputs arrive in (#1303).

Most callers pass cliques, and the factories return synonyms and descriptions, from sets, whose iteration
order depends on Python's per-process salted hash(). Checking the written order directly, and feeding
synonyms in two different orders, stands in for two runs under different hash seeds without a subprocess
per seed.
"""

import json
from types import SimpleNamespace

import pytest

import src.babel_utils as babel_utils
from src.babel_utils import TypedClique, _clique_sort_key
from src.categories import PROTEIN

CLIQUES = [
    ["UniProtKB:P0DP24", "PR:P0DP24"],
    ["UniProtKB:P0DP23"],
    ["UniProtKB:Q99999", "PR:Q99999", "UMLS:C0000001"],
    ["NCIT:C12345"],
]


def _write_and_read(tmp_path, cliques):
    """Write `cliques` to Protein.txt and return (compendium bytes, synonyms bytes)."""
    babel_utils.write_compendium([], cliques, "Protein.txt", PROTEIN, icrdf_filename="icRDF.tsv")
    return (
        (tmp_path / "compendia" / "Protein.txt").read_bytes(),
        (tmp_path / "synonyms" / "Protein.txt").read_bytes(),
    )


def _smallest_curies(tmp_path):
    """Return the smallest CURIE of each clique written to Protein.txt, in file order."""
    lines = (tmp_path / "compendia" / "Protein.txt").read_text().splitlines()
    return [min(i["i"] for i in json.loads(line)["identifiers"]) for line in lines]


@pytest.mark.unit
def test_a_set_of_cliques_is_written_in_order_of_smallest_curie(fake_write_compendium_env):
    """Should write a set of cliques, as create_typed_sets() hands them over, sorted by smallest CURIE."""
    _write_and_read(fake_write_compendium_env, {frozenset(clique) for clique in CLIQUES})
    assert _smallest_curies(fake_write_compendium_env) == ["NCIT:C12345", "PR:P0DP24", "PR:Q99999", "UniProtKB:P0DP23"]


@pytest.mark.unit
def test_sorting_cliques_leaves_each_cliques_member_order_alone(fake_write_compendium_env):
    """Should sort only the lines, keeping each clique's members in the order create_node() gives them.

    The real create_node() puts members in Biolink id_prefixes order; the fake keeps its input order, so
    tuples, whose order is fixed, show that the sort never reorders members -- the UniProtKB CURIE stays
    first even though the PR CURIE is the clique's sort key.
    """
    cliques = {tuple(clique) for clique in CLIQUES}
    _write_and_read(fake_write_compendium_env, cliques)
    lines = (fake_write_compendium_env / "compendia" / "Protein.txt").read_text().splitlines()
    written = [[i["i"] for i in json.loads(line)["identifiers"]] for line in lines]
    assert written == sorted(CLIQUES, key=min)


@pytest.mark.unit
def test_a_list_of_cliques_keeps_the_callers_order(fake_write_compendium_env):
    """Should write a list in the order given: the caller chose it, and a stream can't be sorted cheaply."""
    _write_and_read(fake_write_compendium_env, list(reversed(CLIQUES)))
    assert _smallest_curies(fake_write_compendium_env) == ["NCIT:C12345", "PR:Q99999", "UniProtKB:P0DP23", "PR:P0DP24"]


@pytest.mark.unit
def test_clique_sort_key_reads_typed_cliques_and_tolerates_empty_ones():
    """Should take a TypedClique's identifiers, and give an empty clique the smallest key."""
    assert _clique_sort_key(TypedClique(node_type=PROTEIN, identifiers=["PR:Q1", "NCIT:C1"])) == "NCIT:C1"
    assert _clique_sort_key(frozenset({"PR:Q1", "NCIT:C1"})) == "NCIT:C1"
    assert _clique_sort_key([]) == ""


@pytest.mark.unit
def test_equal_length_synonyms_and_descriptions_are_ordered_by_text(fake_write_compendium_env, monkeypatch):
    """Should order synonyms and descriptions shortest first, breaking length ties by the text itself."""
    monkeypatch.setattr(babel_utils, "choose_preferred_name", lambda *args: "calmodulin")

    def write_with(order):
        synonyms = [("rel", s) for s in order]
        factories = SimpleNamespace(
            get_synonyms=lambda *args, **kwargs: synonyms,
            get_ic=lambda node: None,
            get_descriptions=lambda ids: {ids[0]: list(order)},
            get_taxa=lambda ids: {},
            close=lambda: None,
        )
        for factory in ["SynonymFactory", "DescriptionFactory"]:
            monkeypatch.setattr(babel_utils, factory, lambda *args, f=factories: f)
        return _write_and_read(fake_write_compendium_env, [["UniProtKB:P0DP24"]])

    names = ["CALM", "calm", "CaM", "Calmodulin-1"]
    assert write_with(names) == write_with(list(reversed(names)))
    compendium, synonyms = write_with(names)
    assert b'"CaM", "CALM", "calm", "Calmodulin-1"' in compendium
    assert b'"CaM", "CALM", "calm", "Calmodulin-1"' in synonyms
