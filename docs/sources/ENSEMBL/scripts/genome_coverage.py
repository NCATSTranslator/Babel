"""Tabulate, for each downloaded Ensembl genebuild, how many of its IDs a finished build already had.

For every genebuild in the manifest ``pull_ensembl()`` writes (``babel_downloads/ENSEMBL/genesets.tsv``), reads its
gene and translation IDs with the production ``read_gff3_ids()`` and counts how many of them were in the build's
``gene/ids/ENSEMBL`` and ``protein/ids/ENSEMBL``, and how many any of the build's concords name. A genome with none of
its IDs in the build's ids files is one the build did not download; if concords name its IDs, those IDs already reached
the compendia through them, joined to whatever the concord maps them to.

Each genome is put in one group:

- ``strain``: a strain, breed, subspecies or second assembly of a species, i.e. an Ensembl production name with more
  than two parts (``mus_musculus_dba2j``, ``ovis_aries_gca011170295v1``, ``colobus_angolensis_palliatus``);
- ``reannotated``: any other genome that the build had none of the IDs of, but whose ID stem (``ENSBTAG``) the build's
  ids files did have: a reference genome the new FTP has only as a newer annotation, with new IDs;
- ``species``: any other genome.

Run from the repo root (reading every GFF3 takes several minutes even in parallel):

    uv run python docs/sources/ENSEMBL/scripts/genome_coverage.py babel_downloads/ENSEMBL/genesets.tsv \\
        <legacy species_EnsemblVertebrates.txt> <build>/duckdb data/ensembl-ftp/genome_coverage.tsv

The legacy species list is the one ``config.yaml: ensembl_legacy_species_list_url`` names; it supplies the display
name. Prints totals per group (genomes the build had none of, split by whether concords name them) and writes one
row per genome to the output TSV. Results are reported in the issue or pull request that relies on them.
"""

import csv
import os
import sys
import tempfile
from multiprocessing import Pool

import duckdb

from src.datahandlers import ensembl


def _read(args):
    species, path = args
    genes, proteins = ensembl.read_gff3_ids(path)
    return species, genes, proteins


def tabulate(manifest_file, legacy_species_file, duckdb_dir, out_file):
    with open(legacy_species_file) as inf:
        display_names = {row["species"]: row["name"] for row in ensembl.parse_legacy_species_list(inf.read())}
    db = duckdb.connect()
    db.sql("SET memory_limit='12GB'")
    with tempfile.TemporaryDirectory(dir=os.path.dirname(os.path.abspath(out_file))) as tmp:
        staged = os.path.join(tmp, "ids.tsv")
        with open(staged, "w") as outf, Pool() as pool:
            for species, genes, proteins in pool.imap_unordered(_read, ensembl.read_manifest(manifest_file)):
                for pipeline, local_ids in [("gene", genes), ("protein", proteins)]:
                    outf.writelines(f"{species}\t{pipeline}\tENSEMBL:{i}\n" for i in local_ids)
        db.sql(f"""CREATE TABLE ids AS SELECT * FROM read_csv('{staged}', header=false, delim='\t', quote='',
                     columns={{'species': 'VARCHAR', 'pipeline': 'VARCHAR', 'curie': 'VARCHAR'}})""")
    db.sql(f"""CREATE TABLE old AS SELECT DISTINCT curie,
                 CASE WHEN filename LIKE '%/gene/ids/ENSEMBL' THEN 'gene' ELSE 'protein' END AS pipeline
               FROM '{duckdb_dir}/Identifier.parquet' WHERE filename LIKE '%/intermediate/%/ids/ENSEMBL'""")
    db.sql(f"""CREATE TABLE conc AS
               SELECT subj AS curie FROM '{duckdb_dir}/Concord.parquet' WHERE subj LIKE 'ENSEMBL:%'
               UNION SELECT obj FROM '{duckdb_dir}/Concord.parquet' WHERE obj LIKE 'ENSEMBL:%'""")
    stem = "regexp_extract(curie, '^ENSEMBL:([A-Za-z_]+)', 1)"
    old_stems = {r[0] for r in db.sql(f"SELECT DISTINCT {stem} FROM old").fetchall()}
    genome_stems = dict(
        db.sql(f"SELECT species, mode({stem}) FROM ids WHERE pipeline = 'gene' GROUP BY species").fetchall()
    )
    per = db.sql("""
        SELECT species,
               count(*) FILTER (WHERE pipeline = 'gene') AS genes,
               count(*) FILTER (WHERE pipeline = 'gene' AND (curie, pipeline) IN (SELECT curie, pipeline FROM old))
                 AS genes_in_build,
               count(*) FILTER (WHERE pipeline = 'gene' AND curie IN (SELECT curie FROM conc)) AS genes_in_concords,
               count(*) FILTER (WHERE pipeline = 'protein') AS proteins,
               count(*) FILTER (WHERE pipeline = 'protein' AND (curie, pipeline) IN (SELECT curie, pipeline FROM old))
                 AS proteins_in_build,
               count(*) FILTER (WHERE pipeline = 'protein' AND curie IN (SELECT curie FROM conc)) AS proteins_in_concords
        FROM ids GROUP BY species ORDER BY species""").fetchall()
    columns = ["group", "species", "display_name", "genes", "genes_in_build", "genes_in_concords", "proteins",
               "proteins_in_build", "proteins_in_concords"]  # fmt: skip

    def group(species, genes_in_build, proteins_in_build):
        if len(species.split("_")) > 2:
            return "strain"
        if genes_in_build == 0 and proteins_in_build == 0 and genome_stems.get(species) in old_stems:
            return "reannotated"
        return "species"

    rows = [[group(r[0], r[2], r[5]), r[0], display_names.get(r[0], ""), *r[1:]] for r in per]
    with open(out_file, "w", newline="") as outf:
        writer = csv.writer(outf, delimiter="\t", lineterminator="\n")
        writer.writerow(columns)
        writer.writerows(rows)

    print(f"{len(rows)} genomes; per group, the genomes the build had no gene or protein ID from in its ids files:")
    for group_name in ["species", "strain", "reannotated"]:
        for named in [True, False]:
            subset = [r for r in rows if r[0] == group_name and r[4] == 0 and r[7] == 0 and (r[5] + r[8] > 0) == named]
            print(
                f"  {group_name}, {'named' if named else 'not named'} by concords: {len(subset)} genomes, "
                f"{sum(r[3] for r in subset):,} gene IDs ({sum(r[5] for r in subset):,} in concords), "
                f"{sum(r[6] for r in subset):,} protein IDs ({sum(r[8] for r in subset):,} in concords)"
            )


if __name__ == "__main__":
    if len(sys.argv) != 5:
        sys.exit(f"usage: {sys.argv[0]} <genesets.tsv> <species_EnsemblVertebrates.txt> <build>/duckdb <out.tsv>")
    tabulate(*sys.argv[1:])
