import json
import os
import subprocess
from pathlib import Path

import pytest

from src.model.intermediates import read_concords
from src.node import NodeFactory
from src.util import get_config, get_repo_root

REPO_ROOT = get_repo_root()

# The header of chebi_lite.obo, 41 of its terms and one Typedef, verbatim from release 258 (dated 2026-12-17): a
# racemate, a mixture, a peptide, CHEBI:28675 "dextrin" and the role CHEBI:15339 "acceptor" with every term above
# them; CHEBI:36342 "subatomic particle", which is under neither root; CHEBI:13218, one of the entries ChEBI has withdrawn
# but still lists, without a name, because other IDs were merged into it; and the obsolete CHEBI:27189.
CHEBI_LITE_EXCERPT = REPO_ROOT / "tests" / "data" / "chebi" / "chebi_lite_excerpt.obo"

# ---------------------------------------------------------------------------
# Repository file listing (used by the checks on the repository's own files)
# ---------------------------------------------------------------------------


def tracked_files(*pathspecs: str) -> list[Path]:
    """Every file Git tracks that matches any of `pathspecs` (all of them if none are given), as
    sorted absolute paths.

    Asking Git rather than walking the tree is what keeps this off `babel_downloads/`,
    `babel_outputs/`, `.venv/` and `data/`: an `rglob("*")` from the repo root descends into all of
    them before anything can filter them out, which on a machine with a finished build is a
    multi-million-file walk. Untracked files are nobody else's problem, so Git's index is also the
    right scope for a check on the repository's own files.

    An index entry can outlive its file (deleted in the working tree, deletion not yet staged), so
    entries with no file on disk are dropped: a check should judge the tree as it now stands, not
    fail until someone remembers `git rm`.

    `tests/test_docs_links.py` keeps a private copy of this (`_tracked_files()`, with no pathspecs)
    rather than importing it, because that file is kept in sync with NameResolution's
    `tests/test_docs_links.py`, which has no such conftest. Change the two together.
    """
    listing = subprocess.run(
        ["git", "-C", str(REPO_ROOT), "ls-files", "-z", "--", *pathspecs],
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    return sorted(p for p in (REPO_ROOT / name for name in listing.split("\0") if name) if p.is_file())


# ---------------------------------------------------------------------------
# TSV output assertion helpers (used by both datahandler and pipeline tests)
# ---------------------------------------------------------------------------


def read_tsv(path: str) -> list[list[str]]:
    """Return non-empty lines of a TSV file split into columns."""
    rows = []
    with open(path) as f:
        for line in f:
            stripped = line.rstrip("\n")
            if stripped:
                rows.append(stripped.split("\t"))
    return rows


def assert_large_tsv_file_valid(path: str, num_columns: int, expected_prefix: str) -> None:
    """Stream-validate a TSV too large to hold in memory: every line has num_columns, column 0 is a
    CURIE, and at least one CURIE carries expected_prefix.

    The assert_*_file_valid helpers below all go through read_tsv(), which materializes the whole
    file as a list. That is fine for a handler test over a tmp_path fixture, but NCBIGene's real
    labels/taxa/descriptions files are ~70 million rows (2-3.5 GB each), where the list costs tens of
    GB. Use this instead when the file is a full pipeline output rather than a fixture.
    """
    found_prefix = False
    with open(path) as f:
        for line in f:
            stripped = line.rstrip("\n")
            if not stripped:
                continue
            cols = stripped.split("\t")
            assert len(cols) == num_columns, f"Expected {num_columns} columns, got {len(cols)}: {cols}"
            assert ":" in cols[0], f"First column is not a CURIE: {cols[0]}"
            if not found_prefix and cols[0].startswith(expected_prefix):
                found_prefix = True
    assert found_prefix, f"No {expected_prefix} CURIEs found in {path}"


def assert_labels_file_valid(path: str) -> list[list[str]]:
    """Assert the file is non-empty and every line is PREFIX:ID\\tLabel; return the rows."""
    rows = read_tsv(path)
    assert rows, f"Labels file is empty: {path}"
    for cols in rows:
        assert len(cols) == 2, f"Expected 2 columns, got {len(cols)}: {cols}"
        assert ":" in cols[0], f"First column is not a CURIE: {cols[0]}"
    return rows


def assert_synonyms_file_valid(path: str) -> list[list[str]]:
    """Assert the file is non-empty and every line is PREFIX:ID\\tlabeltype\\tLabel; return the rows."""
    rows = read_tsv(path)
    assert rows, f"Synonyms file is empty: {path}"
    for cols in rows:
        assert len(cols) == 3, f"Expected 3 columns, got {len(cols)}: {cols}"
        assert ":" in cols[0], f"First column is not a CURIE: {cols[0]}"
    return rows


def assert_ids_file_valid(path: str) -> list[list[str]]:
    """Assert the file is non-empty and every line is PREFIX:ID\\tbiolink:Category; return the rows."""
    rows = read_tsv(path)
    assert rows, f"IDs file is empty: {path}"
    for cols in rows:
        assert len(cols) == 2, f"Expected 2 columns, got {len(cols)}: {cols}"
        assert ":" in cols[0], f"First column is not a CURIE: {cols[0]}"
    return rows


def assert_concordance_file_valid(path: str) -> list[list[str]]:
    """Assert the file is non-empty and every line is CURIE\\trelation\\tCURIE; return the rows.

    Rows are read with src.model.intermediates.read_concords, the parser every build step uses, so a
    row this accepts is one the build accepts (it raises MalformedConcordRowError otherwise).
    """
    rows = [list(row) for row in read_concords(path)]
    assert rows, f"Concordance file is empty: {path}"
    for cols in rows:
        assert ":" in cols[0], f"First column is not a CURIE: {cols[0]}"
        assert ":" in cols[2], f"Third column is not a CURIE: {cols[2]}"
    return rows


def assert_taxa_file_valid(path: str) -> list[list[str]]:
    """Assert the file is non-empty and every line is CURIE\\tNCBITaxon:ID; return the rows."""
    rows = read_tsv(path)
    assert rows, f"Taxa file is empty: {path}"
    for cols in rows:
        assert len(cols) == 2, f"Expected 2 columns, got {len(cols)}: {cols}"
        assert ":" in cols[0], f"First column is not a CURIE: {cols[0]}"
        assert cols[1].startswith("NCBITaxon:"), f"Second column is not an NCBITaxon CURIE: {cols[1]}"
    return rows


def glom_dict_from_cliques(cliques) -> dict:
    """Build a glom-style {curie: set} dict where every CURIE in a clique points to that
    clique's shared set object, mirroring how src.babel_utils.glom stores cliques."""
    out = {}
    for members in cliques:
        s = set(members)
        for c in members:
            out[c] = s
    return out


def assert_descriptions_file_valid(path: str) -> list[list[str]]:
    """Assert the file is non-empty and every line is CURIE\\tdescription; return the rows."""
    rows = []
    with open(path) as f:
        for line in f:
            stripped = line.rstrip("\n")
            if stripped:
                cols = stripped.split("\t", 1)
                assert len(cols) == 2, f"Expected 2 columns in descriptions file, got {len(cols)}: {cols}"
                assert ":" in cols[0], f"First column is not a CURIE: {cols[0]}"
                rows.append(cols)
    assert rows, f"Descriptions file is empty: {path}"
    return rows


CONFLATION_FIXTURE_ROWS = [
    ["NCBIGENE:1", "UniProtKB:A0A000", "UniProtKB:B0B000"],
    ["NCBIGENE:2", "UniProtKB:C0C000"],
    ["NCBIGENE:3"],
]


@pytest.fixture(scope="session")
def geneprotein_conflation_file(tmp_path_factory):
    """Session-scoped NDJSON conflation file with three sample GeneProtein groups."""
    path = tmp_path_factory.mktemp("conflation") / "GeneProtein.txt"
    with open(path, "w", encoding="utf-8") as f:
        for row in CONFLATION_FIXTURE_ROWS:
            f.write(json.dumps(row) + "\n")
    return str(path)


# Biolink Model version used throughout the test suite.  Should match config.yaml.
BIOLINK_VERSION = get_config()["biolink_version"]


@pytest.fixture(scope="session")
def node_factory():
    """Session-scoped NodeFactory pointing at tests/data for label lookups.

    common_labels is pre-initialized to an empty dict so that tests don't
    require the babel_downloads/ pipeline output directory to exist.
    """
    here = os.path.abspath(os.path.dirname(__file__))
    labeldir = os.path.join(here, "data")
    fac = NodeFactory(labeldir, BIOLINK_VERSION)
    fac.common_labels = {}
    return fac


@pytest.fixture
def no_network(monkeypatch):
    """Refuse every socket connection for the test's duration.

    A test that needs to stay offline can request this, so that a download added somewhere beneath it
    fails the test, naming the address, rather than quietly making it a network test. It covers only
    what the test itself does: a session fixture such as `node_factory` is built before this
    function-scoped fixture is applied.
    """
    import socket

    def refuse(sock, address, *args, **kwargs):
        raise RuntimeError(f"This test must not use the network, but tried to connect to {address}.")

    monkeypatch.setattr(socket.socket, "connect", refuse)


@pytest.fixture(scope="session")
def ubergraph():
    """Session-scoped UberGraph instance shared across all ubergraph tests.

    Skips all dependent tests if the server is unreachable (network failure).
    XFails all dependent tests if the server is reachable but returns an error response.
    """
    import urllib.error

    from src.ubergraph import UberGraph

    ug = UberGraph()
    try:
        ug.triplestore.query("SELECT (1 AS ?x) WHERE {}", ["x"])
    except urllib.error.HTTPError as e:
        pytest.xfail(f"UberGraph server returned HTTP {e.code}: {e}")
    except (TimeoutError, urllib.error.URLError, OSError) as e:
        pytest.skip(f"Cannot connect to UberGraph ({ug.sparql_url}): {e}")
    except Exception as e:
        pytest.xfail(f"UberGraph probe query failed: {e}")
    return ug
