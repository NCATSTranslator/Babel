"""Tests for src/synonyms/blocklist.py: how much of a CURIE blocklist the synonym filter accounts for.

The blocklist here is made up for the test from terms Babel issue #738 names; it is not a copy of
any list in use.
"""

import duckdb
import pytest

from src.synonyms.blocklist import (
    BlocklistEntry,
    CurieCoverage,
    blocklist_coverage,
    coverage_summary,
    expand_blocklist,
    read_blocklist,
)
from src.synonyms.filter import SynonymFilter
from src.synonyms.report import report_build
from tests.synonyms.report_fixtures import FILTER_YAML, ancestors_of, write_build

pytestmark = pytest.mark.unit

BLOCKLIST_YAML = """
block:
  MONDO:0008608:
    label: Down syndrome
    notes: has an outdated synonym
  MONDO:0007479:
    label: dwarfism, Levi type
  UMLS:C0432231:
    label: Nievergelt syndrome
  MONDO:0005148:
    label: type 2 diabetes mellitus
    include_subclasses: true
  MONDO:0000001:
    label: disease
    include_subclasses: false
"""

ENTRIES = [
    BlocklistEntry("MONDO:0008608", "Down syndrome", True),
    BlocklistEntry("MONDO:0007479", "dwarfism, Levi type", True),
    BlocklistEntry("UMLS:C0432231", "Nievergelt syndrome", True),
    BlocklistEntry("MONDO:0005148", "type 2 diabetes mellitus", True),
    BlocklistEntry("MONDO:0000001", "disease", False),
]

# MONDO:0700126 "trisomy 21" is a subclass of Down syndrome; the fixture build doesn't have it.
# UberGraph also gives a term the classes of other ontologies it infers below it, as it does MP terms
# below an HP one; DOID:0080014 stands for one of those here.
DESCENDANTS = {
    "MONDO:0008608": ["MONDO:0008608", "MONDO:0700126", "DOID:0080014"],
    "MONDO:0007479": [],
    "MONDO:0005148": ["MONDO:0005148"],
}


def descendants_of(curie):
    """Fails for a CURIE that must not be expanded: a UMLS one, or an entry with include_subclasses false."""
    return DESCENDANTS[curie]


# read_blocklist()


def test_read_blocklist_yaml(tmp_path):
    """Should read a `block:` mapping, with include_subclasses defaulting to true."""
    path = tmp_path / "blocklist.yaml"
    path.write_text(BLOCKLIST_YAML)
    assert read_blocklist(path) == ENTRIES


def test_read_blocklist_text(tmp_path):
    """Should read a plain list, one CURIE a line, as entries that are not expanded: such a list has
    usually been expanded already."""
    path = tmp_path / "blocklist.txt"
    path.write_text("# a comment\nMONDO:0008608\n\nHP:0000118\n")
    assert read_blocklist(path) == [BlocklistEntry("MONDO:0008608", "", False), BlocklistEntry("HP:0000118", "", False)]


def test_read_blocklist_rejects_yaml_without_block(tmp_path):
    """Should raise for a YAML file with no `block:` mapping rather than report an empty blocklist."""
    path = tmp_path / "blocklist.yaml"
    path.write_text("blocks: {}\n")
    with pytest.raises(ValueError, match="block"):
        read_blocklist(path)


# expand_blocklist()


def test_expand_adds_subclasses_and_always_keeps_the_entry():
    """Should give each entry itself plus its subclasses in its own ontology, expanding only an ontology
    prefix UberGraph holds and only when include_subclasses is true."""
    assert expand_blocklist(ENTRIES, descendants_of) == {
        "MONDO:0008608": {"MONDO:0008608", "MONDO:0700126"},
        "MONDO:0007479": {"MONDO:0007479"},
        "UMLS:C0432231": {"UMLS:C0432231"},
        "MONDO:0005148": {"MONDO:0005148"},
        "MONDO:0000001": {"MONDO:0000001"},
    }


# blocklist_coverage() and coverage_summary()


@pytest.fixture
def coverage(tmp_path):
    filter_file = tmp_path / "obsolete_synonyms.yaml"
    filter_file.write_text(FILTER_YAML)
    build = write_build(tmp_path / "build")
    db = duckdb.connect()
    report = report_build(build, SynonymFilter(filter_file), ancestors_of, db)
    return blocklist_coverage(build, expand_blocklist(ENTRIES, descendants_of), report, db)


def test_coverage_says_what_becomes_of_each_blocked_curie(coverage):
    """Should give every blocked CURIE its clique in the build and what the filter does to that clique,
    or say it isn't in the build."""
    assert coverage == [
        CurieCoverage("MONDO:0008608", "MONDO:0008608", "Disease", "MONDO:0008608", "names_removed"),
        CurieCoverage("MONDO:0008608", "MONDO:0700126", "", "", "absent"),
        CurieCoverage("MONDO:0007479", "MONDO:0007479", "Disease", "MONDO:0007479", "hidden"),
        CurieCoverage("UMLS:C0432231", "UMLS:C0432231", "Disease", "MONDO:0008098", "renamed"),
        CurieCoverage("MONDO:0005148", "MONDO:0005148", "Disease", "MONDO:0005148", "untouched"),
        CurieCoverage("MONDO:0000001", "MONDO:0000001", "", "", "absent"),
    ]


def test_summary_counts_each_entry(coverage):
    """Should give one row per entry, in the blocklist's order, counting its CURIEs and their cliques by outcome."""
    rows = coverage_summary(ENTRIES, coverage)
    assert [row["entry"] for row in rows] == [entry.curie for entry in ENTRIES]
    assert rows[0] == {
        "entry": "MONDO:0008608",
        "label": "Down syndrome",
        "include_subclasses": True,
        "curies": 2,
        "in_build": 1,
        "not_leader": 0,
        "cliques": 1,
        "untouched": 0,
        "names_removed": 1,
        "renamed": 0,
        "hidden": 0,
    }
    assert (rows[2]["in_build"], rows[2]["not_leader"], rows[2]["renamed"]) == (1, 1, 1)
    assert (rows[4]["curies"], rows[4]["in_build"], rows[4]["cliques"]) == (1, 0, 0)
