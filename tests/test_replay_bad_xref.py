"""Unit tests for the Node Normalization label lookup in docs/sources/MONDO/scripts/replay_bad_xref.py.

The lookup runs after two full replays of the disease pipeline, so a crash there throws the replay
away; these tests stand in a fake `urlopen` for NodeNorm and never touch the network.
"""

import importlib.util
import io
import json
import sys

import pytest

from src.util import get_repo_root

_SCRIPT = get_repo_root() / "docs" / "sources" / "MONDO" / "scripts" / "replay_bad_xref.py"


@pytest.fixture(scope="module")
def replay():
    """Import the script by path: `docs/` is deliberately not a package under `src/`."""
    spec = importlib.util.spec_from_file_location("replay_bad_xref", _SCRIPT)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def _fake_nodenorm(monkeypatch, replay, labels):
    """Answer get_normalized_nodes from `labels` (CURIE → label), recording each request's CURIEs."""
    requests = []

    def urlopen(request, timeout):
        curies = json.loads(request.data)["curies"]
        requests.append(curies)
        return io.BytesIO(
            json.dumps(
                {
                    curie: {"equivalent_identifiers": [{"identifier": curie, "label": labels[curie]}]}
                    if curie in labels
                    else None
                    for curie in curies
                }
            ).encode()
        )

    monkeypatch.setattr(replay.urllib.request, "urlopen", urlopen)
    return requests


# BATCHING


@pytest.mark.unit
def test_no_request_for_no_curies(monkeypatch, replay):
    """An empty set of CURIEs should send no request, since NodeNorm rejects an empty list with 422."""
    requests = _fake_nodenorm(monkeypatch, replay, {})
    assert replay.fetch_labels(set(), "https://nodenorm.example") == {}
    assert requests == []


@pytest.mark.unit
def test_curies_sent_in_batches(monkeypatch, replay):
    """Five CURIEs in batches of two should go in three requests, and every label should come back."""
    labels = {f"MONDO:000000{n}": f"disease {n}" for n in range(5)}
    requests = _fake_nodenorm(monkeypatch, replay, labels)
    assert replay.fetch_labels(set(labels), "https://nodenorm.example", batch_size=2) == labels
    assert [len(batch) for batch in requests] == [2, 2, 1]


@pytest.mark.unit
def test_unknown_curie_gets_blank_label(monkeypatch, replay):
    """A CURIE NodeNorm returns null for should map to an empty label rather than raising."""
    _fake_nodenorm(monkeypatch, replay, {"MONDO:0000001": "disease"})
    assert replay.fetch_labels({"MONDO:0000001", "MEDDRA:10000001"}, "https://nodenorm.example") == {
        "MONDO:0000001": "disease",
        "MEDDRA:10000001": "",
    }


# LABEL CLEANING


@pytest.mark.unit
def test_tabs_and_newlines_in_labels_become_spaces(monkeypatch, replay):
    """A label with a tab or line break should come back with each run of them as one space."""
    _fake_nodenorm(monkeypatch, replay, {"MONDO:0000001": "first\tsecond\r\nthird"})
    assert replay.fetch_labels({"MONDO:0000001"}, "https://nodenorm.example") == {"MONDO:0000001": "first second third"}
