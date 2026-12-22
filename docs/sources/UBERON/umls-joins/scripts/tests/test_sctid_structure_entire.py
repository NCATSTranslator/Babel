"""Unit tests for what sctid_structure_entire.py proposes for UBERON's xrefs to SNOMED structure concepts.

Its list goes to UBERON's maintainers (obophenotype/uberon#3786), so a wrong proposal would be made wrong upstream.
"""

import csv
import importlib.util

import pytest

from src.babel_utils import read_badxrefs
from src.util import get_repo_root

_JOINS = get_repo_root() / "docs/sources/UBERON/umls-joins"
_SCRIPT = _JOINS / "scripts/sctid_structure_entire.py"


@pytest.fixture(scope="module")
def propose_change():
    """The function under test, imported by path: `docs/` is deliberately not a package under `src/`."""
    spec = importlib.util.spec_from_file_location("sctid_structure_entire", _SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.propose_change


@pytest.mark.unit
def test_dropped_xref_is_never_proposed_for_replacement(propose_change):
    """An xref in anatomy_badxrefs.txt should be "wrong", not swapped for the entire partner of the wrong structure.

    UBERON:0004389 "epiphysis of metatarsal bone" xrefs SNOMED's "Structure of epiphysis of metacarpal". The bad-xref
    file is matched in either direction, so the pair should be recognised written either way round.
    """
    xrefs = {"UBERON:0004389": {"313057002"}}
    for pair in (("UBERON:0004389", "SNOMEDCT:313057002"), ("SNOMEDCT:313057002", "UBERON:0004389")):
        status = propose_change("UBERON:0004389", "313057002", {"730010003"}, xrefs, {frozenset(pair)})
        assert status.startswith("wrong")


@pytest.mark.unit
def test_other_xrefs_keep_their_proposals(propose_change):
    """Without a bad-xref line, the status should depend on which UBERON terms already have the entire code."""
    xrefs = {"UBERON:1": {"10"}, "UBERON:2": {"20", "21"}, "UBERON:3": {"30"}, "UBERON:4": {"31"}}
    assert propose_change("UBERON:1", "10", {"11"}, xrefs, set()) == "replace"
    assert propose_change("UBERON:2", "20", {"21"}, xrefs, set()).startswith("remove")
    assert propose_change("UBERON:3", "30", {"31"}, xrefs, set()) == "review: entire code already xrefd by UBERON:4"
    assert propose_change("UBERON:1", "10", {"11", "12"}, xrefs, set()).startswith("ambiguous")


@pytest.mark.unit
def test_committed_list_marks_every_dropped_xref_wrong():
    """The committed CSV should agree with anatomy_badxrefs.txt, which can gain a line without the script being rerun.

    If this fails, rerun sctid_structure_entire.py, and add the row to the correction for obophenotype/uberon#3786.
    """
    dropped = {frozenset(pair) for pair in read_badxrefs(get_repo_root() / "input_data/anatomy_badxrefs.txt")}
    with open(_JOINS / "sctid-structure-entire.csv", newline="") as inf:
        rows = list(csv.DictReader(inf))
    dropped_rows = [r for r in rows if frozenset((r["uberon_id"], f"SNOMEDCT:{r['structure_sctid']}")) in dropped]
    assert dropped_rows, "no row matches anatomy_badxrefs.txt, so this test checks nothing"
    assert [r for r in dropped_rows if not r["status"].startswith("wrong")] == []
