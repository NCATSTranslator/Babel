"""Unit tests for how the UBERON/UMLS join scripts report a UMLS concept that went to another UBERON term.

umls_join_review.py writes this into the review CSV and compare_builds.py lists the codes left behind, and nothing
else would notice either saying a join happened when it did not.
"""

import importlib.util

import pytest

from src.util import get_repo_root

_SCRIPTS = get_repo_root() / "docs/sources/UBERON/umls-joins/scripts"


def _load(name):
    """Import a script by path: `docs/` is deliberately not a package under `src/`."""
    spec = importlib.util.spec_from_file_location(name, _SCRIPTS / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.mark.unit
def test_describe_lost_concepts_says_where_each_concept_went():
    """Only concepts missing from the term's own clique should be named, with the UBERON term holding them if any."""
    describe = _load("umls_join_review").describe_lost_concepts
    kidney, adult = {"UBERON:0002113", "UMLS:C0022646"}, {"UBERON:0000082", "FMA:7203", "UMLS:C1278978"}
    cliques = {curie: clique for clique in (kidney, adult, {"UMLS:C0000001"}) for curie in clique}
    cuis = {"UMLS:C0022646", "UMLS:C1278978", "UMLS:C0000001"}
    assert describe("UBERON:0000082", cuis, cliques) == (
        "UMLS:C0000001 joins no UBERON term; UMLS:C0022646 is in the clique of UBERON:0002113"
    )
    assert describe("UBERON:0000082", {"UMLS:C1278978"}, cliques) == ""


@pytest.mark.unit
def test_separated_codes_lists_codes_that_lost_a_concept():
    """A code should be listed with the CUIs it no longer shares a clique with, but not for a CUI no longer shipped."""

    def build(*cliques):
        return {i: n for n, ids in enumerate(cliques) for i in ids}, [("AnatomicalEntity.txt", ids) for ids in cliques]

    before = build(["UBERON:1", "UMLS:C1", "UMLS:C9", "MESH:D1", "FMA:1"], ["UBERON:2"])
    after = build(["UBERON:1", "MESH:D1"], ["UBERON:2", "UMLS:C1", "FMA:1"])
    assert _load("compare_builds").separated_codes(*before, *after) == {"MESH:D1": {"UMLS:C1"}}
