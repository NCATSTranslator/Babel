"""Tests for src/synonyms/report.py: what the synonym filter would do to a finished build."""

import duckdb
import pytest

from src.synonyms.filter import SynonymFilter
from src.synonyms.report import CliqueReport, RemovedName, clique_outcome, entry_summary, report_build
from tests.synonyms.report_fixtures import DISEASE, DWARF, FILTER_YAML, MONGOL, ancestors_of, write_build

pytestmark = pytest.mark.unit


@pytest.fixture
def synonym_filter(tmp_path):
    filter_file = tmp_path / "obsolete_synonyms.yaml"
    filter_file.write_text(FILTER_YAML)
    return SynonymFilter(filter_file)


@pytest.fixture
def report(tmp_path, synonym_filter):
    return report_build(write_build(tmp_path / "build"), synonym_filter, ancestors_of, duckdb.connect())


# clique_outcome()


@pytest.mark.parametrize(
    "preferred_name_removed, labels_removed, labels_kept, expected",
    [
        (True, 3, 0, "hidden"),
        (True, 1, 2, "renamed"),
        (False, 1, 2, "names_removed"),
        (False, 0, 3, "names_removed"),
    ],
)
def test_clique_outcome(preferred_name_removed, labels_removed, labels_kept, expected):
    """Should call a clique hidden when no label survives, renamed when its preferred name goes but another
    label survives, and names_removed when only other names go."""
    assert clique_outcome(preferred_name_removed, labels_removed, labels_kept) == expected


# report_build()


def test_report_classifies_each_touched_clique(report):
    """Should report the three cliques the filter touches, with what it removes and leaves, and say
    nothing about the clique it doesn't touch."""
    assert report.cliques == [
        CliqueReport("Disease", "MONDO:0007479", DISEASE, "dwarfism, Levi type", "hidden", (DWARF,), 3, 0, 4, 0),
        CliqueReport(
            "Disease", "MONDO:0008098", DISEASE, "mesomelic dwarfism, Nievergelt type", "renamed", (DWARF,), 1, 2, 1, 1
        ),
        CliqueReport("Disease", "MONDO:0008608", DISEASE, "Down syndrome", "names_removed", (MONGOL,), 0, 3, 2, 2),
    ]


def test_report_lists_every_removed_name(report):
    """Should list each name the filter takes out of a synonym file, with the entry that took it and
    whether it is also one of the clique's labels."""
    assert RemovedName("Disease", "MONDO:0008608", "MONGOLOIDISM", MONGOL, False) in report.names
    assert RemovedName("Disease", "MONDO:0008098", "mesomelic dwarfism, Nievergelt type", DWARF, True) in report.names
    assert len(report.names) == 7


def test_report_skips_a_compendium_no_entry_applies_to(report):
    """Should skip Gene, whose type no entry is scoped to, without needing its Node and Edge exports."""
    assert report.scanned == ["Disease"]
    assert list(report.skipped) == ["Gene"]


def test_report_raises_when_an_export_it_needs_is_missing(tmp_path, synonym_filter):
    """Should raise, naming the file, when a compendium the filter applies to lacks its Node export:
    without labels the report can't tell a renamed clique from a hidden one."""
    build = write_build(tmp_path / "build", without=("Node",))
    with pytest.raises(FileNotFoundError, match=r"filename=Disease/Node\.parquet"):
        report_build(build, synonym_filter, ancestors_of, duckdb.connect())


def test_report_raises_for_a_directory_with_no_synonym_exports(tmp_path, synonym_filter):
    """Should raise rather than report an empty build when given a directory with no exports under it,
    so a mistyped --build-dir can't pass as "the filter removes nothing"."""
    with pytest.raises(FileNotFoundError, match="build directory"):
        report_build(tmp_path, synonym_filter, ancestors_of, duckdb.connect())


def test_report_includes_a_hidden_clique_that_has_no_synonym_document(tmp_path, synonym_filter):
    """Should still report a clique whose labels are all filtered when the build wrote it no synonym
    document, as a build made with the entry already in place does: it is hidden either way."""
    build = write_build(tmp_path / "build", no_synonym_document=("MONDO:0007479",))
    report = report_build(build, synonym_filter, ancestors_of, duckdb.connect())
    assert report.cliques[0] == CliqueReport("Disease", "MONDO:0007479", DISEASE, "", "hidden", (DWARF,), 3, 0, 0, 0)


def test_report_looks_up_a_type_that_has_no_synonym_document(tmp_path, synonym_filter):
    """Should look up the ancestors of a labelled clique's type when no synonym document in the compendium
    has that type, rather than failing on it."""
    genetic_disease = "biolink:GeneticDisease"
    build = write_build(tmp_path / "build", no_synonym_document=("MONDO:0007479",))
    edge = build / "duckdb" / "parquet" / "filename=Disease" / "Edge.parquet"
    duckdb.execute(
        f"COPY (SELECT clique_leader, curie, CASE WHEN clique_leader = 'MONDO:0007479' THEN '{genetic_disease}' "
        f"ELSE biolink_type END AS biolink_type FROM read_parquet('{edge}')) TO '{edge}.new' (FORMAT PARQUET)"
    )
    edge.with_suffix(".parquet.new").replace(edge)

    def ancestors(biolink_type):
        return (
            [genetic_disease, *ancestors_of(DISEASE)] if biolink_type == genetic_disease else ancestors_of(biolink_type)
        )

    report = report_build(build, synonym_filter, ancestors, duckdb.connect())
    assert report.cliques[0] == CliqueReport(
        "Disease", "MONDO:0007479", genetic_disease, "", "hidden", (DWARF,), 3, 0, 0, 0
    )


# entry_summary()


def test_entry_summary_counts_per_entry(report, synonym_filter):
    """Should give one row per filter entry, counting names removed and cliques touched, renamed and hidden."""
    assert entry_summary(report, synonym_filter) == [
        {"entry": DWARF, "reason": "outdated term for short stature", "names_removed": 5, "cliques": 2, "renamed": 1, "hidden": 1},
        {"entry": MONGOL, "reason": "obsolete term for Down syndrome", "names_removed": 2, "cliques": 1, "renamed": 0, "hidden": 0},
    ]  # fmt: skip
