"""How much of a full-UMLS build can a UMLS Level 0 build reuse?

A Level 0 build differs from a full build only in what rule download_umls fetches, so every rule that is not
downstream of download_umls produces the same files in both, and ``babel-seed-variant`` lets the second build
inherit them. This script asks Snakemake for the workflow's rule graph, splits the rules into "downstream of the
UMLS download" (rebuilt) and "not" (reused), and, given the ``benchmarks/`` directory of a finished build, adds
up how long each side took there.

The rule split depends only on the snakefiles, so it can be run on any checkout. The times need a finished
build's ``benchmarks/`` directory (one ``<rule>.tsv`` per job, written under ``output_directory``):

    uv run python docs/sources/UMLS/level-0/scripts/variant_rule_reuse.py \\
        --benchmarks-dir <build>/benchmarks --build-name <build> \\
        --output docs/sources/UMLS/level-0/rule-reuse.md

Times are job wall-clock seconds summed over jobs, which is what a build costs in compute, not how long it takes
with jobs running side by side: the elapsed time of a SLURM build is set by its longest chain of rules.
"""

import argparse
import os
import sys
import textwrap
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "..", "..", "..")))

from src.tools.slurm.parse import read_benchmarks  # noqa: E402
from src.util import get_repo_root  # noqa: E402
from src.utils.snakemake_summary import fetch_rulegraph, rules_downstream_of  # noqa: E402

# Benchmark memory is mebibytes (src/tools/slurm/parse.py); reported here in GiB.
MIB_PER_GIB = 1024


def rule_for_benchmark(stem: str, rules: set[str]) -> str | None:
    """The rule a benchmark file belongs to: its stem, or for a wildcard rule the longest rule name it starts with.

    A wildcard rule's benchmark carries the wildcard value after the rule name
    (``export_compendia_to_duckdb_Protein.txt``). None when no current rule matches, as for a rule renamed or
    removed since the build was made.
    """
    if stem in rules:
        return stem
    candidates = [rule for rule in rules if stem.startswith(rule + "_")]
    return max(candidates, key=len) if candidates else None


def wrapped_rule_list(names) -> list[str]:
    """The names as a comma-separated paragraph in backticks, wrapped to the repository's 100-column Markdown width."""
    return textwrap.wrap(", ".join(f"`{name}`" for name in sorted(names)) + ".", width=100, break_on_hyphens=False)


def hours(seconds: float) -> str:
    return f"{seconds / 3600:.1f}"


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--benchmarks-dir", type=Path, help="A finished build's benchmarks/ directory.")
    parser.add_argument("--build-name", default="", help="What to call that build in the report.")
    parser.add_argument("--rerun-from", nargs="+", default=["download_umls"], metavar="RULE")
    parser.add_argument("--top", type=int, default=15, help="How many of the longest jobs to list on each side.")
    parser.add_argument("--output", type=Path, help="Write the Markdown report here rather than to stdout.")
    args = parser.parse_args()

    rules, consumers = fetch_rulegraph(get_repo_root())
    rebuilt = rules_downstream_of(args.rerun_from, consumers)
    reused = rules - rebuilt
    # Rules that take another rule's output. A reused rule that doesn't is a download: its files are kept by
    # anything that reuses the download directory, so they are counted apart from what seeding outputs adds.
    has_producer = {consumer for rule_consumers in consumers.values() for consumer in rule_consumers}
    forced = ", ".join(f"`{rule}`" for rule in args.rerun_from)

    lines = [
        "# What a UMLS Level 0 build reuses from a full build",
        "",
        "<!-- Written by docs/sources/UMLS/level-0/scripts/variant_rule_reuse.py; rerun it rather than editing. -->",
        "",
        f"Of the workflow's {len(rules)} rules, {len(rebuilt)} are downstream of {forced} and are rebuilt by a",
        f"variant build; the other {len(reused)} are not, and `babel-seed-variant` lets the variant inherit their",
        "outputs.",
        "",
        "This split is by rule, and a wildcard rule such as `generate_kgx` counts as rebuilt when any of",
        "its jobs is. `babel-seed-variant` decides file by file, so it also reuses the jobs of those rules",
        "that do not depend on UMLS (`generate_kgx_Publication`): what is reused is at least what this",
        "page counts.",
        "",
    ]

    if args.benchmarks_dir:
        benchmarks = read_benchmarks(args.benchmarks_dir)
        totals = defaultdict(float)
        jobs = defaultdict(list)
        unmatched = []
        for stem, benchmark in benchmarks.items():
            rule = rule_for_benchmark(stem, rules)
            if rule is None:
                unmatched.append((stem, benchmark.seconds))
                continue
            if rule in rebuilt:
                side = "rebuilt"
            elif rule in has_producer:
                side = "reused"
            else:
                side = "downloaded"
            totals[side] += benchmark.seconds
            jobs[side].append((benchmark.seconds, stem, benchmark.max_rss_mb))
        matched_total = sum(totals.values())
        build = f"the {args.build_name} build" if args.build_name else "the benchmarked build"
        lines += [
            f"## Job time in {build}",
            "",
            "Wall-clock time summed over jobs: the compute a build costs, not its elapsed time.",
            "",
            "| | Jobs | Hours | Share |",
            "|---|---:|---:|---:|",
        ]
        sides = (
            ("downloaded", "Reused: rules with no input (downloads)"),
            ("reused", "Reused: built from those downloads"),
            ("rebuilt", "Rebuilt (downstream of the UMLS download)"),
        )
        for side, label in sides:
            share = 100 * totals[side] / matched_total if matched_total else 0
            lines.append(f"| {label} | {len(jobs[side])} | {hours(totals[side])} | {share:.0f}% |")
        lines += [
            "",
            "The first row is what any second build keeps by reusing the download directory, with or",
            "without `babel-seed-variant`. The second row is what seeding the output directory adds.",
            "",
        ]
        for side, label in (("reused", "reused, non-download"), ("rebuilt", "rebuilt")):
            lines += [
                f"### Longest {label} jobs",
                "",
                "| Job | Hours | Peak memory (GiB) |",
                "|---|---:|---:|",
            ]
            for seconds, stem, max_rss_mib in sorted(jobs[side], reverse=True)[: args.top]:
                lines.append(f"| `{stem}` | {hours(seconds)} | {max_rss_mib / MIB_PER_GIB:.0f} |")
            lines.append("")
        if unmatched:
            unmatched_seconds = sum(seconds for _, seconds in unmatched)
            lines += [
                "### Benchmarks with no current rule",
                "",
                f"{len(unmatched)} benchmark files ({hours(unmatched_seconds)} hours) name no rule in the current",
                "workflow, because the rule was renamed or removed after that build. They are in neither total:",
                "",
                *wrapped_rule_list(stem for stem, _ in unmatched),
                "",
            ]

    lines += [
        "## Rules",
        "",
        "### Reused",
        "",
        *wrapped_rule_list(reused),
        "",
        "### Rebuilt",
        "",
        *wrapped_rule_list(rebuilt),
        "",
    ]
    report = "\n".join(lines)
    if args.output:
        args.output.write_text(report)
    else:
        print(report)


if __name__ == "__main__":
    main()
