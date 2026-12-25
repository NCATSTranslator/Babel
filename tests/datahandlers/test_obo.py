"""Unit tests for src/datahandlers/obo.py that don't require network access."""

import json

import pytest

from src.datahandlers import obo
from tests.conftest import assert_synonyms_file_valid


class _FakeUberGraph:
    """Stand-in for src.ubergraph.UberGraph returning a fixed synonym or label set."""

    def __init__(self, synonyms=(), labels=()):
        self._synonyms = synonyms
        self._labels = labels

    def get_all_synonyms(self):
        return self._synonyms

    def get_all_labels(self):
        return [{"iri": iri, "label": label} for iri, label in self._labels]


# ---------------------------------------------------------------------------
# pull_uber_labels
# ---------------------------------------------------------------------------


@pytest.mark.unit
def test_pull_uber_labels_drops_blank_nodes(tmp_path, monkeypatch):
    """UberGraph.get_all_labels() passes blank nodes on as they are (t27502167, with no colon), so
    pull_uber_labels() must take one as its own prefix and drop it, not raise as Text.get_prefix() would."""
    labels = [("CHEBI:15377", "water"), ("t27502167", "a blank node"), ("ro:0000001", "ignored")]
    monkeypatch.setattr(obo, "UberGraph", lambda: _FakeUberGraph(labels=labels))
    common_file = tmp_path / "labels"
    chebi_labels_file = tmp_path / "CHEBI" / "labels"

    obo.pull_uber_labels(str(common_file), [str(chebi_labels_file)])

    assert common_file.read_text() == "CHEBI:15377\twater\n"
    assert chebi_labels_file.read_text() == "CHEBI:15377\twater\n"


# ---------------------------------------------------------------------------
# pull_uber_synonyms
# ---------------------------------------------------------------------------


@pytest.mark.unit
def test_pull_uber_synonyms_groups_by_prefix_not_curie(tmp_path, monkeypatch):
    """Regression test: pull_uber_synonyms() used to key its internal dict by full CURIE
    (e.g. "MP:0000002"), so `prefix in ldict` (prefix == "MP") was always False and every
    per-prefix synonyms file came out empty -- even though the common file and UberGraph
    itself had the data. Grouping by prefix should make both the common file and the
    per-prefix file contain the right rows, the latter with the 3 columns
    SynonymFactory.load_synonyms() expects."""
    synonyms = [
        ("MP:0000002", "hasExactSynonym", "Anatomy"),
        ("MP:0000005", "hasExactSynonym", "increased brown fat"),
        ("GO:0000001", "hasExactSynonym", "mitochondrion inheritance"),
    ]
    monkeypatch.setattr(obo, "UberGraph", lambda: _FakeUberGraph(synonyms=synonyms))

    common_file = tmp_path / "common_synonyms.jsonl"
    mp_synonyms_file = tmp_path / "MP" / "synonyms"

    obo.pull_uber_synonyms(str(common_file), [str(mp_synonyms_file)])

    common_rows = [json.loads(line) for line in common_file.read_text().splitlines()]
    assert {row["curie"] for row in common_rows} == {"MP:0000002", "MP:0000005", "GO:0000001"}

    mp_rows = assert_synonyms_file_valid(str(mp_synonyms_file))
    assert len(mp_rows) == 2
    assert all(cols[0].startswith("MP:") for cols in mp_rows)


@pytest.mark.unit
def test_pull_uber_synonyms_skips_non_ontology_prefixes(tmp_path, monkeypatch):
    """Results that aren't real ontology CURIEs -- bare IRIs, the `ro` and `t...` prefixes,
    and anything containing '#' -- should be dropped from the common synonyms file rather
    than written out as bogus identifiers."""
    synonyms = [
        ("CHEBI:15377", "hasExactSynonym", "water"),
        ("http://example.org/x", "hasExactSynonym", "ignored"),
        ("ro:0000001", "hasExactSynonym", "ignored"),
        ("t123:456", "hasExactSynonym", "ignored"),
        ("foo#bar:1", "hasExactSynonym", "ignored"),
        ("no_colon_here", "hasExactSynonym", "ignored"),
    ]
    monkeypatch.setattr(obo, "UberGraph", lambda: _FakeUberGraph(synonyms=synonyms))

    common_file = tmp_path / "common_synonyms.jsonl"
    obo.pull_uber_synonyms(str(common_file), [])

    common_rows = [json.loads(line) for line in common_file.read_text().splitlines()]
    assert [row["curie"] for row in common_rows] == ["CHEBI:15377"]


