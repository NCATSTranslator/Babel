"""Say which compendia of a finished build hold the CUIs that UMLS_followers puts in an HP term's clique.

build_disease_umls_followers() attaches an unclaimed T033/T034 CUI to the HP term whose PT atom it holds. No other
pipeline's ids file has those CUIs, but a concord built from something else could still put one in another compendium
(chemicals' DrugCentral, protein's UMLS_UniProtKB), and then attaching it would leave it in two. This writes the
concord as the rule does, takes its HP rows, and counts where the build put each of their CUIs, listing any outside
the disease compendia and leftover UMLS.

    uv run python docs/sources/UMLS/meddra-follows-cui/scripts/find_attached_cuis_elsewhere.py \
        babel_downloads/UMLS/MRCONSO.RRF babel_downloads/UMLS/MRSTY.RRF \
        babel_outputs/intermediate/disease/ids/UMLS <build>/duckdb/parquet data/meddra-follows-cui
"""

import argparse
import os
from collections import Counter

import duckdb

from src.createcompendia import diseasephenotype
from src.prefixes import HP
from src.util import get_repo_root

# Conflated outputs repeat other compendia's cliques.
CONFLATED_FILES = ("DrugChemical", "DrugChemicalConflated", "GeneProtein", "GeneProteinConflated")
# Where an attached CUI belongs: the disease compendia, or umls.txt when its HP term reaches no disease clique.
EXPECTED_FILES = ("Disease", "PhenotypicFeature", "umls")


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("mrconso")
    parser.add_argument("mrsty")
    parser.add_argument("umls_ids", help="the disease pipeline's ids/UMLS")
    parser.add_argument("edge_parquet", help="a build's duckdb/parquet directory (filename=<Compendium>/Edge.parquet)")
    parser.add_argument("outdir", help="where to write UMLS_followers")
    args = parser.parse_args()

    os.makedirs(args.outdir, exist_ok=True)
    followers = os.path.join(args.outdir, diseasephenotype.UMLS_FOLLOWERS_BASENAME)
    diseasephenotype.build_disease_umls_followers(
        args.mrconso, args.mrsty, args.umls_ids, str(get_repo_root() / "input_data" / "badumls"), followers, None
    )
    with open(followers) as inf:
        cuis = sorted({line.split("\t")[2].strip() for line in inf if line.startswith(f"{HP}:")})
    print(f"CUIs UMLS_followers attaches to an HP term: {len(cuis)}")

    rows = duckdb.execute(
        f"SELECT DISTINCT curie, filename FROM read_parquet('{args.edge_parquet}/*/Edge.parquet', hive_partitioning=true) "
        f"WHERE curie IN (SELECT unnest(?)) AND filename NOT IN {CONFLATED_FILES}",
        [cuis],
    ).fetchall()
    print("compendia the build put them in (a CUI in two is counted in each):")
    for filename, n in Counter(filename for _, filename in rows).most_common():
        print(f"  {n}\t{filename}")
    elsewhere = sorted((curie, filename) for curie, filename in rows if filename not in EXPECTED_FILES)
    print(f"in another compendium: {len(elsewhere)}")
    for curie, filename in elsewhere:
        print(f"  {curie}\t{filename}")


if __name__ == "__main__":
    main()
