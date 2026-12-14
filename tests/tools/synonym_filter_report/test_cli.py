"""Unit tests for the ``babel-synonym-filter-report`` CLI (src/tools/synonym_filter_report/cli.py).

Only the CLI layer: the files it writes and what it prints. The report itself is tested in
``tests/synonyms/test_report.py`` and ``tests/synonyms/test_blocklist.py``.
"""

import csv

import pytest

import src.tools.synonym_filter_report.cli as cli
from tests.synonyms.report_fixtures import DWARF, FILTER_YAML, ancestors_of, write_build

pytestmark = pytest.mark.unit


def _read(path):
    with open(path, newline="") as f:
        return list(csv.DictReader(f, delimiter="\t"))


@pytest.fixture
def run(tmp_path, monkeypatch):
    """Run the CLI on the fixture build, with the Biolink Model and UberGraph lookups stubbed out."""
    monkeypatch.setattr(cli, "biolink_ancestors", lambda: ancestors_of)
    monkeypatch.setattr(cli, "ubergraph_descendants", lambda: lambda curie: [curie])
    filter_file = tmp_path / "obsolete_synonyms.yaml"
    filter_file.write_text(FILTER_YAML)
    build = write_build(tmp_path / "build")
    out = tmp_path / "out"

    def _run(*extra):
        cli.main(["--build-dir", str(build), "--out", str(out), "--filter-file", str(filter_file), *extra])
        return out

    return _run


def test_cli_writes_the_three_report_files(run, capsys):
    """Should write entries, cliques and names as TSV, and print the per-entry counts and the total."""
    out = run()
    assert [row["entry"] for row in _read(out / "entries.tsv")] == [DWARF, r"\bmongol(?:oid(?:ism)?|ism)?\b"]
    cliques = _read(out / "cliques.tsv")
    assert [(row["clique_leader"], row["outcome"]) for row in cliques] == [
        ("MONDO:0007479", "hidden"),
        ("MONDO:0008098", "renamed"),
        ("MONDO:0008608", "names_removed"),
    ]
    assert cliques[0]["entries"] == DWARF
    assert len(_read(out / "names.tsv")) == 7
    assert not (out / "blocklist.tsv").exists()
    printed = capsys.readouterr().out
    assert "Skipped Gene" in printed
    assert "Total: 7 names removed from 3 cliques (1 renamed, 1 hidden)." in printed


def test_cli_measures_a_blocklist(run, tmp_path):
    """Should write the per-entry and per-CURIE blocklist files when given a blocklist."""
    blocklist = tmp_path / "blocklist.txt"
    blocklist.write_text("MONDO:0007479\nUMLS:C0432231\nMONDO:0000001\n")
    out = run("--blocklist", str(blocklist))
    assert [(row["curie"], row["clique_leader"], row["outcome"]) for row in _read(out / "blocklist_curies.tsv")] == [
        ("MONDO:0007479", "MONDO:0007479", "hidden"),
        ("UMLS:C0432231", "MONDO:0008098", "renamed"),
        ("MONDO:0000001", "", "absent"),
    ]
    assert [row["in_build"] for row in _read(out / "blocklist.tsv")] == ["1", "1", "0"]