@pytest.mark.unit
def test_pull_uber_synonyms_raises_for_missing_prefix(tmp_path, monkeypatch):
    """Every prefix we generate a per-prefix file for is a large OBO ontology that certainly has
    synonyms, so a prefix missing from the UberGraph results means the download or our filtering
    broke. pull_uber_synonyms() should raise (as pull_uber_labels() does) rather than leave an
    empty file behind for the rest of the build to consume."""
    monkeypatch.setattr(obo, "UberGraph", lambda: _FakeUberGraph(synonyms=[("GO:0000001", "hasExactSynonym", "foo")]))

    common_file = tmp_path / "common_synonyms.jsonl"
    mp_synonyms_file = tmp_path / "MP" / "synonyms"

    with pytest.raises(ValueError, match="MP"):
        obo.pull_uber_synonyms(str(common_file), [str(mp_synonyms_file)])

    assert not mp_synonyms_file.exists()


# ---------------------------------------------------------------------------
# Plant Ontology synonym tags
# ---------------------------------------------------------------------------

# Synonym strings copied verbatim from UberGraph, with the PO term each one is on.
PO_SYNONYM_CASES = [
    ("wood (exact)", "wood"),  # PO:0005848 "secondary xylem"
    ("portion of secondary xylem tissue (exact)", "portion of secondary xylem tissue"),  # PO:0005848
    ("macrostrobili (related, plural)", "macrostrobili"),  # PO:0005032 "megasporangiate strobilus"
    ("megastrobili  (related, plural)", "megastrobili"),  # PO:0005032; two spaces before the tag
    ("xilema secundario (Spanish, exact)", None),  # PO:0005848
    ("二次木部 (Japanese, exact)", None),  # PO:0005848
    ("frucht (exact, German)", None),  # PO:0009001 "fruit"; language second
    ("cono (Spanish, exact) (related)", None),  # PO:0025083; two tags, the language in the inner one
    ("葉の葉肉 (Japanese, exact)  (exact)", None),  # PO:0005645
    ("panzerbeere (broad, German) (broad)", None),  # PO:0030111
    ("PO:0025265", "PO:0025265"),  # PO:0025265; the one PO synonym with no tag at all
]


@pytest.mark.unit
@pytest.mark.parametrize(("synonym", "expected"), PO_SYNONYM_CASES)
def test_clean_po_synonym(synonym, expected):
    """clean_po_synonym() should strip a scope tag, return None for a translation (whichever of its tags names
    the language), and leave an untagged string alone."""
    assert obo.clean_po_synonym(synonym) == expected


@pytest.mark.unit
def test_clean_po_synonym_keeps_a_parenthetical_that_is_not_a_tag():
    """A trailing parenthetical with any word outside PO's tag vocabulary is part of the name, so it should
    be kept when the tag after it goes. docs/sources/PO/synonyms/tag_counts.json lists all ten such names."""
    # PO:0007003, verbatim from UberGraph.
    assert obo.clean_po_synonym("3.4 late vegetative (maize) (narrow)") == "3.4 late vegetative (maize)"


@pytest.mark.unit
def test_clean_po_synonym_strips_every_scope_tag():
    """Every trailing scope tag should go. All of PO's doubly tagged synonyms are translations, so this string
    is made up to pin the behaviour for an English one."""
    assert obo.clean_po_synonym("wood (exact) (related)") == "wood"


@pytest.mark.unit
def test_pull_uber_synonyms_cleans_po_and_only_po(tmp_path, monkeypatch):
    """pull_uber_synonyms() should write PO synonyms without their tags and without translations, in both
    the common file and the per-prefix file, and should leave another ontology's parentheticals alone."""
    synonyms = [
        ("PO:0005848", "hasExactSynonym", "wood (exact)"),
        ("PO:0005848", "hasExactSynonym", "xilema secundario (Spanish, exact)"),
        ("GO:0000001", "hasExactSynonym", "mitochondrial inheritance (exact)"),
    ]
    monkeypatch.setattr(obo, "UberGraph", lambda: _FakeUberGraph(synonyms))
    common_file = tmp_path / "common_synonyms.jsonl"
    po_synonyms_file = tmp_path / "PO" / "synonyms"

    obo.pull_uber_synonyms(str(common_file), [str(po_synonyms_file)])

    common = {(row["curie"], row["synonym"]) for row in map(json.loads, common_file.read_text().splitlines())}
    assert common == {("PO:0005848", "wood"), ("GO:0000001", "mitochondrial inheritance (exact)")}
    assert po_synonyms_file.read_text() == "PO:0005848\thasExactSynonym\twood\n"


# ---------------------------------------------------------------------------
# write_obo_ids
# ---------------------------------------------------------------------------


class _FakeSubclassUberGraph:
    """Stand-in for src.ubergraph.UberGraph returning a fixed subclass closure per root.

    Like the real redundant graph, each root's closure includes the root itself and can cross into
    other ontologies (CL:0000000 "cell" has UBERON superclasses, so UBERON roots reach CL terms).
    """

    def __init__(self, closures):
        self._closures = closures

    def get_subclasses_of(self, iri):
        return [{"descendent": curie} for curie in self._closures.get(iri, [])]


