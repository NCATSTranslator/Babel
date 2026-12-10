"""Tests for SAPBERT training-data export."""

import gzip
import itertools
import json

import pytest

from src.exporters import sapbert
from src.exporters.sapbert import convert_synonyms_to_sapbert


def _write_synonyms(path, entries):
    with gzip.open(path, "wt", encoding="utf-8") as output:
        for entry in entries:
            output.write(json.dumps(entry) + "\n")


def _read_sapbert_rows(path):
    with gzip.open(path, "rt", encoding="utf-8") as output:
        return [line.rstrip("\n").split("||") for line in output]


@pytest.mark.unit
def test_convert_synonyms_to_sapbert_skips_singleton_preferred_name_pair(tmp_path):
    """A CellLine-style entry whose only name equals its preferred name should not emit term||term."""
    synonym_file = tmp_path / "CellLine.txt.gz"
    sapbert_file = tmp_path / "sapbert" / "CellLine.txt.gz"
    _write_synonyms(
        synonym_file,
        [
            {
                "curie": "CLO:0022591",
                "preferred_name": "GM12814 cell",
                "names": ["GM12814 cell"],
                "types": ["CellLine"],
            }
        ],
    )

    convert_synonyms_to_sapbert(str(synonym_file), str(sapbert_file))

    assert _read_sapbert_rows(sapbert_file) == []


@pytest.mark.unit
def test_convert_synonyms_to_sapbert_keeps_singleton_distinct_from_preferred_name(tmp_path):
    """A one-name entry should still emit a row when the synonym differs from the preferred name."""
    synonym_file = tmp_path / "Disease.txt.gz"
    sapbert_file = tmp_path / "sapbert" / "Disease.txt.gz"
    _write_synonyms(
        synonym_file,
        [
            {
                "curie": "MONDO:0000001",
                "preferred_name": "Preferred Label",
                "names": ["alternate label"],
                "types": ["Disease"],
            }
        ],
    )

    convert_synonyms_to_sapbert(str(synonym_file), str(sapbert_file))

    assert _read_sapbert_rows(sapbert_file) == [
        ["biolink:Disease", "MONDO:0000001", "Preferred Label", "preferred label", "alternate label"]
    ]


@pytest.mark.unit
def test_convert_synonyms_to_sapbert_deduplicates_after_normalization(tmp_path):
    """Names that collapse after lowercasing and pipe cleanup should only contribute distinct pairs."""
    synonym_file = tmp_path / "Example.txt.gz"
    sapbert_file = tmp_path / "sapbert" / "Example.txt.gz"
    _write_synonyms(
        synonym_file,
        [
            {
                "curie": "EXAMPLE:1",
                "preferred_name": "Example Label",
                "names": ["Alpha||Beta", "alpha|beta", "Gamma"],
                "types": ["NamedThing"],
            }
        ],
    )

    convert_synonyms_to_sapbert(str(synonym_file), str(sapbert_file))

    rows = _read_sapbert_rows(sapbert_file)
    assert len(rows) == 1
    assert rows[0][:3] == ["biolink:NamedThing", "EXAMPLE:1", "Example Label"]
    assert set(rows[0][3:]) == {"alpha|beta", "gamma"}


@pytest.mark.unit
def test_convert_synonyms_to_sapbert_skips_singleton_pair_without_lowercasing(tmp_path, monkeypatch):
    """With LOWERCASE_ALL_NAMES off, a lone name identical to the preferred name should still be dropped."""
    monkeypatch.setattr(sapbert, "LOWERCASE_ALL_NAMES", False)
    synonym_file = tmp_path / "CellLine.txt.gz"
    sapbert_file = tmp_path / "sapbert" / "CellLine.txt.gz"
    _write_synonyms(
        synonym_file,
        [
            {
                "curie": "CLO:0022591",
                "preferred_name": "GM12814 cell",
                "names": ["GM12814 cell"],
                "types": ["CellLine"],
            }
        ],
    )

    convert_synonyms_to_sapbert(str(synonym_file), str(sapbert_file))

    assert _read_sapbert_rows(sapbert_file) == []


@pytest.mark.unit
def test_convert_synonyms_to_sapbert_cleans_pipes_in_preferred_name(tmp_path):
    """A preferred name containing '||' should be collapsed to a single pipe so the row keeps five columns."""
    synonym_file = tmp_path / "Example.txt.gz"
    sapbert_file = tmp_path / "sapbert" / "Example.txt.gz"
    _write_synonyms(
        synonym_file,
        [
            {
                "curie": "EXAMPLE:2",
                "preferred_name": "Alpha||Beta",
                "names": ["one", "two"],
                "types": ["NamedThing"],
            }
        ],
    )

    convert_synonyms_to_sapbert(str(synonym_file), str(sapbert_file))

    rows = _read_sapbert_rows(sapbert_file)
    assert len(rows) == 1
    assert rows[0][:3] == ["biolink:NamedThing", "EXAMPLE:2", "Alpha|Beta"]
    assert set(rows[0][3:]) == {"one", "two"}


