"""Tests for ``docs/manual-overrides/bad-xref-matches/scripts/replay_bad_xref_matches.py``.

The behaviour worth pinning is what the replay does with a concord the build lacks. Its rows would
otherwise read ``unmatched``, which the release review takes to mean "can be removed", when their
match may be in the concord that wasn't read, as happens when replaying over a partial download.
They sit beside the script rather than in the top-level tests/ (docs/sources/AGENTS.md, "Tests for
these scripts are optional, and live beside them").
"""

import importlib.util
import sys

import pytest

from src.babel_utils import read_badxrefs
from src.createcompendia import chemicals, diseasephenotype
from src.util import get_repo_root

_SCRIPT = get_repo_root() / "docs" / "manual-overrides" / "bad-xref-matches" / "scripts" / "replay_bad_xref_matches.py"


def _load_module():
    """Import the script by path: `docs/` is not a package."""
    spec = importlib.util.spec_from_file_location("replay_bad_xref_matches", _SCRIPT)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


replay_module = _load_module()

# Stand-ins for config.yaml's concord lists, so the test doesn't depend on how many each pipeline has.
CONFIG = {"anatomy_concords": ["A1", "A2"], "chemical_concords": ["C1"], "process_concords": ["P1"]}


def _write_concord(intermediate, pipeline, name, pairs=()):
    path = intermediate / pipeline / "concords" / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(f"{subject}\teq\t{obj}\n" for subject, obj in pairs))


@pytest.mark.unit
def test_rows_whose_concords_are_missing_are_left_out(tmp_path, capsys):
    """A list is reported only if every concord it is matched against exists."""
    mondo_pair = sorted(read_badxrefs(diseasephenotype.DEFAULT_BAD_XREFS["MONDO"]))[0]
    chemical_pair = sorted(read_badxrefs(chemicals.CHEMICAL_BAD_XREFS))[0]

    # Disease: MONDO's concord exists and matches a row; HP's, MP's and UMLS's don't exist.
    _write_concord(tmp_path, "disease", "MONDO", [mondo_pair])
    # Anatomy: one of its two concords exists. Chemicals: its only one does, matched either way round.
    _write_concord(tmp_path, "anatomy", "A1")
    _write_concord(tmp_path, "chemicals", "C1", [tuple(reversed(chemical_pair))])
    # Process: no concords at all.

    rows = replay_module.replay(tmp_path, CONFIG)

    reported = {(row.pipeline, row.override_file) for row in rows}
    assert reported == {
        ("disease", "input_data/mondo_badxrefs.txt"),
        ("chemicals", "input_data/chemical_badxrefs.txt"),
    }
    status = {row.row: row.status for row in rows}
    assert status[" ".join(mondo_pair)] == "matched"
    assert status[" ".join(chemical_pair)] == "matched"

    stderr = capsys.readouterr().err
    assert "A2" in stderr and "P1" in stderr and "badHPx.txt" in stderr


@pytest.mark.unit
def test_umls_followers_count_as_matches_for_the_hp_and_umls_lists(tmp_path):
    """A row its own concord no longer writes, but UMLS_followers does, should be matched in either direction, as the
    build counts it."""
    hp_pairs = read_badxrefs(diseasephenotype.DEFAULT_BAD_XREFS["HP"])
    umls_pairs = read_badxrefs(diseasephenotype.DEFAULT_BAD_XREFS["UMLS"])
    hp_pair = min(hp_pairs)
    # Some pairs are in both files, once each way round, and would match a row of each.
    umls_pair = min(pair for pair in umls_pairs if pair[::-1] not in hp_pairs)
    for name in ("HP", "UMLS"):
        _write_concord(tmp_path, "disease", name)
    _write_concord(tmp_path, "disease", diseasephenotype.UMLS_FOLLOWERS_BASENAME, [hp_pair, tuple(reversed(umls_pair))])

    matched = {row.row for row in replay_module.replay(tmp_path, CONFIG) if row.status == "matched"}
    assert matched == {" ".join(hp_pair), " ".join(umls_pair)}
