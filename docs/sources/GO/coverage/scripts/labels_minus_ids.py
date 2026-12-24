"""Count how many of a vocabulary's identifiers a build ingested, and sort the rest by why they were left out.

For a prefix whose `babel_downloads/<PREFIX>/labels` file covers the whole vocabulary (the ontologies pulled from
UberGraph), "every current or deprecated term minus every pipeline's ids file" is the set of identifiers Babel left
out. This counts that set for one prefix and splits it by whether UberGraph marks the term deprecated. See
docs/IngestCoverage.md.

The labels file holds current terms only, because `obo.pull_uber_labels()` leaves out the deprecated ones, so those
come from `babel_downloads/common/ubergraph/deprecated`. That list also holds the alternate IDs of terms merged into
another one, which have no label of their own and which it doesn't tell apart from retired terms. A deprecated term is
counted as deprecated even if the labels file lists it, so a labels file from before they were left out gives the same
report.

Two things it cannot see: a term UberGraph itself lacks, and version skew. The labels and deprecated files must come
from the same download as the build's ids files, or terms added or deprecated in between are miscounted as left out or
ingested.

Usage (from the repository root):

    uv run python docs/sources/GO/coverage/scripts/labels_minus_ids.py --prefix GO \\
        --labels babel_downloads/GO/labels --deprecated babel_downloads/common/ubergraph/deprecated \\
        --intermediate data/2026jul22/intermediate \\
        --prefix-report releases/2026jul22/reports/duckdb/prefix_report.json \\
        > docs/sources/GO/coverage/go_coverage.json
"""

import argparse
import json
import os
import sys

from src.datahandlers.obo import read_deprecated
from src.snakefiles.util import ID_PREFIX_LISTS
from src.util import get_config

# Examples quoted per bucket, spread across the sorted list rather than its first few.
EXAMPLES = 10


def spread(items, count=EXAMPLES):
    """Return up to `count` of the sorted items, evenly spaced."""
    items = sorted(items)
    return items[:: max(1, len(items) // count)][:count]


def coverage(prefix, labels, deprecated, ids_by_pipeline):
    """Return the report for one prefix, as a dict of counts and examples.

    `labels` maps CURIE to label, `deprecated` is the set of deprecated CURIEs (of any prefix), and `ids_by_pipeline`
    maps each pipeline that has an ids file for the prefix to the set of CURIEs in it.
    """
    deprecated = {curie for curie in deprecated if curie.startswith(f"{prefix}:")}
    live = labels.keys() - deprecated
    ingested = set().union(*ids_by_pipeline.values())
    in_several = {curie for curie in ingested if sum(curie in ids for ids in ids_by_pipeline.values()) > 1}

    live_left_out = live - ingested
    deprecated_left_out = deprecated - ingested
    unlabelled = ingested - live - deprecated

    return {
        "prefix": prefix,
        "current terms (labelled, not deprecated)": len(live),
        "deprecated in UberGraph (retired terms and merged terms' alternate IDs)": len(deprecated),
        "in an ids file": len(ingested),
        "in an ids file, by pipeline": {pipeline: len(ids) for pipeline, ids in sorted(ids_by_pipeline.items())},
        "in more than one pipeline's ids file": len(in_several),
        "in an ids file, but deprecated in UberGraph": len(ingested & deprecated),
        "in an ids file, but with no label and not deprecated": len(unlabelled),
        "in no ids file": len(live_left_out) + len(deprecated_left_out),
        "in no ids file, by reason": {
            "deprecated in UberGraph": len(deprecated_left_out),
            "not deprecated": len(live_left_out),
        },
        "examples: in no ids file, deprecated in UberGraph": spread(deprecated_left_out),
        "examples: in no ids file, not deprecated": [f"{curie} {labels[curie]!r}" for curie in spread(live_left_out)],
        "examples: in an ids file, but deprecated in UberGraph": spread(ingested & deprecated),
        "examples: in an ids file, but with no label and not deprecated": spread(unlabelled),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--prefix", required=True, help="The prefix to count, e.g. GO")
    parser.add_argument("--labels", required=True, help="The vocabulary's labels file (CURIE<tab>label)")
    parser.add_argument("--deprecated", required=True, help="babel_downloads/common/ubergraph/deprecated")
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

    report = coverage(args.prefix, labels, read_deprecated(args.deprecated), ids_by_pipeline)
    if args.prefix_report:
        with open(args.prefix_report) as f:
            by_prefix = json.load(f)["by_curie_prefix"]
        # One per (CURIE, compendium), so a CURIE in two compendia counts twice.
        report["in the build's compendia (prefix_report.json curie_count)"] = by_prefix[args.prefix]["curie_count"]

    json.dump(report, sys.stdout, indent=2)
    sys.stdout.write("\n")


if __name__ == "__main__":
    main()