@pytest.mark.unit
def test_write_obo_ids_keeps_every_root_prefix(tmp_path, monkeypatch):
    """Regression test: write_obo_ids() used to keep only descendants with the prefix of the *last*
    root, so a UBERON root followed by a CL root wrote the CL terms and silently dropped every UBERON
    one. Each root's own prefix should be kept, and a prefix no root has (NCBITaxon here) dropped."""
    closures = {
        "UBERON:0001062": ["UBERON:0001062", "UBERON:0000955", "CL:0000540", "NCBITaxon:9606"],
        "CL:0000000": ["CL:0000000", "CL:0000540"],
    }
    monkeypatch.setattr(obo, "UberGraph", lambda: _FakeSubclassUberGraph(closures))
    outfile = tmp_path / "ids"

    obo.write_obo_ids(
        [("UBERON:0001062", "biolink:AnatomicalEntity"), ("CL:0000000", "biolink:Cell")],
        str(outfile),
        ["biolink:Cell", "biolink:AnatomicalEntity"],
    )

    rows = dict(line.split("\t") for line in outfile.read_text().splitlines())
    assert rows == {
        "UBERON:0001062": "biolink:AnatomicalEntity",
        "UBERON:0000955": "biolink:AnatomicalEntity",
        "CL:0000000": "biolink:Cell",
        "CL:0000540": "biolink:Cell",  # under both roots: Cell comes first in ``order``
    }


@pytest.mark.unit
def test_write_obo_ids_prefix_match_needs_the_colon(tmp_path, monkeypatch):
    """The prefix check used to be a bare startswith(), so an NCIT root also kept an "NCITX:" term."""
    closures = {"NCIT:C12219": ["NCIT:C12219", "NCITX:1"]}
    monkeypatch.setattr(obo, "UberGraph", lambda: _FakeSubclassUberGraph(closures))
    outfile = tmp_path / "ids"

    obo.write_obo_ids([("NCIT:C12219", "biolink:AnatomicalEntity")], str(outfile), ["biolink:AnatomicalEntity"])

    assert outfile.read_text() == "NCIT:C12219\tbiolink:AnatomicalEntity\n"


@pytest.mark.unit
def test_write_obo_ids_drops_a_descendant_that_is_not_a_curie(tmp_path, monkeypatch):
    """get_subclasses_of() passes on, as it is, a descendant it can't turn into a CURIE; with no colon,
    it should fail the root-prefix filter rather than raise."""
    closures = {"NCIT:C12219": ["NCIT:C12219", "t27502167"]}
    monkeypatch.setattr(obo, "UberGraph", lambda: _FakeSubclassUberGraph(closures))
    outfile = tmp_path / "ids"

    obo.write_obo_ids([("NCIT:C12219", "biolink:AnatomicalEntity")], str(outfile), ["biolink:AnatomicalEntity"])

    assert outfile.read_text() == "NCIT:C12219\tbiolink:AnatomicalEntity\n"


@pytest.mark.unit
def test_write_obo_ids_applies_exclude(tmp_path, monkeypatch):
    """Every subclass of an excluded CURIE, the CURIE itself included, is left out."""
    closures = {
        "NCIT:C12219": ["NCIT:C12219", "NCIT:C64389", "NCIT:C41631", "NCIT:C12345"],
        "NCIT:C64389": ["NCIT:C64389", "NCIT:C41631"],
    }
    monkeypatch.setattr(obo, "UberGraph", lambda: _FakeSubclassUberGraph(closures))
    outfile = tmp_path / "ids"

    obo.write_obo_ids(
        [("NCIT:C12219", "biolink:AnatomicalEntity")],
        str(outfile),
        ["biolink:AnatomicalEntity"],
        exclude=["NCIT:C64389"],
    )

    assert {line.split("\t")[0] for line in outfile.read_text().splitlines()} == {"NCIT:C12219", "NCIT:C12345"}


@pytest.mark.unit
@pytest.mark.parametrize("irisandtypes", [[], [("not-a-curie", "biolink:AnatomicalEntity")]])
def test_write_obo_ids_rejects_bad_roots(tmp_path, monkeypatch, irisandtypes):
    """An empty root list used to raise NameError from a loop variable read after the loop; it and a
    root that isn't a CURIE now raise ValueError before UberGraph is queried."""
    monkeypatch.setattr(obo, "UberGraph", lambda: pytest.fail("UberGraph should not be queried"))

    with pytest.raises(ValueError):
        obo.write_obo_ids(irisandtypes, str(tmp_path / "ids"), ["biolink:AnatomicalEntity"])