@pytest.mark.unit
def test_convert_synonyms_to_sapbert_strips_pipes_at_the_ends_of_names(tmp_path):
    """A name or preferred name starting or ending with '|' would run into the '||' delimiter beside it
    ('x|' then '||y' reads 'x|||y', which splits as 'x' and '|y'), so those pipes should be stripped, and a
    name of only pipes and spaces dropped."""
    synonym_file = tmp_path / "Example.txt.gz"
    sapbert_file = tmp_path / "sapbert" / "Example.txt.gz"
    _write_synonyms(
        synonym_file,
        [
            {
                "curie": "EXAMPLE:3",
                "preferred_name": "| Gamma |",
                "names": ["x|", "|y", " | "],
                "types": ["NamedThing"],
            }
        ],
    )

    convert_synonyms_to_sapbert(str(synonym_file), str(sapbert_file))

    rows = _read_sapbert_rows(sapbert_file)
    assert rows == [["biolink:NamedThing", "EXAMPLE:3", "Gamma", "x", "y"]]


@pytest.mark.unit
def test_convert_synonyms_to_sapbert_pairs_names_that_collapse_to_one_with_preferred_name(tmp_path):
    """Names that lower-case to a single value are one distinct name, so the record should be paired
    with its preferred name like any other single-name record rather than yield nothing."""
    synonym_file = tmp_path / "Example.txt.gz"
    sapbert_file = tmp_path / "sapbert" / "Example.txt.gz"
    _write_synonyms(
        synonym_file,
        [
            {
                "curie": "EXAMPLE:4",
                "preferred_name": "Bar",
                "names": ["Foo", "foo", " FOO "],
                "types": ["NamedThing"],
            }
        ],
    )

    convert_synonyms_to_sapbert(str(synonym_file), str(sapbert_file))

    assert _read_sapbert_rows(sapbert_file) == [["biolink:NamedThing", "EXAMPLE:4", "Bar", "bar", "foo"]]


@pytest.mark.unit
def test_convert_synonyms_to_sapbert_deduplicates_pairs_within_biolink_type(tmp_path):
    """The same normalized name pair should be written once per Biolink type across the output file."""
    synonym_file = tmp_path / "Mixed.txt.gz"
    sapbert_file = tmp_path / "sapbert" / "Mixed.txt.gz"
    _write_synonyms(
        synonym_file,
        [
            {
                "curie": "MONDO:0000001",
                "preferred_name": "Disease One",
                "names": ["shared one", "shared two"],
                "types": ["Disease"],
            },
            {
                "curie": "MONDO:0000002",
                "preferred_name": "Disease Two",
                "names": ["shared two", "shared one"],
                "types": ["Disease"],
            },
            {
                "curie": "HP:0000001",
                "preferred_name": "Phenotype One",
                "names": ["shared one", "shared two"],
                "types": ["PhenotypicFeature"],
            },
        ],
    )

    convert_synonyms_to_sapbert(str(synonym_file), str(sapbert_file))

    rows = _read_sapbert_rows(sapbert_file)
    assert len(rows) == 2
    assert rows[0][:3] == ["biolink:Disease", "MONDO:0000001", "Disease One"]
    assert rows[1][:3] == ["biolink:PhenotypicFeature", "HP:0000001", "Phenotype One"]
    assert {frozenset(row[3:]) for row in rows} == {frozenset({"shared one", "shared two"})}


# SYNONYM PAIR SAMPLING


@pytest.mark.unit
def test_sample_name_pairs_returns_every_pair_when_under_the_cap():
    """A clique with fewer pairs than the cap should contribute all of them."""
    names = ["a", "b", "c", "d"]
    assert sorted(sapbert.sample_name_pairs(names, 50, "Disease", set(), seed=None)) == sorted(
        itertools.combinations(names, 2)
    )


@pytest.mark.unit
@pytest.mark.parametrize("count_names", [12, 40, 500])
def test_sample_name_pairs_samples_distinct_pairs_over_the_cap(count_names):
    """Above the cap, both the enumerating and the rejection-sampling branch return distinct real pairs."""
    names = [f"name {i}" for i in range(count_names)]
    name_pairs = sapbert.sample_name_pairs(names, 50, "Disease", set(), seed=None)

    assert len(name_pairs) == 50
    assert len({tuple(sorted(name_pair)) for name_pair in name_pairs}) == 50
    for first, second in name_pairs:
        assert first in names
        assert second in names
        assert first != second


