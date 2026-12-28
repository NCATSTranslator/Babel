"""Count the UMLS CUIs that MRSTY gives a semantic type but that have no English, unsuppressed atom in MRCONSO.

pull_umls() writes labels and synonyms only from atoms that check_mrconso_line() accepts (English, SUPPRESS not "O"
or "E"), so a pipeline that selected one of these CUIs by semantic type wrote it as a clique with no name.
umls.drop_cuis_without_label() now leaves them out of every ids/UMLS (#70).

The CUIs are split by whether they have a suppressed English atom (the ones a label from suppressed atoms would
name) or no English atom at all. Given a build's DuckDB Parquet export (the directory holding
``filename=<Compendium>/Edge.parquet`` and ``Clique.parquet``), it also counts, per compendium, how many of these
CUIs that build has, how many are alone in their clique, and how many are in a clique with no preferred name.

    uv run python docs/sources/UMLS/cuis-without-usable-atom/scripts/count_cuis_without_usable_atom.py \\
        babel_downloads/UMLS/MRCONSO.RRF babel_downloads/UMLS/MRSTY.RRF \\
        --parquet <build>/duckdb/parquet --write-cuis data/cuis-without-usable-atom/cuis.tsv
"""

import argparse
from pathlib import Path

import duckdb

from src.datahandlers.umls import check_mrconso_line

# Conflated compendia repeat their members' cliques, so they are left out of the per-compendium counts.
CONFLATED_COMPENDIA = ("DrugChemicalConflated", "GeneProteinConflated")


def find_cuis_without_usable_atom(mrconso, mrsty):
    """Return a dict of ``UMLS:C...`` -> "suppressed English atoms only" or "no English atom", for every CUI in
    MRSTY with no atom that check_mrconso_line() accepts."""
    with open(mrsty) as inf:
        typed = {line.split("|", 1)[0] for line in inf}
    usable = set()
    english = set()
    with open(mrconso) as inf:
        for line in inf:
            x = line.split("|", 2)
            if x[1] != "ENG":
                continue
            english.add(x[0])
            if check_mrconso_line(line):
                usable.add(x[0])
    return {
        f"UMLS:{cui}": ("suppressed English atoms only" if cui in english else "no English atom")
        for cui in sorted(typed - usable)
    }


def count_in_build(cuis, parquet_dir):
    """Count, per compendium of a build's Parquet export, the given CUIs it holds, alone or in unnamed cliques."""
    db = duckdb.connect()
    db.execute("CREATE TABLE cuis (curie VARCHAR)")
    db.executemany("INSERT INTO cuis VALUES (?)", [(curie,) for curie in cuis])
    edges = str(Path(parquet_dir) / "filename=*" / "Edge.parquet")
    cliques = str(Path(parquet_dir) / "filename=*" / "Clique.parquet")
    return db.execute(
        f"""
        SELECT e.filename,
               count(*) AS cuis,
               count(*) FILTER (c.clique_identifier_count = 1) AS alone_in_clique,
               count(*) FILTER (coalesce(c.preferred_name, '') = '') AS in_unnamed_clique
        FROM read_parquet('{edges}', hive_partitioning = true) e
        JOIN cuis USING (curie)
        JOIN read_parquet('{cliques}', hive_partitioning = true) c
          ON c.filename = e.filename AND c.clique_leader = e.clique_leader
        WHERE e.filename NOT IN {CONFLATED_COMPENDIA}
        GROUP BY e.filename
        ORDER BY cuis DESC, e.filename
        """
    ).fetchall()


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("mrconso")
    parser.add_argument("mrsty")
    parser.add_argument("--parquet", help="a build's duckdb/parquet directory, to count these CUIs per compendium")
    parser.add_argument("--write-cuis", help="write each CUI and its kind to this TSV")
    args = parser.parse_args()

    cuis = find_cuis_without_usable_atom(args.mrconso, args.mrsty)
    if args.write_cuis:
        Path(args.write_cuis).parent.mkdir(parents=True, exist_ok=True)
        with open(args.write_cuis, "w") as outf:
            for curie, kind in cuis.items():
                outf.write(f"{curie}\t{kind}\n")

    print("| CUIs with a semantic type but no usable atom | count |")
    print("|---|---|")
    for kind in ("suppressed English atoms only", "no English atom"):
        print(f"| {kind} | {sum(1 for k in cuis.values() if k == kind):,} |")
    print(f"| total | {len(cuis):,} |")

    if args.parquet:
        rows = count_in_build(cuis, args.parquet)
        print()
        print("| compendium | these CUIs | alone in their clique | in a clique with no name |")
        print("|---|---|---|---|")
        for filename, n, alone, unnamed in rows:
            print(f"| {filename} | {n:,} | {alone:,} | {unnamed:,} |")
        print(f"| total | {sum(r[1] for r in rows):,} | {sum(r[2] for r in rows):,} | {sum(r[3] for r in rows):,} |")


if __name__ == "__main__":
    main()
