"""List the UBERON SNOMED and FMA xrefs whose UMLS join is flagged for review but has not been reviewed yet.

An UBERON SNOMED or FMA xref joins the UBERON term to whichever UMLS concept holds that code. The check,
anatomy.find_uberon_umls_joins_to_review(), flags the xrefs where that may merge more than the UBERON term means, or
take the concept from the UBERON term it belongs to: a UMLS concept that shares no name with the term, that another
UBERON term also reaches, or that is named for another UBERON term, and, for SNOMED, a concept that lumps several codes
or a term that reaches several concepts. Each flagged xref is judged: a wrong one goes in input_data/anatomy_badxrefs.txt, a kept
one in docs/sources/UBERON/umls-joins/umls-join-review.csv, and tests/pipeline/test_uberon_umls_joins.py fails on a
flagged xref in neither. A kept row covers only the UMLS concepts, reasons and competing UBERON terms it records, so an
xref whose code a UMLS release moves to another concept is listed here again.

A flagged xref does not always join its UMLS concept: a clique holds one UBERON term, so when two terms reach a concept
only one gets it. The script builds the anatomy cliques from the same intermediates (a few seconds) and starts the
`note` of each listed row with where the concept went, if not to the row's own term. Keep that text when copying a row.

This script never writes umls-join-review.csv. That file records a judgement, and a script that regenerated it from
the flags would approve every new one unread. Instead it writes the flagged xrefs the file doesn't cover, with names
and in its columns, to a scratch file (default data/uberon-umls-joins/joins-to-review.csv). Judge each row there, add
the wrong ones to anatomy_badxrefs.txt, and copy the kept ones into umls-join-review.csv by hand, replacing any
earlier row for the same xref. It also lists rows of umls-join-review.csv that are no longer flagged, which can be
deleted.

Usage (from the repository root, after `uv run snakemake anatomy`):

    uv run python docs/sources/UBERON/umls-joins/scripts/umls_join_review.py

The summary also measures the xrefs to SNOMED "structure" concepts listed in sctid-structure-entire.csv (from
sctid_structure_entire.py): how many of the UMLS concepts they reach are also reached by another of the same
UBERON term's xrefs, and how many also carry an FMA, MeSH or NCIt code -- i.e. are UMLS's main concept for the
thing, not a SNOMED-only one.
"""

import argparse
import csv
from collections import Counter, defaultdict
from pathlib import Path

from src.babel_utils import read_badxrefs
from src.createcompendia.anatomy import (
    ANATOMY_BAD_XREFS,
    compute_cliques_for_impact_report,
    find_unreviewed_joins,
    read_reviewed_joins,
    review_uberon_umls_joins,
)
from src.model.intermediates import read_concords
from src.prefixes import FMA, MESH, NCIT, SNOMEDCT, UBERON, UMLS
from src.util import ensure_parent_dir, get_config

REPO = Path(__file__).resolve().parents[5]
COLUMNS = ["uberon_id", "uberon_label", "xref_id", "xref_name", "umls_ids", "umls_names"]
COLUMNS += ["other_uberon_ids", "other_uberon_labels", "reasons", "note"]


def summarize_structure_xrefs(structure_csv, uberon_concord, umls_concord, bad_pairs):
    """Print how the UMLS concepts that UBERON's xrefs to SNOMED structure concepts reach are otherwise joined."""
    codes_of = defaultdict(set)
    for cui, _, target in read_concords(umls_concord):
        if frozenset((cui, target)) not in bad_pairs:
            codes_of[cui].add(target)
    cuis_of = defaultdict(set)
    for cui, codes in codes_of.items():
        for code in codes:
            cuis_of[code].add(cui)
    xrefs = defaultdict(set)
    for uberon, _, target in read_concords(uberon_concord):
        if frozenset((uberon, target)) not in bad_pairs:
            xrefs[uberon].add(target)
    joins, also_joined, main_concept = 0, 0, 0
    with open(structure_csv) as inf:
        for row in csv.DictReader(inf):
            uberon, snomed = row["uberon_id"], f"{SNOMEDCT}:{row['structure_sctid']}"
            if frozenset((uberon, snomed)) in bad_pairs:
                continue
            for cui in cuis_of[snomed]:
                joins += 1
                others = xrefs[uberon] - {snomed}
                also_joined += cui in others or bool(others & codes_of[cui])
                main_concept += any(c.split(":", 1)[0] in (FMA, MESH, NCIT) for c in codes_of[cui])
    print(f"xrefs to SNOMED structure concepts join {joins} (UBERON term, UMLS concept) pairs:")
    print(f"  {also_joined} also joined by another xref of the same UBERON term")
    print(f"  {main_concept} to a UMLS concept that also carries an FMA, MeSH or NCIt code")


