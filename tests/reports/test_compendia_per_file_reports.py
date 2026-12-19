"""
Unit tests for src/reports/compendia_per_file_reports.py: the per-compendium content report and the
build-wide summary that adds them up.
"""

import json

import pytest

from src.reports.compendia_per_file_reports import (
    generate_content_report_for_compendium,
    summarize_content_report_for_compendia,
)


def _write_compendium(path, cliques):
    """Write cliques as a compendium JSONL file, one clique per line, identifiers in the given order."""
    with open(path, "w") as f:
        for clique_type, curies in cliques:
            record = {"type": clique_type, "identifiers": [{"i": curie} for curie in curies]}
            f.write(json.dumps(record) + "\n")


# PREFERRED PREFIX COUNTS


@pytest.mark.unit
def test_count_by_preferred_prefix_counts_each_clique_by_its_first_identifier(tmp_path):
    """Each clique should be counted once, under the prefix of identifiers[0] (its preferred CURIE),
    however many CURIEs of other prefixes it holds; count_by_prefix should still count every CURIE."""
    compendium = tmp_path / "Protein.txt"
    _write_compendium(
        compendium,
        [
            ("biolink:Protein", ["UniProtKB:P1", "PR:P1", "ENSEMBL:ENSP1"]),
            ("biolink:Protein", ["UniProtKB:P2"]),
            ("biolink:Protein", ["ENSEMBL:ENSP3", "UMLS:C3"]),
            ("biolink:Protein", ["PR:P4", "UMLS:C4"]),
        ],
    )
    report_path = tmp_path / "Protein.json"
    generate_content_report_for_compendium(str(compendium), str(report_path))
    report = json.loads(report_path.read_text())

    assert report["count_by_preferred_prefix"] == {"UniProtKB": 2, "ENSEMBL": 1, "PR": 1}
    assert sum(report["count_by_preferred_prefix"].values()) == report["counters"]["clique_count"]
    assert report["count_by_prefix"] == {"UniProtKB": 2, "PR": 2, "ENSEMBL": 2, "UMLS": 2}


@pytest.mark.unit
def test_count_by_preferred_prefix_counts_a_clique_without_identifiers_under_empty_string(tmp_path):
    """A clique with no identifiers should be counted under "" rather than skipped, so the
    preferred-prefix counts still add up to clique_count."""
    compendium = tmp_path / "Odd.txt"
    _write_compendium(compendium, [("biolink:Gene", ["NCBIGene:1"]), ("biolink:Gene", [])])
    report_path = tmp_path / "Odd.json"
    generate_content_report_for_compendium(str(compendium), str(report_path))
    report = json.loads(report_path.read_text())

    assert report["count_by_preferred_prefix"] == {"NCBIGene": 1, "": 1}


@pytest.mark.unit
def test_summary_adds_up_preferred_prefixes_across_files(tmp_path):
    """The summary's preferred_prefixes should be the per-prefix sum over every per-file report."""
    report_paths = []
    for name, cliques in [
        ("Gene", [("biolink:Gene", ["NCBIGene:1", "ENSEMBL:ENSG1"]), ("biolink:Gene", ["ENSEMBL:ENSG2"])]),
        ("Protein", [("biolink:Protein", ["ENSEMBL:ENSP3"]), ("biolink:Protein", ["UniProtKB:P4"])]),
    ]:
        compendium = tmp_path / f"{name}.txt"
        _write_compendium(compendium, cliques)
        report_path = tmp_path / f"{name}.json"
        generate_content_report_for_compendium(str(compendium), str(report_path))
        report_paths.append(str(report_path))

    summary_path = tmp_path / "summary.json"
    summarize_content_report_for_compendia(report_paths, str(summary_path))
    summary = json.loads(summary_path.read_text())

    assert summary["preferred_prefixes"] == {"NCBIGene": 1, "ENSEMBL": 2, "UniProtKB": 1}


@pytest.mark.unit
def test_summary_raises_on_a_report_without_preferred_prefix_counts(tmp_path):
    """A per-file report written before count_by_preferred_prefix existed should make the summary
    raise, naming the report, rather than leave its cliques out of the totals."""
    stale = tmp_path / "Stale.json"
    stale.write_text(json.dumps({"count_lines": 1, "count_by_biolink_type": {}, "count_by_prefix": {}, "counters": {}}))
    with pytest.raises(ValueError, match="Stale.json"):
        summarize_content_report_for_compendia([str(stale)], str(tmp_path / "summary.json"))
