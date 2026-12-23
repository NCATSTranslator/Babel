"""Unit tests for docs/sources/GO/coverage/scripts/labels_minus_ids.py's buckets, whose inputs changed under it once:
the labels files stopped listing deprecated terms (#1039), which would have made it count none as left out. They sit
beside the script rather than in the top-level tests/ (docs/sources/AGENTS.md, "Tests for these scripts are optional,
and live beside them").
"""

import importlib.util

import pytest

from src.util import get_repo_root

pytestmark = pytest.mark.unit

_SCRIPT = get_repo_root() / "docs" / "sources" / "GO" / "coverage" / "scripts" / "labels_minus_ids.py"

_LIVE = {"GO:0008150": "biological_process", "GO:0005575": "cellular_component", "GO:0044646": "left out"}
_IDS = {"process": {"GO:0008150", "GO:0006875"}, "anatomy": {"GO:0005575"}}
# GO:0000002 is retired, GO:0006875 was retired after the build ingested it, and GO:0000004 is the alternate ID of a
# merged term, which no labels file ever listed.
_DEPRECATED = {"GO:0000002", "GO:0006875", "GO:0000004", "HP:0007757"}
_RETIRED_LABELS = {"GO:0000002": "obsolete one", "GO:0006875": "obsolete two"}


@pytest.fixture(scope="module")
def script():
    """Import the script by path: `docs/` is deliberately not a package under `src/`."""
    spec = importlib.util.spec_from_file_location("labels_minus_ids", _SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_deprecated_terms_are_counted_as_left_out(script):
    """Should count deprecated terms the labels file doesn't list, apart from live terms, and only for the prefix."""
    report = script.coverage("GO", _LIVE, _DEPRECATED, _IDS)
    assert report["in no ids file, by reason"] == {"deprecated in UberGraph": 2, "not deprecated": 1}
    assert report["in an ids file, but deprecated in UberGraph"] == 1
    assert report["in an ids file, but with no label and not deprecated"] == 0
    assert report["examples: in no ids file, not deprecated"] == ["GO:0044646 'left out'"]


def test_same_report_from_a_labels_file_that_lists_deprecated_terms(script):
    """Should give the same counts for a labels file from before deprecated terms were left out of it."""
    assert script.coverage("GO", _LIVE | _RETIRED_LABELS, _DEPRECATED, _IDS) == script.coverage(
        "GO", _LIVE, _DEPRECATED, _IDS
    )
