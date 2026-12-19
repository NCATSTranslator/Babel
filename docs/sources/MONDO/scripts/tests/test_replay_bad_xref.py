"""Unit tests for the row removal and the Node Normalization label lookup in docs/sources/MONDO/scripts/replay_bad_xref.py.

The lookup runs after two full replays of the disease pipeline, so a crash there throws the replay
away; these tests stand in a fake `urlopen` for NodeNorm and never touch the network. They sit beside
the script rather than in the top-level tests/ (docs/sources/AGENTS.md, "Tests for these scripts are
optional, and live beside them").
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


# WRITING THE TSV

_RUNS = [("without_row", [frozenset({"MONDO:0000001", "UMLS:C0000001"})]), ("with_row", [frozenset({"MONDO:0000001"})])]


@pytest.mark.unit
def test_tsv_written_with_labels(monkeypatch, replay, tmp_path):
    """A successful lookup should write one labelled row per member and report no error."""
    _fake_nodenorm(monkeypatch, replay, {"MONDO:0000001": "disease"})
    output = tmp_path / "replay.tsv"
    assert replay.write_tsv(output, _RUNS, "https://nodenorm.example") is None
    assert output.read_text().splitlines() == [
        "run\tclique\tclique_size\tcurie\tlabel",
        "without_row\t1\t2\tMONDO:0000001\tdisease",
        "without_row\t1\t2\tUMLS:C0000001\t",
        "with_row\t1\t1\tMONDO:0000001\tdisease",
    ]


@pytest.mark.unit
def test_failed_lookup_still_writes_tsv(monkeypatch, replay, tmp_path):
    """A lookup that fails should still write every row, with blank labels, and return the error."""
    failure = replay.urllib.error.URLError("NodeNorm is down")

    def urlopen(request, timeout):
        raise failure

    monkeypatch.setattr(replay.urllib.request, "urlopen", urlopen)
    output = tmp_path / "replay.tsv"
    assert replay.write_tsv(output, _RUNS, "https://nodenorm.example") is failure
    assert output.read_text().splitlines() == [
        "run\tclique\tclique_size\tcurie\tlabel",
        "without_row\t1\t2\tMONDO:0000001\t",
        "without_row\t1\t2\tUMLS:C0000001\t",
        "with_row\t1\t1\tMONDO:0000001\t",
    ]


@pytest.mark.unit
def test_no_lookup_without_nodenorm(monkeypatch, replay, tmp_path):
    """A `nodenorm` of None (--no-labels) should send no request and leave every label blank."""
    requests = _fake_nodenorm(monkeypatch, replay, {"MONDO:0000001": "disease"})
    output = tmp_path / "replay.tsv"
    assert replay.write_tsv(output, _RUNS, None) is None
    assert requests == []
    assert all(line.endswith("\t") for line in output.read_text().splitlines()[1:])


# COPYING CONCORDS


@pytest.mark.unit
def test_repeated_rows_dropped_from_mondo_concords_only(replay, tmp_path):
    """A row repeated in MONDO's concord should be copied once, and one repeated in another concord twice.

    Builds made before #1466 repeated MONDO's rows, which the next build won't (#1054); a repeat elsewhere is what the
    next build would write too, so the replay keeps it.
    """
    concords = tmp_path / "disease" / "concords"
    concords.mkdir(parents=True)
    (concords / "MONDO").write_text("MONDO:0000001\toio:exactMatch\tOMIM:100000\n" * 2)
    (concords / "UMLS").write_text("UMLS:C0000001\teq\tHP:0000001\n" * 2)
    workdir = tmp_path / "work"
    workdir.mkdir()
    paths, mondoclose, renamed, dropped = replay.copy_concords(tmp_path / "disease", workdir, as_built=False)
    assert (dropped, renamed, mondoclose) == (1, 0, None)
    copied = {path.name: path.read_text().splitlines() for path in paths}
    assert copied == {
        "MONDO": ["MONDO:0000001\toio:exactMatch\tOMIM:100000"],
        "UMLS": ["UMLS:C0000001\teq\tHP:0000001"] * 2,
    }


# ROW REMOVAL

_BADXREFS = """# MNG1
MONDO:0007681 UMLS:C0302859
# euthyroid goiter
UMLS:C0302859 OMIM:138800
UMLS:C0302859 MESH:C562732
"""


@pytest.mark.unit
def test_drop_rows_takes_out_every_row_named(replay):
    """Each row named should go, and every other line, comments included, should stay as it was."""
    rows = [["UMLS:C0302859", "OMIM:138800"], ["UMLS:C0302859", "MESH:C562732"]]
    assert replay.drop_rows(_BADXREFS, rows, "umls_badxrefs.txt") == (
        "# MNG1\nMONDO:0007681 UMLS:C0302859\n# euthyroid goiter\n"
    )


@pytest.mark.unit
def test_drop_rows_raises_on_a_row_not_listed(replay):
    """A row the file doesn't list should raise, or the replay would measure a different set of rows."""
    with pytest.raises(ValueError, match="OMIM:999999"):
        replay.drop_rows(_BADXREFS, [["UMLS:C0302859", "OMIM:999999"]], "umls_badxrefs.txt")