@pytest.mark.unit
@pytest.mark.parametrize("count_names", [12, 40, 500])
def test_sample_name_pairs_keeps_drawing_past_already_written_pairs(count_names):
    """A clique overlapping an earlier one should still fill the cap, not stop short at rejected draws."""
    names = [f"name {i}" for i in range(count_names)]
    # Mark four fifths of the clique's pairs as already written out.
    all_pairs = list(itertools.combinations(names, 2))
    seen_pairs = {sapbert.pair_key("Disease", pair) for pair in all_pairs[: len(all_pairs) * 4 // 5]}

    # Unseeded on purpose: at 40 names this falls short of the cap in ~0.9% of draws (issue #1087),
    # and a seed would hide that rather than fix it. Seed it once #1087 is fixed.
    name_pairs = sapbert.sample_name_pairs(names, 50, "Disease", seen_pairs, seed=None)

    # A 12-name clique has only 14 unwritten pairs left to give; the larger two can fill the cap.
    assert len(name_pairs) == min(50, len(all_pairs) - len(seen_pairs))
    assert not [pair for pair in name_pairs if sapbert.pair_key("Disease", pair) in seen_pairs]


@pytest.mark.unit
def test_sample_name_pairs_gives_up_when_almost_every_pair_is_written():
    """When the draw budget runs out, the sampler should return what it found rather than spin."""
    names = [f"name {i}" for i in range(500)]
    all_pairs = list(itertools.combinations(names, 2))
    # Leave a single pair undrawn: 8 * 50 draws out of 124,750 pairs will almost never find it.
    seen_pairs = {sapbert.pair_key("Disease", pair) for pair in all_pairs[1:]}

    name_pairs = sapbert.sample_name_pairs(names, 50, "Disease", seen_pairs, seed=None)

    assert len(name_pairs) < 50


@pytest.mark.unit
def test_remove_excluded_training_files_deletes_only_excluded_leftovers(tmp_path):
    """An excluded file left by an earlier export should be deleted, and every other file kept."""
    for filename in ("Gene.txt.gz", "GeneProteinConflated.txt.gz", "done"):
        (tmp_path / filename).write_text("x")

    removed = sapbert.remove_excluded_training_files(str(tmp_path), ["GeneProteinConflated.txt", "Missing.txt"])

    assert removed == [str(tmp_path / "GeneProteinConflated.txt.gz")]
    assert sorted(path.name for path in tmp_path.iterdir()) == ["Gene.txt.gz", "done"]


# REPRODUCIBILITY (issue #1266)


def _sampled_entry(curie, biolink_type, count_names):
    """A synthetic record with enough names that its 50 pairs must be sampled."""
    return {
        "curie": curie,
        "preferred_name": f"{curie} name",
        "names": [f"{curie} synonym {i}" for i in range(count_names)],
        "types": [biolink_type],
    }


@pytest.mark.unit
def test_convert_synonyms_to_sapbert_is_byte_identical_across_runs(tmp_path):
    """Two exports of one synonyms file should write the same bytes, through both sampling branches."""
    synonym_file = tmp_path / "Disease.txt.gz"
    # 12 names (66 pairs) take the enumerate-then-sample branch, 40 names (780) the rejection one.
    _write_synonyms(synonym_file, [_sampled_entry("MONDO:1", "Disease", 12), _sampled_entry("MONDO:2", "Disease", 40)])

    sapbert_files = [tmp_path / run / "Disease.txt.gz" for run in ("first", "second")]
    for sapbert_file in sapbert_files:
        convert_synonyms_to_sapbert(str(synonym_file), str(sapbert_file))

    assert len(_read_sapbert_rows(sapbert_files[0])) == 100
    assert sapbert_files[0].read_bytes() == sapbert_files[1].read_bytes()
    # Both runs finish within the same second, so the comparison above can't see a write time in the
    # gzip header; check its MTIME field (bytes 4-7, RFC 1952) is zero directly.
    assert sapbert_files[0].read_bytes()[4:8] == bytes(4)


@pytest.mark.unit
def test_convert_synonyms_to_sapbert_draws_the_same_pairs_wherever_a_record_sits(tmp_path):
    """
    A record's sampled pairs should not depend on which records come before it in the file, as long as
    none of them already wrote one of its pairs: the records here have different Biolink types, so their
    seen_pairs digests never overlap. A record of the same type sharing names would change the draw.
    """
    first, second = _sampled_entry("MONDO:1", "Disease", 40), _sampled_entry("HP:1", "PhenotypicFeature", 40)
    rows_by_order = []
    for order, entries in (("forward", [first, second]), ("reversed", [second, first])):
        synonym_file = tmp_path / order / "Mixed.txt.gz"
        synonym_file.parent.mkdir()
        _write_synonyms(synonym_file, entries)
        sapbert_file = tmp_path / order / "sapbert.txt.gz"
        convert_synonyms_to_sapbert(str(synonym_file), str(sapbert_file))
        rows_by_order.append(sorted(row for row in _read_sapbert_rows(sapbert_file) if row[1] == "MONDO:1"))

    assert len(rows_by_order[0]) == 50
    assert rows_by_order[0] == rows_by_order[1]


@pytest.mark.unit
def test_pair_key_is_stable_across_processes():
    """pair_key() should give a fixed digest, so it cannot be the per-process salted built-in hash()."""
    assert sapbert.pair_key("Disease", ("heart attack", "myocardial infarction")) == 4398428746030831938
    assert sapbert.pair_key("Disease", ("myocardial infarction", "heart attack")) == 4398428746030831938
    assert sapbert.pair_key("PhenotypicFeature", ("heart attack", "myocardial infarction")) != 4398428746030831938
