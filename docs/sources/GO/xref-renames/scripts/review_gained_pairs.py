#!/usr/bin/env python
"""List the GO xrefs that newly survive the process pipeline's overuse filter, with names, and check each was reviewed.

The overuse filter drops every row of a GO term that has two or more, so removing one row (a Wikipedia link, or a second
xref that GO deletes upstream) lets the term's other xref through, whether or not the two are equivalent. GO's Reactome
xrefs mirror the GO annotation Reactome gives each pathway, and an annotation is often broader than the pathway
("HIV Infection" is annotated with "viral process"), so GO and Reactome agreeing on a pair is no evidence that the two
mean the same thing. ``reviewed_pairs.tsv`` records a verdict on each pair, ``keep`` or ``block``, and why.

This finds the REACT: and TCDB: pairs that survive the filter in a build's GO concord without its Wikipedia rows, but not
in the baseline concord as written. (The MetaCyc: and UM-BBD_pathwayID: pairs need no verdict: no process class registers
those prefixes, so they never ship.) Survivors are counted both with and without the ``BAD_CONCORDS`` pairs, because the
build drops those before it counts rows, so blocking one xref can let a term's other one through. It rewrites the TSV
with fresh names, keeping the verdicts, and exits with an error if a pair has no verdict or if the ``block`` rows and
``BAD_CONCORDS`` disagree. A reviewed pair that no longer survives keeps its row.

Usage. The first form checks the committed file against 2026jul22; the second lists what a later build adds::

    uv run python docs/sources/GO/xref-renames/scripts/review_gained_pairs.py <2026jul22 GO concord or Concord.parquet> \\
        --go-labels babel_downloads/GO/labels
    uv run python docs/sources/GO/xref-renames/scripts/review_gained_pairs.py <new build's> --baseline <2026jul22's> \\
        --go-labels babel_downloads/GO/labels

Names come from the GO labels file, Reactome's ContentService and TCDB's family list, so it needs the network.
"""

import argparse
import csv
from pathlib import Path

import requests
from replay_drop_wikipedia_xrefs import read_go_concord

from src.babel_utils import remove_overused_xrefs
from src.createcompendia.processactivitypathway import BAD_CONCORDS
from src.prefixes import GO, REACT, TCDB, WIKIPATHWAYS
from src.utils.download import HTTP_TIMEOUT_SECS

REVIEW = Path(__file__).parent.parent / "reviewed_pairs.tsv"
COLUMNS = ["GO term", "GO label", "target", "target name", "Reactome's GO annotation", "verdict", "reason"]
REACTOME_QUERY = "https://reactome.org/ContentService/data/query/ids"
REACTOME_BATCH = 20  # ContentService's documented maximum for one query/ids request
TCDB_FAMILIES = "https://www.tcdb.org/cgi-bin/projectv/public/families.py"


def survivors(rows):
    """Return the REACT: and TCDB: pairs the overuse filter keeps, with or without BAD_CONCORDS applied first."""
    unblocked = [r for r in rows if frozenset(r) not in BAD_CONCORDS]
    kept = set(remove_overused_xrefs(rows, bothways=True)) | set(remove_overused_xrefs(unblocked, bothways=True))
    return {pair for pair in kept if pair[1].split(":", 1)[0] in (REACT, TCDB)}


def fetch_targets(targets):
    """Fetch the name of each REACT: and TCDB: CURIE, and the GO process Reactome annotates each REACT: one with."""
    names = {}
    annotations = {}
    reactome = sorted(t.split(":", 1)[1] for t in targets if t.startswith(f"{REACT}:"))
    for i in range(0, len(reactome), REACTOME_BATCH):
        response = requests.post(
            REACTOME_QUERY,
            data=",".join(reactome[i : i + REACTOME_BATCH]),
            headers={"Content-Type": "text/plain", "Accept": "application/json"},
            timeout=HTTP_TIMEOUT_SECS,
        )
        response.raise_for_status()
        for record in response.json():
            curie = f"{REACT}:{record['stId']}"
            names[curie] = record["displayName"]
            if record.get("goBiologicalProcess"):
                annotations[curie] = f"{GO}:{record['goBiologicalProcess']['accession']}"
    if any(t.startswith(f"{TCDB}:") for t in targets):
        response = requests.get(TCDB_FAMILIES, timeout=HTTP_TIMEOUT_SECS)
        response.raise_for_status()
        for line in response.text.splitlines():
            family, _, name = line.partition("\t")
            names[f"{TCDB}:{family}"] = name.strip()
    return names, annotations


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("concord", type=Path, help="a build's process/concords/GO, or its duckdb/Concord.parquet")
    parser.add_argument("--baseline", type=Path, help="the concord to compare with, as written (default: the same one)")
    parser.add_argument("--go-labels", type=Path, required=True, help="babel_downloads/GO/labels")
    parser.add_argument("--review", type=Path, default=REVIEW, help="the TSV of verdicts to update")
    args = parser.parse_args()

    rows = read_go_concord(args.concord)
    baseline = read_go_concord(args.baseline) if args.baseline else rows
    gained = survivors([r for r in rows if not r[1].startswith(f"{WIKIPATHWAYS}:")]) - survivors(baseline)

    reviewed = {}
    if args.review.exists():
        with open(args.review, newline="") as inf:
            reviewed = {(r["GO term"], r["target"]): r for r in csv.DictReader(inf, delimiter="\t")}
    pairs = sorted(gained | set(reviewed))
    with open(args.go_labels) as inf:
        go_labels = dict(line.rstrip("\n").split("\t", 1) for line in inf)
    names, annotations = fetch_targets({target for _, target in pairs})

    with open(args.review, "w", newline="") as outf:
        writer = csv.DictWriter(outf, COLUMNS, delimiter="\t", lineterminator="\n")
        writer.writeheader()
        for go, target in pairs:
            old = reviewed.get((go, target), {})
            writer.writerow(
                {
                    "GO term": go,
                    "GO label": go_labels.get(go) or old.get("GO label", ""),
                    "target": target,
                    "target name": names.get(target) or old.get("target name", ""),
                    "Reactome's GO annotation": annotations.get(target, ""),
                    "verdict": old.get("verdict", ""),
                    "reason": old.get("reason", ""),
                }
            )

    verdicts = {pair: reviewed.get(pair, {}).get("verdict", "") for pair in pairs}
    print(f"pairs gained\t{len(gained)}")
    print(
        f"pairs whose target Reactome annotates with the same GO term\t{sum(annotations.get(t) == g for g, t in pairs)}"
    )
    for verdict in ("keep", "block"):
        print(f"{verdict}\t{sum(v == verdict for v in verdicts.values())}")
    problems = [f"no verdict: {go} {target}" for (go, target), v in verdicts.items() if v not in ("keep", "block")]
    for pair, verdict in verdicts.items():
        if (verdict == "block") != (frozenset(pair) in BAD_CONCORDS):
            problems.append(f"verdict {verdict or 'missing'!r} disagrees with BAD_CONCORDS: {pair[0]} {pair[1]}")
    if problems:
        raise SystemExit("\n".join(problems))


if __name__ == "__main__":
    main()
