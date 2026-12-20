"""Unit tests for the completeness summary in src/assess_compendia.py.

The rows are copied from the 2026jul22 build's reports/disease_completeness.txt and process_completeness.txt, cut
down to a few identifiers each (the count lines are rewritten to match).
"""

import json
import re

import pytest

from src.assess_compendia import (
    COMPLETENESS_REPORT_PIPELINES,
    assess_completeness,
    read_completeness_report,
    summarize_completeness,
)
from tests.conftest import REPO_ROOT, read_tsv

pytestmark = pytest.mark.unit


def _write_report(path, curies, declared=None):
    """Write a report in the shape assess_completeness() writes: a count line, then one identifier per line."""
    count = len(curies) if declared is None else declared
    path.write_text(f"Missing identifiers: {count}\n" + "".join(f"{curie}\n" for curie in curies))
    return str(path)


# READING A REPORT


def test_read_completeness_report_returns_the_listed_identifiers(tmp_path):
    """A report should be read back as its identifiers, and an empty one as an empty list."""
    full = _write_report(tmp_path / "disease_completeness.txt", ["DOID:0050424", "OMIM:126300"])
    empty = _write_report(tmp_path / "anatomy_completeness.txt", [])
    assert read_completeness_report(full) == ["DOID:0050424", "OMIM:126300"]
    assert read_completeness_report(empty) == []


def test_read_completeness_report_raises_on_a_truncated_report(tmp_path):
    """A report listing fewer identifiers than its count line says should raise rather than undercount."""
    truncated = _write_report(tmp_path / "process_completeness.txt", ["UMLS:C0597663"], declared=379)
    with pytest.raises(ValueError, match="says 379 identifiers are missing but lists 1"):
        read_completeness_report(truncated)


def test_read_completeness_report_raises_without_the_count_line(tmp_path):
    """A file that does not start with the count line is not a completeness report and should raise."""
    path = tmp_path / "process_completeness.txt"
    path.write_text("UMLS:C0597663\n")
    with pytest.raises(ValueError, match="does not start with"):
        read_completeness_report(str(path))


def test_a_blank_line_in_an_ids_file_is_not_counted_as_a_missing_identifier(tmp_path):
    """A blank line in an ids file is not an identifier. Counted as one, it made the count line one higher than the
    identifiers the report lists, so read_completeness_report() raised and summarize_completeness failed the build."""
    ids_dir = tmp_path / "ids"
    ids_dir.mkdir()
    (ids_dir / "DOID").write_text("DOID:0050424\tbiolink:Disease\n\nDOID:11086\tbiolink:Disease\n\n")
    compendium = tmp_path / "Disease.txt"
    compendium.write_text(json.dumps({"identifiers": [{"i": "DOID:11086"}]}) + "\n")
    report = tmp_path / "disease_completeness.txt"
    assess_completeness(str(ids_dir), [str(compendium)], str(report))
    assert read_completeness_report(str(report)) == ["DOID:0050424"]


# SUMMARISING


def test_summarize_completeness_counts_by_pipeline_and_prefix(tmp_path):
    """The summary should have a row per (pipeline, prefix), largest count first within a pipeline, a zero row for
    a pipeline with nothing missing, and should return the total."""
    reports = {
        "process": _write_report(tmp_path / "process_completeness.txt", ["UMLS:C0597663", "UMLS:C0600431"]),
        "disease": _write_report(
            tmp_path / "disease_completeness.txt", ["DOID:0050424", "OMIM:126300", "OMIM:131500", "OMIM:138800"]
        ),
        "anatomy": _write_report(tmp_path / "anatomy_completeness.txt", []),
    }
    summary = tmp_path / "completeness_summary.tsv"

    assert summarize_completeness(reports, str(summary)) == 6
    assert read_tsv(summary) == [
        ["pipeline", "prefix", "missing", "examples"],
        ["anatomy", "", "0", ""],
        ["disease", "OMIM", "3", "OMIM:126300 OMIM:131500 OMIM:138800"],
        ["disease", "DOID", "1", "DOID:0050424"],
        ["process", "UMLS", "2", "UMLS:C0597663 UMLS:C0600431"],
    ]


def test_summarize_completeness_spreads_its_examples(tmp_path):
    """With more identifiers than examples, the examples should be spread across the list, not its first few."""
    curies = [f"UMLS:C{n:07d}" for n in range(100)]
    reports = {"process": _write_report(tmp_path / "process_completeness.txt", curies)}
    summary = tmp_path / "completeness_summary.tsv"

    summarize_completeness(reports, str(summary))

    (row,) = read_tsv(summary)[1:]
    assert row[2] == "100"
    assert row[3].split(" ") == ["UMLS:C0000000", "UMLS:C0000020", "UMLS:C0000040", "UMLS:C0000060", "UMLS:C0000080"]


# THE PIPELINE LIST


def test_every_completeness_rule_is_in_the_summary():
    """COMPLETENESS_REPORT_PIPELINES should name exactly the reports the snakefiles' completeness rules write, so
    a pipeline that gains a completeness rule can't be left out of the summary."""
    written = set()
    for snakefile in (REPO_ROOT / "src" / "snakefiles").glob("*.snakefile"):
        for line in snakefile.read_text().splitlines():
            if line.lstrip().startswith("#"):
                continue
            written.update(
                re.findall(r'report_file=config\["output_directory"\] \+ "/reports/(\w+)_completeness\.txt"', line)
            )
    assert written == set(COMPLETENESS_REPORT_PIPELINES)
