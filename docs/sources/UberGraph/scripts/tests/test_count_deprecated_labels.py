"""Unit tests for docs/sources/UberGraph/scripts/count_deprecated_labels.py, whose two readers (compendium JSONL and
DuckDB) have to agree. They sit beside the script rather than in the top-level tests/ (docs/sources/AGENTS.md, "Tests
for these scripts are optional, and live beside them").
"""

import importlib.util
import json
from collections import Counter

import duckdb
import pytest

from src.util import get_repo_root

pytestmark = pytest.mark.unit

_SCRIPT = get_repo_root() / "docs" / "sources" / "UberGraph" / "scripts" / "count_deprecated_labels.py"

_DEPRECATED = ["CL:4023083", "HP:0007757", "NCIT:C161831"]

# (preferred name, [(member, label), ...]), leader first. Only the second clique's name goes.
_CLIQUES = [
    # Never had a name: nothing to lose. Babel writes a missing name and a missing label as "".
    ("", [("CL:4023083", "")]),
    # Its only label comes from a deprecated member.
    ("obsolete Hypoplasia of choroid", [("UMLS:C0000001", ""), ("HP:0007757", "obsolete Hypoplasia of choroid")]),
    # A live member has the same name, so the name stays though the deprecated member loses its label.
    ("Cone Cell", [("UMLS:C0000002", "Cone Cell"), ("NCIT:C161831", "Cone Cell")]),
]


@pytest.fixture(scope="module")
def script():
    """Import the script by path: `docs/` is deliberately not a package under `src/`."""
    spec = importlib.util.spec_from_file_location("count_deprecated_labels", _SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _measure_jsonl(script, tmp_path):
    path = tmp_path / "Cell.txt"
    path.write_text(
        "".join(
            json.dumps({"preferred_name": name, "identifiers": [{"i": curie, "l": label} for curie, label in members]})
            + "\n"
            for name, members in _CLIQUES
        )
    )
    return script.measure_jsonl(path, set(_DEPRECATED))


def _measure_duckdb(script, tmp_path):
    path, deprecated = tmp_path / "compendium.duckdb", tmp_path / "deprecated"
    deprecated.write_text("".join(f"{curie}\n" for curie in _DEPRECATED))
    with duckdb.connect(str(path)) as db:
        db.execute("CREATE TABLE Node (curie VARCHAR, curie_prefix VARCHAR, label VARCHAR)")
        db.execute("CREATE TABLE Edge (clique_leader VARCHAR, curie VARCHAR)")
        db.execute("CREATE TABLE Clique (clique_leader VARCHAR, preferred_name VARCHAR)")
        for name, members in _CLIQUES:
            leader = members[0][0]
            db.execute("INSERT INTO Clique VALUES (?, ?)", [leader, name])
            for curie, label in members:
                db.execute("INSERT INTO Node VALUES (?, ?, ?)", [curie, curie.split(":")[0], label])
                db.execute("INSERT INTO Edge VALUES (?, ?)", [leader, curie])
    return script.measure(path, deprecated)


@pytest.mark.parametrize("measure", [_measure_jsonl, _measure_duckdb])
def test_counts_only_names_that_go(script, tmp_path, measure):
    """Should count each label a deprecated member loses, and only the clique whose name no live member carries: not
    a clique that never had a name."""
    lost, renamed = measure(script, tmp_path)
    assert lost == Counter({"HP": 1, "NCIT": 1})
    assert [tuple(row) for row in renamed] == [("UMLS:C0000001", "obsolete Hypoplasia of choroid", 0)]
