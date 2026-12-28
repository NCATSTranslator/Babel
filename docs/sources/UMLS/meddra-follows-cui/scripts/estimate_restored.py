"""Estimate how many MedDRA codes "a MedDRA code follows its CUI" (#1169) adds to a finished build.

Replays the rule over a build's DuckDB Edge tables rather than rebuilding: a MedDRA code the build doesn't hold
follows its CUI if that CUI is in a Disease or PhenotypicFeature clique (the disease pipeline's attach_followers()) or
in umls.txt (leftover UMLS). Codes whose CUI went to another compendium, or to none, are counted separately; the rule
leaves them out. Each code's CUI comes from MRCONSO, read as umls.read_follower_codes() reads it, so the result is
for that UMLS release, which need not be the one the build used.

It can't see a CUI the build left out of every compendium but the next build would put somewhere, so it is an
estimate. The build's MRCONSO is the release named in its config.yaml (umls_version).

A second table splits the codes that follow their CUI into umls.txt by the Biolink type of that leftover clique: none
of those types registers MEDDRA, which is why leftover UMLS passes it in extra_prefixes.

    uv run python docs/sources/UMLS/meddra-follows-cui/scripts/estimate_restored.py \
        babel_downloads/UMLS/MRCONSO.RRF babel_downloads/UMLS/MRSTY.RRF <build>/duckdb/parquet
"""

import argparse
from collections import Counter, defaultdict

import duckdb

from src.datahandlers.umls import read_follower_codes

FINDING_TUIS = {"T033", "T034"}  # the semantic types the disease pipeline stopped claiming in #818
FOLLOWING_FILES = {"Disease", "PhenotypicFeature", "umls"}
# Conflated outputs repeat other compendia's cliques, so they would count each CURIE twice.
CONFLATED_FILES = ("DrugChemical", "DrugChemicalConflated", "GeneProtein", "GeneProteinConflated")


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("mrconso")
    parser.add_argument("mrsty")
    parser.add_argument("parquet_dir", help="a build's duckdb/parquet directory (filename=<Compendium>/Edge.parquet)")
    args = parser.parse_args()

    tuis = defaultdict(set)
    with open(args.mrsty) as inf:
        for line in inf:
            x = line.split("|")
            tuis[f"UMLS:{x[0]}"].add(x[1])

    db = duckdb.connect()
    rows = db.execute(
        f"""SELECT curie, filename, biolink_type FROM read_parquet('{args.parquet_dir}/*/Edge.parquet', hive_partitioning=true)
            WHERE (curie LIKE 'UMLS:%' OR curie LIKE 'MEDDRA:%') AND filename NOT IN {CONFLATED_FILES}"""
    ).fetchall()
    placed = {curie: filename for curie, filename, _ in rows}
    biolink_types = {curie: biolink_type for curie, _, biolink_type in rows}
    print(f"MEDDRA CURIEs the build holds: {sum(1 for c in placed if c.startswith('MEDDRA:'))}")

    counts = Counter()
    leftover_types = Counter()
    for code, cui in read_follower_codes(args.mrconso).items():
        if code in placed:
            continue
        home = placed.get(cui, "no compendium")
        kind = "T033/T034" if tuis[cui] & FINDING_TUIS else "other semantic types"
        verdict = "follows its CUI into" if home in FOLLOWING_FILES else "stays out; its CUI is in"
        counts[(verdict, home, kind)] += 1
        if home == "umls":
            leftover_types[biolink_types[cui]] += 1
    print("count\toutcome\tCUI's compendium\tCUI's semantic types")
    for (verdict, home, kind), n in sorted(counts.items(), key=lambda item: -item[1]):
        print(f"{n}\t{verdict}\t{home}\t{kind}")
    print("\ncount\tBiolink type of the umls.txt clique the code follows its CUI into")
    for biolink_type, n in leftover_types.most_common():
        print(f"{n}\t{biolink_type}")


if __name__ == "__main__":
    main()
