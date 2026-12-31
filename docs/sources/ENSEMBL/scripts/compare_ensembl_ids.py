"""Compare freshly written ENSEMBL ids files with a finished build's, to see what a change to the download gains and loses.

For each of gene and protein, reads the new ``<pipeline>/ids/ENSEMBL`` (e.g. from ``uv run snakemake gene_ensembl_ids
protein_ensembl_ids``) and the build's from its DuckDB ``Identifier.parquet``, and prints how many IDs are in both,
only in the build, and only in the new file. The build-only IDs are split by whether any of that pipeline's concords
name them: those keep reaching the compendium through the concord, and only the rest would disappear. The new-only IDs
are split the same way: the ones no concord names would become single-identifier cliques.

Both one-sided sets are then grouped by ID space: the ID's alphabetic stem plus its first five digits
(``ENSMUSG00000`` is the mouse reference genome, ``ENSMUSG00185`` the DBA/2J strain, ``WBGene00000`` all of the worm),
which is roughly one space per genome. An ID space the other side has no ID in at all is a genome one side has and the
other lacks; a shared space is the same genome, annotated differently.

Run from the repo root:

    uv run python docs/sources/ENSEMBL/scripts/compare_ensembl_ids.py <build>/duckdb <intermediate directory>

Results are reported in the pull request or issue that changes the download, with the build and date compared.
"""

import sys
from pathlib import Path

import duckdb

PIPELINES = ["gene", "protein"]
TOP_SPACES = 15  # How many ID spaces to print for each one-sided set.


def id_space(column):
    """SQL for an ENSEMBL CURIE's ID space: its alphabetic stem and first five digits."""
    return f"regexp_extract({column}, '^ENSEMBL:([A-Za-z_]+[0-9]{{0,5}})', 1)"


def compare(duckdb_dir, intermediate_dir):
    d, new_dir = Path(duckdb_dir), Path(intermediate_dir)
    db = duckdb.connect()
    db.sql("SET memory_limit='12GB'")
    for pipeline in PIPELINES:
        new_file = new_dir / pipeline / "ids" / "ENSEMBL"
        db.sql(f"""CREATE OR REPLACE TEMP TABLE new AS
                   SELECT DISTINCT column0 AS curie, {id_space("column0")} AS space
                   FROM read_csv('{new_file}', header=false, columns={{'column0': 'VARCHAR'}}, delim='\t')""")
        db.sql(f"""CREATE OR REPLACE TEMP TABLE old AS
                   SELECT DISTINCT curie, {id_space("curie")} AS space FROM '{d}/Identifier.parquet'
                   WHERE filename LIKE '%/intermediate/{pipeline}/ids/ENSEMBL'""")
        db.sql(f"""CREATE OR REPLACE TEMP TABLE conc AS
                   SELECT subj AS curie FROM '{d}/Concord.parquet'
                     WHERE filename LIKE '%/intermediate/{pipeline}/concords/%' AND subj LIKE 'ENSEMBL:%'
                   UNION
                   SELECT obj FROM '{d}/Concord.parquet'
                     WHERE filename LIKE '%/intermediate/{pipeline}/concords/%' AND obj LIKE 'ENSEMBL:%'""")
        db.sql("""CREATE OR REPLACE TEMP TABLE old_only AS
                  SELECT *, curie IN (SELECT curie FROM conc) AS in_concord FROM old
                  WHERE curie NOT IN (SELECT curie FROM new)""")
        db.sql("CREATE OR REPLACE TEMP TABLE new_only AS SELECT * FROM new WHERE curie NOT IN (SELECT curie FROM old)")
        both = db.sql("SELECT count(*) FROM new WHERE curie IN (SELECT curie FROM old)").fetchone()[0]
        n_old_only, n_lost = db.sql("SELECT count(*), count(*) FILTER (WHERE NOT in_concord) FROM old_only").fetchone()
        n_new_only, n_alone = db.sql(
            "SELECT count(*), count(*) FILTER (WHERE curie NOT IN (SELECT curie FROM conc)) FROM new_only"
        ).fetchone()
        print(
            f"== {pipeline}: {both:,} in both; {n_old_only:,} only in the build ({n_lost:,} of them in no concord); "
            f"{n_new_only:,} only in the new file ({n_alone:,} of them in no concord)"
        )
        for label, one_sided, other in [
            ("only in the build, in no concord", "SELECT * FROM old_only WHERE NOT in_concord", "new"),
            ("only in the new file", "SELECT * FROM new_only", "old"),
        ]:
            rows = db.sql(f"""
                SELECT o.space, count(*) AS n, coalesce(any_value(t.n_other), 0) AS n_other
                FROM ({one_sided}) o
                LEFT JOIN (SELECT space, count(*) AS n_other FROM {other} GROUP BY space) t USING (space)
                GROUP BY o.space ORDER BY n DESC, o.space""").fetchall()
            absent = [r for r in rows if r[2] == 0]
            print(
                f"   {label}: {sum(r[1] for r in absent):,} IDs in {len(absent):,} ID spaces the other side lacks, "
                f"{sum(r[1] for r in rows if r[2]):,} in {len(rows) - len(absent):,} ID spaces it shares"
            )
            print(f"     {'ID space':<22} {'IDs':>10} {'other side':>11}")
            for space, n, n_other in rows[:TOP_SPACES]:
                print(f"     {space or '(none)':<22} {n:>10,} {n_other:>11,}")


if __name__ == "__main__":
    if len(sys.argv) != 3:
        sys.exit(f"usage: {sys.argv[0]} <build>/duckdb <intermediate directory>")
    compare(sys.argv[1], sys.argv[2])
