"""Count the genes on alternate loci that the Ensembl download takes from release 116, and what a build does with them.

For each species in ``config.yaml: ensembl_alternate_loci_gff3s``, reads the ``alternate_loci.gff3.gz`` that
``ensembl.download_alternate_loci()`` writes and the species' new-platform genebuild, and prints:

- how many genes and proteins are on alternate loci, how many of them the genebuild also has, and how many of the
  proteins a concord of the build names (no gene concord named any in 2026jul22);
- how many of the genes are in a Gene clique of their own in the build;
- how many carry an HGNC ID in Ensembl's description, how many HGNC genes those are, and how many of them name an HGNC
  gene whose Gene clique already has an Ensembl ID: the ones joining them to the primary gene would affect.

Run from the repo root, after ``uv run snakemake get_ensembl``:

    uv run python docs/sources/ENSEMBL/scripts/alternate_loci_cliques.py babel_downloads/ENSEMBL/genesets.tsv \\
        <build>/duckdb

Last result (2026-12-16, the 2026jul22 build) is the table in docs/sources/ENSEMBL/Download.md, "Alternate loci and
patches", and in https://github.com/NCATSTranslator/Babel/issues/1436.
"""

import csv
import gzip
import os
import re
import sys
from collections import Counter

import duckdb

from src.datahandlers import ensembl


def hgnc_ids(gff3_file):
    """Return a Counter of the HGNC IDs in the gene descriptions of a GFF3, by number of genes."""
    with gzip.open(gff3_file, "rt") as inf:
        matches = (re.search(r"Acc:(HGNC:\d+)", line) for line in inf if "\tID=gene:" in line)
        return Counter(m[1] for m in matches if m)


def report(manifest_file, duckdb_dir):
    base = os.path.dirname(manifest_file)
    with open(manifest_file, newline="") as inf:
        rows = list(csv.DictReader(inf, delimiter="\t"))
    genebuilds = {r["species"]: os.path.join(base, r["path"]) for r in rows if r["provider"] != ensembl.LEGACY_PROVIDER}
    db = duckdb.connect()
    db.sql("SET memory_limit='12GB'")
    gene_edges = f"'{duckdb_dir}/parquet/filename=Gene/Edge.parquet'"

    def load(table, curies):
        db.sql(f"CREATE OR REPLACE TEMP TABLE {table} AS SELECT unnest($curies) AS curie", params={"curies": curies})

    def count(sql):
        return db.sql(sql).fetchone()[0]

    for row in (r for r in rows if r["provider"] == ensembl.LEGACY_PROVIDER):
        path = os.path.join(base, row["path"])
        genes, proteins = ensembl.read_gff3_ids(path)
        new_genes, new_proteins = ensembl.read_gff3_ids(genebuilds[row["species"]])
        print(f"== {row['species']}: {len(genes):,} genes and {len(proteins):,} proteins on alternate loci")
        print(
            f"   also in the new genebuild: {len(set(genes) & set(new_genes)):,} genes, "
            f"{len(set(proteins) & set(new_proteins)):,} proteins"
        )
        for kind, ids in [("gene", genes), ("protein", proteins)]:
            load("alt", [f"ENSEMBL:{i}" for i in ids])
            concords = f"'{duckdb_dir}/Concord.parquet' WHERE filename LIKE '%/intermediate/{kind}/concords/%'"
            named = count(f"""SELECT count(*) FROM alt WHERE curie IN (SELECT subj FROM {concords})
                              OR curie IN (SELECT obj FROM {concords})""")
            print(f"   {kind}s named by a {kind} concord: {named:,}")
        load("alt", [f"ENSEMBL:{i}" for i in genes])
        alone = count(f"""SELECT count(*) FROM (
            SELECT clique_leader FROM {gene_edges} WHERE clique_leader IN
              (SELECT clique_leader FROM {gene_edges} WHERE curie IN (SELECT curie FROM alt))
            GROUP BY clique_leader HAVING count(*) = 1)""")
        print(f"   genes in a single-identifier Gene clique: {alone:,}")

        hgnc = hgnc_ids(path)
        if hgnc:
            load("hgnc", list(hgnc))
            joined = db.sql(f"""SELECT curie FROM hgnc WHERE curie IN (
                SELECT curie FROM {gene_edges} WHERE clique_leader IN
                  (SELECT clique_leader FROM {gene_edges} WHERE curie LIKE 'ENSEMBL:%'))""").fetchall()
            print(
                f"   genes with an HGNC ID: {hgnc.total():,}, for {len(hgnc):,} HGNC genes; "
                f"{sum(hgnc[curie] for (curie,) in joined):,} where that gene's clique has an Ensembl ID already"
            )


if __name__ == "__main__":
    if len(sys.argv) != 3:
        sys.exit(f"usage: {sys.argv[0]} <genesets.tsv> <build>/duckdb")
    report(sys.argv[1], sys.argv[2])