def read_names(mrconso, xrefs, cuis):
    """Return ({xref CURIE: SNOMED fully specified name or FMA preferred term}, {UMLS CURIE: preferred English name})."""
    xref_name, cui_name = {}, {}
    with open(mrconso) as inf:
        for line in inf:
            x = line.split("|")
            if x[11] == "SNOMEDCT_US" and x[12] == "FN" and x[16] == "N":
                curie = f"{SNOMEDCT}:{x[13]}"
            elif x[11] == "FMA" and x[12] == "PT":
                curie = f"{FMA}:{x[13]}"
            else:
                curie = None
            if curie in xrefs:
                xref_name[curie] = x[14]
            cui = f"{UMLS}:{x[0]}"
            if cui in cuis and x[1] == "ENG" and x[2] == "P" and x[4] == "PF" and x[6] == "Y":
                cui_name[cui] = x[14]
    return xref_name, cui_name


def build_cliques(intermediate_dir):
    """Return {CURIE: clique} for the anatomy pipeline over a build's intermediates, as build_compendia() makes them."""
    cfg = get_config()
    dicts, _ = compute_cliques_for_impact_report(
        [str(intermediate_dir / "anatomy/concords" / name) for name in cfg["anatomy_concords"]],
        [str(intermediate_dir / "anatomy/ids" / name) for name in cfg["anatomy_ids"]],
        mesh_ownership=str(intermediate_dir / "umls/mesh_ownership.tsv"),
    )
    return dicts


def describe_lost_concepts(uberon, cuis, cliques):
    """Say which of the UMLS concepts an xref reaches are not in its UBERON term's clique, and where they are."""
    lost = []
    for cui in sorted(cuis - set(cliques.get(uberon, ()))):
        holders = sorted(curie for curie in cliques.get(cui, ()) if curie.startswith(f"{UBERON}:"))
        lost.append(f"{cui} is in the clique of {holders[0]}" if holders else f"{cui} joins no UBERON term")
    return "; ".join(lost)


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--intermediate-dir", type=Path, default=REPO / "babel_outputs/intermediate")
    parser.add_argument("--download-dir", type=Path, default=REPO / "babel_downloads")
    parser.add_argument("--reviewed", default=REPO / "docs/sources/UBERON/umls-joins/umls-join-review.csv")
    parser.add_argument("--out", default=REPO / "data/uberon-umls-joins/joins-to-review.csv")
    parser.add_argument("--structure-csv", default=REPO / "docs/sources/UBERON/umls-joins/sctid-structure-entire.csv")
    args = parser.parse_args()

    concords = [args.intermediate_dir / "anatomy/concords" / vocab for vocab in (UBERON, UMLS)]
    bad_pairs = {frozenset(pair) for pair in read_badxrefs(ANATOMY_BAD_XREFS)}
    flagged = review_uberon_umls_joins(*concords, bad_pairs, args.download_dir)
    new = find_unreviewed_joins(flagged, args.reviewed)
    stale = sorted(set(read_reviewed_joins(args.reviewed)) - set(flagged))

    print(f"{len(flagged)} UBERON xrefs on {len({u for u, _ in flagged})} UBERON terms flagged, after")
    print(f"the {len(bad_pairs)} pairs in {Path(ANATOMY_BAD_XREFS).relative_to(REPO)}:")
    for (prefix, reason), n in Counter(
        (xref.split(":", 1)[0], reason) for (_, xref), join in flagged.items() for reason in join.reasons
    ).most_common():
        print(f"  {prefix}, {reason}: {n}")
    print(f"{len(flagged) - len(new)} already reviewed in {Path(args.reviewed).name}")
    if stale:
        print(f"{len(stale)} reviewed rows no longer flagged, which can be deleted from it:")
        for uberon, xref in stale:
            print(f"  {uberon},{xref}")

    if new:
        with open(args.download_dir / "UBERON/labels") as inf:
            labels = dict(line.rstrip("\n").split("\t", 1) for line in inf if "\t" in line)
        xref_name, cui_name = read_names(
            args.download_dir / "UMLS/MRCONSO.RRF",
            {xref for _, xref in new},
            {cui for key in new for cui in flagged[key].umls_ids},
        )
        cliques = build_cliques(args.intermediate_dir)
        ensure_parent_dir(args.out)
        with open(args.out, "w", newline="") as outf:
            w = csv.writer(outf, lineterminator="\n")
            w.writerow(COLUMNS)
            for uberon, xref in new:
                cuis, reasons, others = flagged[(uberon, xref)]
                w.writerow(
                    [uberon, labels.get(uberon, ""), xref, xref_name.get(xref, "")]
                    + [";".join(sorted(cuis)), ";".join(cui_name.get(cui, "") for cui in sorted(cuis))]
                    + [";".join(sorted(others)), ";".join(labels.get(other, "") for other in sorted(others))]
                    + [";".join(sorted(reasons)), describe_lost_concepts(uberon, cuis, cliques)]
                )
        print(f"{len(new)} flagged xrefs not yet reviewed, written to {args.out}. Judge each one: add the wrong ones")
        print(f"to {Path(ANATOMY_BAD_XREFS).name} and copy the kept rows into {Path(args.reviewed).name}.")
    else:
        print("No flagged xref is waiting for review.")
    summarize_structure_xrefs(args.structure_csv, *concords, bad_pairs)


if __name__ == "__main__":
    main()
