"""Predict which Protein/chemical duplicates of a build made before MeSH ownership a build made with it still has.

2026jul22 predates "a UMLS CUI follows its MeSH descriptor" (``docs/sources/UMLS/CuiFollowsMesh.md``), so its duplicate
reports count identifiers that rule has since separated. This applies the rule to that build's own inputs and counts
the UMLS CUIs and MeSH descriptors that stay in both ``Protein`` and a chemical compendium. The limits in
``tests/pipeline/test_compendia_duplicates.py`` come from its output, until a build made with the rule replaces them.

A pipeline's compendia can only hold an identifier that one of its ids files lists or one of its concord pairs names.
So this writes the ownership map with the production code (``umls.write_mesh_ownership()``), drops each pipeline's
claims on CUIs another pipeline owns, as ``apply_mesh_ownership()`` and ``read_cuis_owned_elsewhere()`` do, and calls
a duplicate remaining when both pipelines can still reach it. What it can't see:

- an identifier duplicated for the first time, since it starts from the build's own duplicates;
- newer source data, such as another MeSH year, and any other change to the pipelines since the build;
- the MeSH records with an NCBI Taxon registry number, which taxon now owns (#1240).

It reads the four files ``src/reports/duplicate_curie_routes.py`` does, from a local copy of the build, and a UMLS
download of the release the build used (UMLS 2026AA for 2026jul22; ``uv run snakemake --cores 1 download_umls``, which
needs ``UMLS_API_KEY``). It takes under a minute:

    uv run python docs/sources/UMLS/protein-chemical-duplicates/scripts/predict_remaining_duplicates.py \\
        --build-dir data/2026jul22 --build 2026jul22 \\
        --output docs/sources/UMLS/protein-chemical-duplicates/2026jul22-with-mesh-ownership.md
"""

import argparse
import os
import sys
import tempfile
from collections import defaultdict

import duckdb

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "..", "..", "..")))

from src.datahandlers import umls  # noqa: E402
from src.prefixes import MESH  # noqa: E402
from src.reports.duplicate_curie_routes import (  # noqa: E402
    CONCORD_PARQUET,
    DUCKDB_DUPLICATES_REPORT,
    IDENTIFIER_PARQUET,
    UMLS_DUPLICATES_REPORT,
    chemical_compendia,
    load_duckdb_duplicates,
    load_umls_duplicates,
    spans_pair,
)
from src.util import get_config, sql_str  # noqa: E402

# The two pipelines whose compendia are compared, by their directory under intermediate/.
PIPELINES = ("protein", "chemicals")

# An intermediate file's path from its pipeline directory on, e.g. "protein/ids/UMLS".
RELATIVE_PATH_SQL = "regexp_extract(filename, '/intermediate/(.+)$', 1)"


def write_ownership(con, identifier_parquet, umls_dir, tmpdir):
    """Write the ownership file rule umls_mesh_ownership would have written for the build, and return its path."""

    def export(ids_file):
        path = os.path.join(tmpdir, ids_file.replace("/", "_"))
        con.execute(
            f"""COPY (SELECT curie, coalesce(biolink_type, '') FROM read_parquet({sql_str(identifier_parquet)})
                      WHERE {RELATIVE_PATH_SQL} = {sql_str(ids_file)} ORDER BY curie)
                TO {sql_str(path)} (FORMAT csv, DELIMITER '\t', HEADER false)"""
        )
        if not os.path.getsize(path):
            raise RuntimeError(f"{identifier_parquet} has no rows for {ids_file}")
        return path

    outfile = os.path.join(tmpdir, "mesh_ownership.tsv")
    umls.write_mesh_ownership(
        os.path.join(umls_dir, "MRCONSO.RRF"),
        {pipeline: export(f"{pipeline}/ids/MESH") for pipeline in get_config()["umls_mesh_owning_pipelines"]},
        outfile,
        blocklist_files_by_pipeline={"disease": os.path.join(get_config()["input_directory"], "badumls")},
        non_mesh_umls_ids_files=[export(f"{pipeline}/ids/UMLS") for pipeline in ("gene", "process")],
    )
    return outfile


