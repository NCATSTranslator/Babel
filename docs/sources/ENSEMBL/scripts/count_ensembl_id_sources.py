"""Count where a build's ENSEMBL identifiers come from: the Ensembl download's ids files, or concords.

The Ensembl download (``rule get_ensembl``) feeds the build only through two ids files,
``gene/ids/ENSEMBL`` and ``protein/ids/ENSEMBL``; every join between an Ensembl id and another
vocabulary comes from a concord built from someone else's data (NCBI's ``gene2ensembl`` for genes,
UniProt for proteins). So the question "what would the build lose without the Ensembl download?" is
"how many ENSEMBL CURIEs in Gene.txt / Protein.txt are in that pipeline's ids file and in none of its
concords?". This script answers it from a build's DuckDB exports (``Identifier.parquet``,
``Concord.parquet`` and the per-compendium ``Edge.parquet``; see docs/DataFormats.md), and also says
how many come in only through concords, which the Ensembl download never sees.

Run from the repo root, pointing at a build's ``duckdb/`` export directory:

    uv run python docs/sources/ENSEMBL/scripts/count_ensembl_id_sources.py <build>/duckdb

Last result (2026-12-10, the 2026jul22 build, whose Ensembl download came from BioMart):

    Gene:    17,284,916 ENSEMBL CURIEs; 3,675,090 only from ids/ENSEMBL; 11,406,658 only from concords
    Protein: 19,790,770 ENSEMBL CURIEs; 3,052,956 only from ids/ENSEMBL; 10,471,771 only from concords

Needs ~12 GB of RAM for the protein pass.
"""

import sys
from pathlib import Path

import duckdb

# (pipeline directory under intermediate/, compendium name under duckdb/parquet/)
PIPELINES = [("gene", "Gene"), ("protein", "Protein")]


def count(duckdb_dir):
    """Return {compendium: (ensembl_curies, only_from_ids_file, only_from_concords)} for gene and protein."""
    d = Path(duckdb_dir)
    db = duckdb.connect()
    db.sql("SET memory_limit='12GB'")
    results = {}
    for pipeline, compendium in PIPELINES:
        db.sql(f"""
            CREATE OR REPLACE TEMP TABLE ids AS
            SELECT DISTINCT curie FROM '{d}/Identifier.parquet'
            WHERE filename LIKE '%/intermediate/{pipeline}/ids/ENSEMBL'
        """)
        db.sql(f"""
            CREATE OR REPLACE TEMP TABLE conc AS
            SELECT subj AS curie FROM '{d}/Concord.parquet'
              WHERE filename LIKE '%/intermediate/{pipeline}/concords/%' AND subj LIKE 'ENSEMBL:%'
            UNION
            SELECT obj FROM '{d}/Concord.parquet'
              WHERE filename LIKE '%/intermediate/{pipeline}/concords/%' AND obj LIKE 'ENSEMBL:%'
        """)
        db.sql(f"""
            CREATE OR REPLACE TEMP TABLE e AS
            SELECT DISTINCT curie FROM '{d}/parquet/filename={compendium}/Edge.parquet' WHERE curie LIKE 'ENSEMBL:%'
        """)
        results[compendium] = db.sql("""
            SELECT count(*),
                   count(*) FILTER (WHERE curie IN (SELECT curie FROM ids) AND curie NOT IN (SELECT curie FROM conc)),
                   count(*) FILTER (WHERE curie NOT IN (SELECT curie FROM ids))
            FROM e
        """).fetchone()
    return results


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit(f"usage: {sys.argv[0]} <build>/duckdb")
    for compendium, (total, ids_only, concords_only) in count(sys.argv[1]).items():
        print(
            f"{compendium}: {total:,} ENSEMBL CURIEs; {ids_only:,} only from ids/ENSEMBL; "
            f"{concords_only:,} only from concords"
        )
