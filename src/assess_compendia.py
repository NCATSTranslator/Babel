import csv
import os
from collections import defaultdict
from os import path

import jsonlines

from src.util import Text

# The pipelines with a check_<pipeline>_completeness rule, named as their reports are:
# reports/<pipeline>_completeness.txt. rule summarize_completeness (reports.snakefile) reads one report per entry,
# so a pipeline that gains a completeness rule must be added here or its dropped identifiers stay out of the
# summary; tests/test_assess_compendia.py checks this list against the snakefiles.
COMPLETENESS_REPORT_PIPELINES = [
    "anatomy",
    "cell_line",
    "chemical",
    "chemical_role",
    "disease",
    "gene",
    "genefamily",
    "macromolecular_complex",
    "process",
    "protein",
    "publication",
    "taxon",
]

# How many missing identifiers summarize_completeness() quotes per (pipeline, prefix): enough to look one up, few
# enough that the summary stays a table. The full list is in the pipeline's own completeness report.
COMPLETENESS_SUMMARY_EXAMPLES = 5

_COMPLETENESS_HEADER = "Missing identifiers: "


# TODO: Assess whether we are bringing in any new identifiers (we shouldn't, unless we just don't have id's for a thing)
def assess_completeness(input_dir, compendia, reportfile):
    """Given a directory containing id files, make sure that every id in those files ended up in one of the compendia

    The report is a count line ("Missing identifiers: N") followed by the missing identifiers, sorted. Nothing fails
    when N is not zero; summarize_completeness() gathers every pipeline's report into one table so the counts are at
    least read. The usual cause is a clique typed as a Biolink class that does not register the identifier's prefix,
    which write_compendium() then drops (docs/IngestCoverage.md).
    """
    id_files = os.listdir(input_dir)
    all_identifiers = set()
    for idf in id_files:
        with open(path.join(input_dir, idf)) as inf:
            for line in inf:
                x = line.strip().split("\t")[0]
                # A blank line is not an identifier. Counting it would make the report's count line one higher
                # than the identifiers it lists, which read_completeness_report() rejects.
                if x:
                    all_identifiers.add(x)
    for comp in compendia:
        print(comp)
        with jsonlines.open(comp, "r") as inf:
            for j in inf:
                ids = [x["i"] for x in j["identifiers"]]
                for identifier in ids:
                    all_identifiers.discard(identifier)
    with open(reportfile, "w") as outf:
        list_all_identifiers = list(all_identifiers)
        list_all_identifiers.sort()
        print(f"Missing identifiers: {len(list_all_identifiers)}\n")
        outf.write(f"Missing identifiers: {len(list_all_identifiers)}\n")
        for missing_id in list_all_identifiers:
            outf.write(f"{missing_id}\n")


def read_completeness_report(reportfile):
    """Return the missing identifiers listed in a report written by assess_completeness().

    :raises ValueError: if the file does not start with the count line, or lists a different number of identifiers
        than the count says, either of which means it is not a complete report.
    """
    with open(reportfile) as inf:
        header = inf.readline().rstrip("\n")
        missing = [line.strip() for line in inf if line.strip()]
    if not header.startswith(_COMPLETENESS_HEADER):
        raise ValueError(f"{reportfile} does not start with {_COMPLETENESS_HEADER!r}: {header!r}")
    declared = int(header[len(_COMPLETENESS_HEADER) :])
    if declared != len(missing):
        raise ValueError(f"{reportfile} says {declared} identifiers are missing but lists {len(missing)}")
    return missing


def summarize_completeness(reportfiles, summary_tsv):
    """Gather every pipeline's completeness report into one table of identifiers that reached no compendium.

    Each report lists the identifiers in one pipeline's ids files that are in none of its compendia. Read one at a
    time they are easy to skip; this writes a row per (pipeline, prefix) with a count and a few examples, small
    enough to archive with a release and compare with the last one. A pipeline with nothing missing gets one row
    with an empty prefix and a count of 0, so "checked and complete" differs from "not checked".

    :param reportfiles: maps a pipeline's name (as in COMPLETENESS_REPORT_PIPELINES) to its report file.
    :param summary_tsv: the table to write: pipeline, prefix, missing, examples. Sorted by pipeline, then by count
        (largest first), then by prefix. The examples are spread across the sorted list rather than its first few.
    :return: the total number of missing identifiers.
    """
    total = 0
    with open(summary_tsv, "w", newline="") as outf:
        writer = csv.writer(outf, delimiter="\t", lineterminator="\n")
        writer.writerow(["pipeline", "prefix", "missing", "examples"])
        for pipeline in sorted(reportfiles):
            by_prefix = defaultdict(list)
            for curie in read_completeness_report(reportfiles[pipeline]):
                by_prefix[curie.split(":", 1)[0]].append(curie)
            if not by_prefix:
                writer.writerow([pipeline, "", 0, ""])
            for prefix, curies in sorted(by_prefix.items(), key=lambda item: (-len(item[1]), item[0])):
                total += len(curies)
                step = max(1, len(curies) // COMPLETENESS_SUMMARY_EXAMPLES)
                writer.writerow(
                    [pipeline, prefix, len(curies), " ".join(curies[::step][:COMPLETENESS_SUMMARY_EXAMPLES])]
                )
    return total


def makecountset(j):
    eids = [Text.get_prefix_or_none(x["i"]) for x in j["identifiers"]]
    pcounts = defaultdict(int)
    for p in eids:
        pcounts[p] += 1
    return frozenset([(k, v) for k, v in pcounts.items()])


def assess(compendium, reportfile):
    nclusters = 0
    clustersizes = defaultdict(int)
    clustertypes = defaultdict(int)
    with jsonlines.open(compendium, "r") as inf:
        for j in inf:
            nclusters += 1
            clustersizes[len(j["identifiers"])] += 1
            countset = makecountset(j)
            clustertypes[countset] += 1
    with open(reportfile, "w") as outf:
        outf.write(f"{nclusters} clusters\n")
        sizes = list(clustersizes.keys())
        sizes.sort()
        outf.write(f"Max cluster size: {max(sizes)}\n")
        outf.write("\nCluster Size Distribution\n")
        for s in sizes:
            outf.write(f"{s}\t{clustersizes[s]}\n")
        ct = [(v, k) for k, v in clustertypes.items()]
        ct.sort()
        outf.write("\nCluster Type Distribution\n")
        for v, k in ct:
            outf.write(f"{k}\t{v}\n")