def find_remaining(con, curies, owners, identifier_parquet, concord_parquet):
    """Return ``{curie: {pipeline: set(files)}}`` for each of ``curies`` that both pipelines can still reach."""

    def owned_elsewhere(curie, pipeline):
        return curie in owners and owners[curie][0] != pipeline

    reached = {curie: {pipeline: set() for pipeline in PIPELINES} for curie in curies}
    con.execute("CREATE OR REPLACE TEMP TABLE probe(curie VARCHAR)")
    con.executemany("INSERT INTO probe VALUES (?)", [(curie,) for curie in curies])
    for file, curie in con.execute(
        f"SELECT {RELATIVE_PATH_SQL}, curie FROM read_parquet({sql_str(identifier_parquet)}) JOIN probe USING (curie)"
    ).fetchall():
        pipeline = file.split("/", 1)[0]
        if pipeline in PIPELINES and not owned_elsewhere(curie, pipeline):
            reached[curie][pipeline].add(file)
    for file, subj, obj in con.execute(
        f"""SELECT {RELATIVE_PATH_SQL}, subj, obj FROM read_parquet({sql_str(concord_parquet)})
            WHERE subj IN (SELECT curie FROM probe) OR obj IN (SELECT curie FROM probe)"""
    ).fetchall():
        pipeline = file.split("/", 1)[0]
        if pipeline in PIPELINES and not owned_elsewhere(subj, pipeline) and not owned_elsewhere(obj, pipeline):
            for curie in {subj, obj} & reached.keys():
                reached[curie][pipeline].add(file)
    return {curie: files for curie, files in reached.items() if all(files.values())}


def render_section(title, before, remaining):
    routes = defaultdict(list)
    for curie, files in sorted(remaining.items()):
        route = tuple(", ".join(f"`{f.split('/', 1)[1]}`" for f in sorted(files[pipeline])) for pipeline in PIPELINES)
        routes[route].append(curie)
    lines = [f"## {title}", "", f"{before:,} in the build, {len(remaining):,} with the rule.", ""]
    lines += ["| still in Protein through | still in chemicals through | count | examples |", "|---|---|---:|---|"]
    for (protein, chemicals), curies in sorted(routes.items(), key=lambda item: (-len(item[1]), item[0])):
        lines.append(f"| {protein} | {chemicals} | {len(curies):,} | {', '.join(f'`{c}`' for c in curies[:3])} |")
    return lines


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--build-dir", required=True, help="Local copy of a build made before MeSH ownership")
    ap.add_argument("--build", required=True, help="The build's name, for the report's title")
    ap.add_argument("--umls-dir", default=os.path.join(get_config()["download_directory"], "UMLS"))
    ap.add_argument("--output", required=True)
    args = ap.parse_args()

    identifier_parquet = os.path.join(args.build_dir, IDENTIFIER_PARQUET)
    concord_parquet = os.path.join(args.build_dir, CONCORD_PARQUET)
    chemicals = chemical_compendia()
    cuis = {
        row["umls_curie"]
        for row in load_umls_duplicates(os.path.join(args.build_dir, UMLS_DUPLICATES_REPORT))
        if spans_pair(row["compendia"], "Protein", chemicals)
    }
    descriptors = {
        row["curie"]
        for row in load_duckdb_duplicates(os.path.join(args.build_dir, DUCKDB_DUPLICATES_REPORT))
        if row["curie"].startswith(f"{MESH}:") and spans_pair(row["compendia"], "Protein", chemicals)
    }

    con = duckdb.connect()
    with tempfile.TemporaryDirectory() as tmpdir:
        owners = umls.read_mesh_ownership(write_ownership(con, identifier_parquet, args.umls_dir, tmpdir))
    remaining = find_remaining(con, cuis | descriptors, owners, identifier_parquet, concord_parquet)

    lines = [
        f"# Protein/chemical duplicates {args.build} would keep with MeSH ownership",
        "",
        "Generated by `scripts/predict_remaining_duplicates.py`, whose docstring says what it can't see.",
        "",
        *render_section("UMLS CUIs", len(cuis), {c: f for c, f in remaining.items() if c in cuis}),
        "",
        *render_section("MeSH descriptors", len(descriptors), {c: f for c, f in remaining.items() if c in descriptors}),
    ]
    with open(args.output, "w") as outf:
        outf.write("\n".join(lines) + "\n")
    print(f"Wrote {args.output}")  # noqa: T201


if __name__ == "__main__":
    main()
