#!/usr/bin/env python
"""Measure the CTCAE concord against the last released build: which clique each CTCAE term would join.

build_ctcae_meddra_concord() pairs each NCIt CTCAE term with the MedDRA code NCIt maps it to as a synonym. This runs
that production function over a MedDRA map file (fetch_meddra_maps()'s output), then looks up both sides of every row
in Node Normalization, so it measures the rows against the cliques of the build NodeNorm serves:

- ``joins existing clique``: the CTCAE term is a single-identifier clique today, and the MedDRA code is in a larger one.
  This is what the concord is for.
- ``MedDRA code not in a clique``: NodeNorm does not know the MedDRA code, so the row makes a new two-identifier clique
  of the CTCAE term and the code. The code is usually in MRCONSO on a CUI the build does place (MEDDRA:10021097
  "Hypotension" is on C0020649, in HP:0002615's clique), so something drops it; that is a separate problem.
- ``already same clique`` / ``merges two cliques``: would mean the concord changes more than CTCAE singletons. The
  label filter is what keeps both at zero, and a non-zero count here is the thing to read.

The pipeline's ids/NCIT decides which CTCAE terms are eligible. A finished build's ids file can be passed with
``--ncit-ids``; without one, every CTCAE term NodeNorm knows stands in for it, which is the released build's ids/NCIT
restricted to the terms that matter here.

Writes ``ctcae-meddra-joins.csv`` (one row per concord row) beside the README and prints a summary.

Usage:
    uv run python docs/sources/NCIT/ctcae/scripts/measure_ctcae_concord.py \\
        --meddra-maps babel_downloads/NCIT/meddra_maps.tsv > docs/sources/NCIT/ctcae/measure_ctcae_concord.txt
"""

import argparse
import collections
import csv
import json
import re
import tempfile
import urllib.request
from pathlib import Path

import yaml

from src.createcompendia.diseasephenotype import CTCAE_LABEL_PATTERN, build_ctcae_meddra_concord
from src.datahandlers.ncit import read_meddra_maps
from src.model.intermediates import read_concord_pairs

NODENORM_URL = "https://nodenormalization-sri.renci.org/get_normalized_nodes"
# NodeNorm accepts large POST batches; 500 keeps each request well under its timeout.
NODENORM_BATCH = 500
OUTPUT_CSV = Path(__file__).resolve().parent.parent / "ctcae-meddra-joins.csv"


def fetch_normalized(curies):
    """Return {curie: NodeNorm result or None} for every CURIE, conflation on."""
    results = {}
    curies = sorted(curies)
    for start in range(0, len(curies), NODENORM_BATCH):
        body = json.dumps({"curies": curies[start : start + NODENORM_BATCH], "conflate": True}).encode()
        request = urllib.request.Request(NODENORM_URL, data=body, headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(request, timeout=300) as response:
            results.update(json.load(response))
    return results


def clique(result):
    """Return (leader, label, type, size) for a NodeNorm result, or None if it did not normalize."""
    if not result:
        return None
    return (
        result["id"]["identifier"],
        result["id"].get("label", ""),
        result["type"][0],
        len(result["equivalent_identifiers"]),
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--meddra-maps", required=True, help="fetch_meddra_maps() output")
    parser.add_argument("--ncit-ids", help="a build's intermediate/disease/ids/NCIT (default: from NodeNorm)")
    args = parser.parse_args()

    maps = read_meddra_maps(args.meddra_maps)
    labels = {row["ncit"]: row["ncit_label"] for row in maps}
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        ids_file = args.ncit_ids
        if ids_file is None:
            candidates = {row["ncit"] for row in maps if CTCAE_LABEL_PATTERN.search(row["ncit_label"])}
            known = {curie for curie, result in fetch_normalized(candidates).items() if result}
            ids_file = tmp / "NCIT"
            ids_file.write_text("".join(f"{curie}\tbiolink:PhenotypicFeature\n" for curie in sorted(known)))
        build_ctcae_meddra_concord(args.meddra_maps, str(ids_file), str(tmp / "CTCAE"), str(tmp / "metadata.yaml"))
        pairs = list(read_concord_pairs(str(tmp / "CTCAE")))
        counts = yaml.safe_load((tmp / "metadata.yaml").read_text())["counts"]

    normalized = fetch_normalized({curie for pair in pairs for curie in pair})
    outcomes = collections.Counter()
    target_types = collections.Counter()
    by_target = collections.defaultdict(set)
    rows = []
    for term, code in pairs:
        term_clique, code_clique = clique(normalized.get(term)), clique(normalized.get(code))
        if code_clique is None:
            outcome = "MedDRA code not in a clique"
        elif term_clique and term_clique[0] == code_clique[0]:
            outcome = "already same clique"
        elif term_clique and term_clique[3] > 1:
            outcome = "merges two cliques"
        else:
            outcome = "joins existing clique"
            target_types[code_clique[2]] += 1
            by_target[code_clique[0]].add(term)
        outcomes[outcome] += 1
        target = code_clique or ("", "", "", "")
        rows.append([term, labels[term], code, outcome, *target])

    with open(OUTPUT_CSV, "w", newline="") as outf:
        writer = csv.writer(outf)
        writer.writerow(["ncit", "ncit_label", "meddra", "outcome", "clique", "clique_label", "clique_type", "size"])
        writer.writerows(rows)

    base = collections.defaultdict(set)
    for term, _ in pairs:
        base[re.sub(CTCAE_LABEL_PATTERN, "", labels[term]).lower()].add(term)
    versioned = [terms for terms in base.values() if len(terms) > 1]

    print(f"Concord rows: {len(pairs)}")
    print(
        f"Left out: {counts['skipped_grade_terms']} grade terms, {counts['skipped_other_specify_terms']} "
        f"'Other, Specify' catch-alls, {len(counts['skipped_not_in_ncit_ids'])} not in ids/NCIT, "
        f"{len(counts['skipped_mapped_to_several_meddra_codes'])} mapped to several MedDRA codes"
    )
    print("Outcome against NodeNorm:")
    for outcome, count in outcomes.most_common():
        print(f"  {count:5d}  {outcome}")
    print("Type of the clique joined:")
    for clique_type, count in target_types.most_common():
        print(f"  {count:5d}  {clique_type}")
    sizes = collections.Counter(len(terms) for terms in by_target.values())
    print(f"Cliques joined: {len(by_target)}; CTCAE terms per clique: {dict(sorted(sizes.items()))}")
    code_of = dict(pairs)
    together = sum(1 for terms in versioned if len({clique(normalized.get(code_of[t])) for t in terms}) == 1)
    print(f"CTCAE terms with more than one version: {len(versioned)}, all versions in one clique: {together}")
    print(f"Wrote {OUTPUT_CSV.name}")


if __name__ == "__main__":
    main()
