"""``babel-synonym-filter-report`` — what would the synonym filter remove from this build?

Argument parsing and file writing only. :mod:`src.synonyms.report` works out what
``input_data/obsolete_synonyms.yaml`` does to each clique of a finished build, and
:mod:`src.synonyms.blocklist` measures a CURIE blocklist against that.

Invocation::

    uv run babel-synonym-filter-report --build-dir babel_outputs --out data/synonym-filter-report
    uv run babel-synonym-filter-report --build-dir <build> --out <dir> --blocklist blocklist.yaml

``--build-dir`` is a build directory holding ``duckdb/parquet/filename=<Compendium>/``. Run this
before adding an entry to the filter file, and again after, and read ``names.tsv``.

Written to ``--out`` (tab-separated, sorted, so two runs diff cleanly):

- ``entries.tsv``: one row per filter entry — names removed, and cliques touched, renamed and hidden.
- ``cliques.tsv``: one row per clique the filter touches, with its outcome (``names_removed``,
  ``renamed`` or ``hidden``; see :func:`src.synonyms.report.clique_outcome`).
- ``names.tsv``: every name the filter takes out of a synonym file, and the entry that took it.

With ``--blocklist`` (a YAML ``block:`` mapping or a text list of CURIEs; see
:func:`src.synonyms.blocklist.read_blocklist`), each entry is expanded to its subclasses from
UberGraph, which needs the network, and two more files are written:

- ``blocklist.tsv``: one row per blocklist entry — its CURIEs, how many the build has, how many are
  not clique leaders, and their cliques by outcome.
- ``blocklist_curies.tsv``: one row per blocked CURIE, with its clique and that clique's outcome.

See ``docs/tools/SynonymFilterReport.md``.
"""

import argparse
import csv
import dataclasses
import pathlib

from src.node import NodeFactory
from src.synonyms.blocklist import blocklist_coverage, coverage_summary, expand_blocklist, read_blocklist
from src.synonyms.filter import SynonymFilter
from src.synonyms.report import entry_summary, report_build
from src.ubergraph import UberGraph
from src.util import get_config, get_logger, get_repo_root
from src.utils.duckdb_setup import connect_duckdb

logger = get_logger(__name__)


def biolink_ancestors():
    """Return a function mapping a Biolink type to its ancestors, as the build's NodeFactory does."""
    return NodeFactory(None, get_config()["biolink_version"]).get_ancestors


def ubergraph_descendants():
    """Return a function mapping a CURIE to its subclasses' CURIEs in UberGraph."""
    ubergraph = UberGraph()
    return lambda curie: [row["descendent"] for row in ubergraph.get_subclasses_of(curie)]


def write_tsv(path, rows, columns):
    """Write dict rows as a tab-separated file with LF line endings, so the output is byte-stable."""
    with open(path, "w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=columns, delimiter="\t", lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def _as_rows(records):
    """Turn dataclass records into dict rows, joining a tuple field with '|'."""
    rows = [dataclasses.asdict(record) for record in records]
    for row in rows:
        for key, value in row.items():
            if isinstance(value, tuple):
                row[key] = " | ".join(value)
    return rows


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Report what the synonym filter would remove from a finished build.",
    )
    parser.add_argument("--build-dir", required=True, help="Build directory holding duckdb/parquet/.")
    parser.add_argument("--out", required=True, help="Directory to write the report's TSV files to.")
    parser.add_argument(
        "--filter-file",
        default=str(get_repo_root() / "input_data" / "obsolete_synonyms.yaml"),
        help="Filter file to report on (default: this checkout's input_data/obsolete_synonyms.yaml).",
    )
    parser.add_argument(
        "--blocklist",
        help="A CURIE blocklist to measure against the filter: a YAML `block:` mapping or a text list of CURIEs.",
    )
    args = parser.parse_args(argv)

    out = pathlib.Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    synonym_filter = SynonymFilter(pathlib.Path(args.filter_file))

    with connect_duckdb(":memory:") as db:
        report = report_build(args.build_dir, synonym_filter, biolink_ancestors(), db)
        entries = entry_summary(report, synonym_filter)
        write_tsv(out / "entries.tsv", entries, list(entries[0]) if entries else ["entry"])
        clique_columns = [field.name for field in dataclasses.fields(report.cliques[0])] if report.cliques else []
        write_tsv(out / "cliques.tsv", _as_rows(report.cliques), clique_columns or ["clique_leader"])
        name_columns = [field.name for field in dataclasses.fields(report.names[0])] if report.names else []
        write_tsv(out / "names.tsv", _as_rows(report.names), name_columns or ["name"])

        print(f"Scanned: {', '.join(report.scanned) or 'nothing'}")
        for compendium, reason in report.skipped.items():
            print(f"Skipped {compendium}: {reason}")
        print("names_removed\tcliques\trenamed\thidden\tentry")
        for row in entries:
            print(f"{row['names_removed']}\t{row['cliques']}\t{row['renamed']}\t{row['hidden']}\t{row['entry']}")
        outcomes = [clique.outcome for clique in report.cliques]
        print(
            f"Total: {len(report.names):,} names removed from {len(report.cliques):,} cliques "
            f"({outcomes.count('renamed'):,} renamed, {outcomes.count('hidden'):,} hidden)."
        )

        if args.blocklist:
            blocklist = read_blocklist(args.blocklist)
            coverage = blocklist_coverage(
                args.build_dir, expand_blocklist(blocklist, ubergraph_descendants()), report, db
            )
            summary = coverage_summary(blocklist, coverage)
            write_tsv(out / "blocklist.tsv", summary, list(summary[0]) if summary else ["entry"])
            write_tsv(
                out / "blocklist_curies.tsv",
                _as_rows(coverage),
                ["entry", "curie", "compendium", "clique_leader", "outcome"],
            )
            curie_outcomes = {}
            for row in coverage:
                curie_outcomes.setdefault(row.curie, row.outcome)
            counts = {
                outcome: list(curie_outcomes.values()).count(outcome)
                for outcome in sorted(set(curie_outcomes.values()))
            }
            print(f"Blocklist: {len(blocklist):,} entries, {len(curie_outcomes):,} CURIEs: {counts}")
    print(f"Wrote {out}/")
