"""Unit tests for ``src.utils.manual_overrides``: the per-row match tracking for bad-xref lists and
the TSV report every pipeline writes from it."""

import pytest

from src.util import get_repo_root
from src.utils.manual_overrides import (
    REPORT_COLUMNS,
    STATUS_MATCHED,
    STATUS_UNMATCHED,
    BadXrefRows,
    OverrideRow,
    combine_override_reports,
    read_override_report,
    write_override_report,
)

# --- BadXrefRows ---


@pytest.mark.unit
def test_directional_list_drops_only_the_listed_order():
    """A directional list should drop (subject, object) as written and keep the reversed pair."""
    rows = BadXrefRows([("MONDO:1", "SNOMEDCT:2")], source="test", directional=True)

    assert rows.drops("MONDO:1", "SNOMEDCT:2")
    assert not rows.drops("SNOMEDCT:2", "MONDO:1")


@pytest.mark.unit
def test_undirected_list_drops_either_order_and_counts_both():
    """An undirected list should drop the pair whichever way round, counting each match."""
    rows = BadXrefRows([("UBERON:1", "MESH:2")], source="test", directional=False)

    assert rows.drops("UBERON:1", "MESH:2")
    assert rows.drops("MESH:2", "UBERON:1")
    assert rows.report_rows("anatomy") == [OverrideRow("test", "UBERON:1 MESH:2", STATUS_MATCHED, 2, "anatomy")]


@pytest.mark.unit
def test_a_pair_no_concord_row_matched_is_unmatched():
    """A listed pair that no call to drops() named should be reported unmatched with a count of 0."""
    rows = BadXrefRows([("A:1", "B:1"), ("A:2", "B:2")], source="test", directional=True)
    rows.drops("A:1", "B:1")

    assert rows.unmatched() == [("A:2", "B:2")]
    assert sorted(rows.report_rows("p")) == [
        OverrideRow("test", "A:1 B:1", STATUS_MATCHED, 1, "p"),
        OverrideRow("test", "A:2 B:2", STATUS_UNMATCHED, 0, "p"),
    ]


@pytest.mark.unit
def test_a_pair_listed_both_ways_is_reported_once_per_row():
    """An undirected list naming a pair both ways round should report each written row, sharing one count."""
    rows = BadXrefRows([("A:1", "B:1"), ("B:1", "A:1")], source="test", directional=False)
    rows.drops("A:1", "B:1")

    assert len(rows) == 1
    assert sorted(r.row for r in rows.report_rows("p")) == ["A:1 B:1", "B:1 A:1"]
    assert {r.matched for r in rows.report_rows("p")} == {1}


@pytest.mark.unit
def test_instances_do_not_share_counts():
    """Two trackers over the same pairs should count independently, as two impact-report calls must."""
    first = BadXrefRows([("A:1", "B:1")], source="test", directional=True)
    second = BadXrefRows([("A:1", "B:1")], source="test", directional=True)
    first.drops("A:1", "B:1")

    assert second.unmatched() == [("A:1", "B:1")]


@pytest.mark.unit
def test_from_file_names_a_repo_file_relative_to_the_repo_root(tmp_path):
    """A file inside the repo should be named relative to its root, whether given absolute or not,
    so reports from Snakemake (relative paths) and the impact-report CLI (absolute) agree."""
    shipped = get_repo_root() / "input_data" / "mondo_badxrefs.txt"

    assert BadXrefRows.from_file(shipped, directional=True).source == "input_data/mondo_badxrefs.txt"

    elsewhere = tmp_path / "bad.txt"
    elsewhere.write_text("A:1 B:1\n")
    assert BadXrefRows.from_file(elsewhere, directional=True).source == str(elsewhere)


# --- Report files ---


@pytest.mark.unit
def test_report_round_trips_and_combines_sorted(tmp_path):
    """Reports should read back as written, and combining two should give one sorted report."""
    disease = [OverrideRow("input_data/mondo_badxrefs.txt", "MONDO:1 SNOMEDCT:2", STATUS_UNMATCHED, 0, "disease")]
    anatomy = [OverrideRow("input_data/anatomy_badxrefs.txt", "UBERON:1 MESH:2", STATUS_MATCHED, 3, "anatomy")]
    write_override_report(tmp_path / "disease.tsv", disease)
    write_override_report(tmp_path / "anatomy.tsv", anatomy)

    combined = tmp_path / "out" / "manual_overrides.tsv"
    combine_override_reports([tmp_path / "disease.tsv", tmp_path / "anatomy.tsv"], combined)

    assert read_override_report(tmp_path / "disease.tsv") == disease
    assert read_override_report(combined) == anatomy + disease
    assert combined.read_text().splitlines()[0] == "\t".join(REPORT_COLUMNS)


@pytest.mark.unit
def test_an_empty_report_still_has_its_header(tmp_path):
    """A pipeline with nothing to report should still write the header, so the file exists."""
    write_override_report(tmp_path / "empty.tsv", [])

    assert read_override_report(tmp_path / "empty.tsv") == []


@pytest.mark.unit
def test_a_report_with_another_header_is_rejected(tmp_path):
    """A file whose header isn't REPORT_COLUMNS should raise rather than be misread."""
    other = tmp_path / "other.tsv"
    other.write_text("file\trow\n")

    with pytest.raises(ValueError, match="expected header"):
        read_override_report(other)
