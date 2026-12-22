"""Count the CUIs holding an HP term's preferred term that UMLS_followers leaves out because of their semantic types.

build_disease_umls_followers() attaches a CUI to the HP term whose PT atom it holds only if the disease pipeline
doesn't claim it and its only semantic types are T033/T034 (diseasephenotype.UNCLAIMED_FINDING_TUIS). This counts the
other unclaimed CUIs holding an HP PT atom, by semantic-type set, and with --edge-parquet says where a finished build
put each CUI and its HP term (the compendium, or none, and whether they share a clique).

    uv run python docs/sources/UMLS/meddra-follows-cui/scripts/count_other_hp_cuis.py \
        babel_downloads/UMLS/MRCONSO.RRF babel_downloads/UMLS/MRSTY.RRF \
        babel_outputs/intermediate/disease/ids/UMLS --edge-parquet <build>/duckdb/parquet
"""

import argparse
from collections import Counter, defaultdict

import duckdb

from src.createcompendia.diseasephenotype import UNCLAIMED_FINDING_TUIS
from src.datahandlers import umls

# Conflated outputs repeat other compendia's cliques.
CONFLATED_FILES = ("DrugChemical", "DrugChemicalConflated", "GeneProtein", "GeneProteinConflated")


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("mrconso")
    parser.add_argument("mrsty")
    parser.add_argument("umls_ids", help="the disease pipeline's ids/UMLS")
    parser.add_argument(
        "--edge-parquet", help="a build's duckdb/parquet directory (filename=<Compendium>/Edge.parquet)"
    )
    args = parser.parse_args()

    claimed = umls.read_umls_ids(args.umls_ids)
    tuis = defaultdict(set)
    names = {}
    with open(args.mrsty) as inf:
        for line in inf:
            x = line.split("|")
            tuis[f"UMLS:{x[0]}"].add(x[1])
            names[x[1]] = x[3]
    left_out = {
        term: cui
        for term, cui in umls.read_hpo_preferred_cuis(args.mrconso).items()
        if cui not in claimed and not tuis[cui] <= UNCLAIMED_FINDING_TUIS
    }
    print(f"unclaimed CUIs holding an HP term's PT atom, not only T033/T034: {len(left_out)}")
    by_types = Counter(frozenset(tuis[cui]) for cui in left_out.values())
    for types, n in by_types.most_common():
        print(f"  {n}\t{'|'.join(sorted(types))}\t{'|'.join(names[t] for t in sorted(types))}")

    if args.edge_parquet:
        curies = sorted(set(left_out) | set(left_out.values()))
        rows = duckdb.execute(
            f"SELECT curie, filename, clique_leader FROM read_parquet('{args.edge_parquet}/*/Edge.parquet', hive_partitioning=true) "
            f"WHERE curie IN (SELECT unnest(?)) AND filename NOT IN {CONFLATED_FILES}",
            [curies],
        ).fetchall()
        # A CURIE can be in more than one compendium (a cross-compendium duplicate), so keep every place.
        homes_of = defaultdict(set)
        for curie, filename, leader in rows:
            homes_of[curie].add((filename, leader))
        homes = Counter()
        for term, cui in left_out.items():
            term_files = "+".join(sorted({f for f, _ in homes_of[term]})) or "none"
            cui_files = "+".join(sorted({f for f, _ in homes_of[cui]})) or "none"
            together = "same clique" if homes_of[term] & homes_of[cui] else ""
            homes[(term_files, cui_files, together)] += 1
        print("where the build put them (HP term's compendia, CUI's compendia, whether they share a clique):")
        for (term_files, cui_files, together), n in homes.most_common():
            print(f"  {n}\t{term_files}\t{cui_files}\t{together}")


if __name__ == "__main__":
    main()
