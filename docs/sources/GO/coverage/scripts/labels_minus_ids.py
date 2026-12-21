"""Count how many of a vocabulary's identifiers a build ingested, and sort the rest by why they were left out.

For a prefix whose `babel_downloads/<PREFIX>/labels` file covers the whole vocabulary (the ontologies pulled from
UberGraph, which labels obsolete terms too), "the labels file minus every pipeline's ids file" is the set of
identifiers Babel left out. This counts that set for one prefix and splits it by whether the label starts with
"obsolete", the OBO convention for a deprecated term. See docs/IngestCoverage.md.

Two things it cannot see: a term the labels source itself lacks, and version skew. The labels file must come from
the same download as the build's ids files, or terms added or obsoleted in between are miscounted as left out or
ingested.

Usage (from the repository root):

    uv run python docs/sources/GO/coverage/scripts/labels_minus_ids.py --prefix GO \\
        --labels babel_downloads/GO/labels --intermediate data/2026jul22/intermediate \\
        --prefix-report releases/2026jul22/reports/duckdb/prefix_report.json \\
        > docs/sources/GO/coverage/go_coverage.json
"""

import argparse
import json
import os
import sys

from src.snakefiles.util import ID_PREFIX_LISTS
from src.util import get_config

# Examples quoted per bucket, spread across the sorted list rather than its first few.
EXAMPLES = 10


def spread(items, count=EXAMPLES):
    """Return up to `count` of the sorted items, evenly spaced."""
    items = sorted(items)
    return items[:: max(1, len(items) // count)][:count]


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--prefix", required=True, help="The prefix to count, e.g. GO")
    parser.add_argument("--labels", required=True, help="The vocabulary's labels file (CURIE<tab>label)")
    parser.add_argument("--intermediate", required=True, help="A finished build's intermediate/ directory")
    parser.add_argument("--prefix-report", help="The build's reports/duckdb/prefix_report.json, for the shipped count")
    args = parser.parse_args()

    labels = {}
    with open(args.labels) as f:
        for line in f:
            curie, _, label = line.rstrip("\n").partition("\t")
            if curie.startswith(f"{args.prefix}:"):
                labels.setdefault(curie, label)

    # Every pipeline whose config.yaml *_ids list names the prefix, and the ids file it wrote.
    config = get_config()
    ids_by_pipeline = {}
    for config_key, directory in ID_PREFIX_LISTS.items():
        if args.prefix in config[config_key]:
            path = f"{args.intermediate}/{directory}/ids/{args.prefix}"
            if not os.path.exists(path):
                raise FileNotFoundError(f"{config_key} lists {args.prefix}, but {path} does not exist")
            with open(path) as f:
                ids_by_pipeline[directory] = {line.split("\t")[0].strip() for line in f if line.strip()}
    if not ids_by_pipeline:
        raise ValueError(f"No *_ids list in config.yaml names {args.prefix}")
    ingested = set().union(*ids_by_pipeline.values())
    in_several = {curie for curie in ingested if sum(curie in ids for ids in ids_by_pipeline.values()) > 1}

    left_out = labels.keys() - ingested
    obsolete = {curie for curie in left_out if labels[curie].lower().startswith("obsolete")}
    live = left_out - obsolete
    unlabelled = ingested - labels.keys()

    report = {
        "prefix": args.prefix,
        "identifiers with a label": len(labels),
        "in an ids file": len(ingested),
        "in an ids file, by pipeline": {pipeline: len(ids) for pipeline, ids in sorted(ids_by_pipeline.items())},
        "in more than one pipeline's ids file": len(in_several),
        "in an ids file but with no label": len(unlabelled),
        "labelled but in no ids file": len(left_out),
        "labelled but in no ids file, by reason": {
            "label starts with 'obsolete'": len(obsolete),
            "not labelled obsolete": len(live),
        },
        "examples: label starts with 'obsolete'": [f"{curie} {labels[curie]!r}" for curie in spread(obsolete)],
        "examples: not labelled obsolete": [f"{curie} {labels[curie]!r}" for curie in spread(live)],
        "examples: in an ids file but with no label": spread(unlabelled),
    }
    if args.prefix_report:
        with open(args.prefix_report) as f:
            by_prefix = json.load(f)["by_curie_prefix"]
        # One per (CURIE, compendium), so a CURIE in two compendia counts twice.
        report["in the build's compendia (prefix_report.json curie_count)"] = by_prefix[args.prefix]["curie_count"]

    json.dump(report, sys.stdout, indent=2)
    sys.stdout.write("\n")


if __name__ == "__main__":
    main()
