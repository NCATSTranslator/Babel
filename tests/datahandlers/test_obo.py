"""Unit tests for src/datahandlers/obo.py that don't require network access."""

import json

import pytest

from src.datahandlers import obo
from tests.conftest import assert_synonyms_file_valid


class _FakeUberGraph:
    """Stand-in for src.ubergraph.UberGraph returning fixed synonyms, labels, descriptions and deprecated CURIEs."""

    def __init__(self, synonyms=(), labels=(), descriptions=(), deprecated=()):
        self._synonyms = list(synonyms)
        self._labels = [{"iri": curie, "label": label} for curie, label in labels]
        self._descriptions = [{"iri": curie, "description": text} for curie, text in descriptions]
        self._deprecated = set(deprecated)

    def get_all_synonyms(self):
        return self._synonyms

    def get_all_labels(self):
        return self._labels

    def get_all_descriptions(self):
        return self._descriptions

    def get_deprecated_curies(self):
        return self._deprecated


def _deprecated_file(tmp_path, curies=("GO:0000005",)):
    """Write a deprecated-CURIEs file the way obo.pull_uber_deprecated() does, and return its path.

    The default lists a deprecated GO term no fixture uses, since obo.read_deprecated() refuses an empty file.
    """
    path = tmp_path / "deprecated"
    path.write_text("".join(f"{curie}\n" for curie in curies))
    return str(path)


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

    obo.pull_uber_labels(str(common_file), [str(chebi_labels_file)], _deprecated_file(tmp_path))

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

    obo.pull_uber_synonyms(str(common_file), [str(mp_synonyms_file)], _deprecated_file(tmp_path))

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
    obo.pull_uber_synonyms(str(common_file), [], _deprecated_file(tmp_path))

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
        obo.pull_uber_synonyms(str(common_file), [str(mp_synonyms_file)], _deprecated_file(tmp_path))

    assert not mp_synonyms_file.exists()


# ---------------------------------------------------------------------------
# Deprecated terms (#1039)
# ---------------------------------------------------------------------------

# Labels, synonyms and descriptions as UberGraph serves them for three deprecated HP terms and one live one.
# HP:0007757 has a label only, so the synonym and description tests use HP:0000547 and HP:0031533, the deprecated HP
# terms that have one.
_DEPRECATED_HP = "HP:0007757"  # "obsolete Hypoplasia of choroid"
_LIVE_HP = "HP:0000478"  # "Abnormality of the eye"


@pytest.mark.unit
def test_pull_uber_deprecated_writes_sorted_curies(tmp_path, monkeypatch):
    """The deprecated file is one CURIE per line, sorted, so a rerun diffs cleanly."""
    monkeypatch.setattr(obo, "MIN_DEPRECATED_CURIES", 2)
    monkeypatch.setattr(obo, "UberGraph", lambda: _FakeUberGraph(deprecated={"HP:0007757", "GO:0000005"}))
    out = tmp_path / "deprecated"
    obo.pull_uber_deprecated(str(out))
    assert out.read_text() == "GO:0000005\nHP:0007757\n"


@pytest.mark.unit
def test_pull_uber_deprecated_raises_below_floor(tmp_path, monkeypatch):
    """A short answer from UberGraph fails the download instead of writing a file that would filter nothing."""
    monkeypatch.setattr(obo, "MIN_DEPRECATED_CURIES", 2)
    monkeypatch.setattr(obo, "UberGraph", lambda: _FakeUberGraph(deprecated={"HP:0007757"}))
    out = tmp_path / "deprecated"
    with pytest.raises(RuntimeError, match="MIN_DEPRECATED_CURIES"):
        obo.pull_uber_deprecated(str(out))
    assert not out.exists()


@pytest.mark.unit
def test_read_deprecated_raises_on_empty_file(tmp_path):
    """An empty deprecated file is refused rather than read as "nothing is deprecated"."""
    path = tmp_path / "deprecated"
    path.write_text("")
    with pytest.raises(ValueError, match="no deprecated CURIEs"):
        obo.read_deprecated(str(path))


@pytest.mark.unit
def test_pull_uber_labels_skips_deprecated(tmp_path, monkeypatch):
    """A deprecated term's label is left out of the common file and the per-prefix file alike, so NodeFactory's
    fallback from HP/labels to common/ubergraph/labels can't bring it back."""
    labels = [(_DEPRECATED_HP, "obsolete Hypoplasia of choroid"), (_LIVE_HP, "Abnormality of the eye")]
    monkeypatch.setattr(obo, "UberGraph", lambda: _FakeUberGraph(labels=labels))
    common_file, hp_file = tmp_path / "labels", tmp_path / "HP" / "labels"
    obo.pull_uber_labels(str(common_file), [str(hp_file)], _deprecated_file(tmp_path, [_DEPRECATED_HP]))
    assert common_file.read_text() == f"{_LIVE_HP}\tAbnormality of the eye\n"
    assert hp_file.read_text() == f"{_LIVE_HP}\tAbnormality of the eye\n"


@pytest.mark.unit
def test_pull_uber_synonyms_skips_deprecated(tmp_path, monkeypatch):
    """A deprecated term's synonyms are left out of every synonyms file."""
    exact = "http://www.geneontology.org/formats/oboInOwl#hasExactSynonym"
    synonyms = [("HP:0000547", exact, "Retinotapetal degeneration"), (_LIVE_HP, exact, "Abnormal eye")]
    monkeypatch.setattr(obo, "UberGraph", lambda: _FakeUberGraph(synonyms=synonyms))
    common_file, hp_file = tmp_path / "synonyms.jsonl", tmp_path / "HP" / "synonyms"
    obo.pull_uber_synonyms(str(common_file), [str(hp_file)], _deprecated_file(tmp_path, ["HP:0000547"]))
    assert [json.loads(line)["curie"] for line in common_file.read_text().splitlines()] == [_LIVE_HP]
    assert [cols[0] for cols in assert_synonyms_file_valid(str(hp_file))] == [_LIVE_HP]


@pytest.mark.unit
def test_pull_uber_descriptions_skips_deprecated(tmp_path, monkeypatch):
    """A deprecated term's description is left out too."""
    descriptions = [
        (
            "HP:0031533",
            "Deposits accumulating between the retinal pigment epithelium and Bruch's membrane and that are "
            "distributed in multiple foci.",
        ),
        (_LIVE_HP, "Any abnormality of the eye, including location, spacing, and intraocular abnormalities."),
    ]
    monkeypatch.setattr(obo, "UberGraph", lambda: _FakeUberGraph(descriptions=descriptions))
    out = tmp_path / "descriptions.jsonl"
    obo.pull_uber_descriptions(str(out), _deprecated_file(tmp_path, ["HP:0031533"]))
    assert [json.loads(line)["curie"] for line in out.read_text().splitlines()] == [_LIVE_HP]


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
