"""Measure which MeSH D27 "Chemical Actions and Uses" descriptors reach a finished build, and where they land.

No pipeline claims D27 (src/datahandlers/mesh/tree_numbers.py), so no D27 descriptor has a row in any
``ids/MESH``. A concord can still put one into a compendium (glom() takes every CURIE a concord names), so
"Babel leaves D27 out" describes the ids files, not the output. This counts both halves: which D27 descriptors
are in the build's DuckDB ``Edge`` table, which are not, and what cliques the ones that are present sit in.

Inputs are the build's own MeSH downloads -- ``mesh.nt`` (rule get_mesh), read for ``meshv:treeNumber``
triples; ``labels`` (rule get_mesh_labels); ``rdf_source.json`` for the MeSH year -- and a finished build's
DuckDB Parquet export, which is either a published build's name (read in place from stars.renci.org over
HTTP), a local build or ``duckdb/parquet/`` directory, or a URL, as ``babel-duckdb-checks`` takes it. A local
copy is much faster: the script scans every compendium's ``Edge.parquet`` twice. Example (about a minute
over a local copy, most of it the 2 GB ``mesh.nt`` scan):

    uv run python docs/sources/MeSH/d27-coverage/scripts/measure_d27_coverage.py \\
        --mesh-dir babel_downloads/MESH --build 2026jul22 --output-dir docs/sources/MeSH/d27-coverage

With a local copy, pass its directory as ``--build`` and the build's name as ``--build-name``.

Writes ``README.md`` (the summary) and ``d27_descriptors.tsv`` (one row per D27 descriptor) to
``--output-dir``. The MeSH year should match the build's ``mesh_year``, or descriptors NLM added or retired in
between count as missing or present for the wrong reason; the README records both.
"""

import argparse
import csv
import json
import os
import sys
import tempfile
import textwrap

import duckdb

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "..", "..", "..")))

from src.datahandlers.mesh import MESH_IRI_PREFIX  # noqa: E402
from src.reports.duckdb_checks import find_parquet_files  # noqa: E402
from src.tools.duckdb_checks.cli import resolve_parquet_root  # noqa: E402

TREE_NUMBER_PREDICATE = "<http://id.nlm.nih.gov/mesh/vocab#treeNumber>"
D27 = "D27"


def read_descriptor_trees(mesh_nt):
    """Return {MESH:Dnnn -> sorted tree numbers} for every descriptor in mesh.nt that has a D27 tree number.

    N-Triples puts one triple on a line, and a treeNumber triple holds only IRIs, so a line split is exact
    here; it is several times faster than parsing the 2 GB file with pyoxigraph. mesh.nt is the file rule
    get_mesh normalizes (normalize_mesh_nt), whose IRIs carry no year."""
    trees = {}
    with open(mesh_nt) as inf:
        for line in inf:
            if TREE_NUMBER_PREDICATE not in line:
                continue
            subject, predicate, obj, _dot = line.split(" ", 3)
            if predicate != TREE_NUMBER_PREDICATE:
                continue
            ui = subject[1:-1].removeprefix(MESH_IRI_PREFIX)
            tree = obj[1:-1].removeprefix(MESH_IRI_PREFIX)
            trees.setdefault(f"MESH:{ui}", []).append(tree)
    return {curie: sorted(ts) for curie, ts in trees.items() if any(t.split(".")[0] == D27 for t in ts)}


def read_labels(labels_file, curies):
    """Return {CURIE -> label} from the MESH/labels file (CURIE<TAB>label) for the CURIEs asked for."""
    labels = {}
    with open(labels_file) as inf:
        for line in inf:
            curie, _, label = line.rstrip("\n").partition("\t")
            if curie in curies:
                labels[curie] = label
    return labels


def query_build(files_by_table, descriptors):
    """Return {CURIE -> [{compendium, clique_leader, biolink_type, clique_size, chebi_members}, ...]} for each D27
    descriptor the build's Edge table holds: one entry per compendium, since a build can wrongly put a CURIE in
    two, and this report is where that should show rather than stop it."""
    db = duckdb.connect()
    db.execute("INSTALL httpfs; LOAD httpfs;")
    for table in ("Edge", "Clique"):
        if not files_by_table[table]:
            raise ValueError(f"The build has no {table}.parquet")
        file_list = ", ".join("'" + f.replace("'", "''") + "'" for f in files_by_table[table])
        db.execute(f"CREATE VIEW {table} AS SELECT * FROM read_parquet([{file_list}], hive_partitioning = true)")
    with tempfile.NamedTemporaryFile("w", suffix=".tsv", delete=False) as tsv:
        tsv.write("curie\n")
        tsv.writelines(f"{curie}\n" for curie in descriptors)
    try:
        db.execute(f"CREATE TABLE d27 AS SELECT * FROM read_csv('{tsv.name}', delim='\t', header=true, quote='')")
    finally:
        os.unlink(tsv.name)
    db.execute("CREATE TABLE hits AS SELECT e.curie, e.clique_leader, e.filename FROM Edge e JOIN d27 USING (curie)")
    rows = db.execute(
        """
        WITH chebi AS (
            SELECT e.filename, e.clique_leader, string_agg(DISTINCT e.curie, ' ' ORDER BY e.curie) AS members
            FROM Edge e JOIN (SELECT DISTINCT filename, clique_leader FROM hits) h USING (filename, clique_leader)
            WHERE e.curie LIKE 'CHEBI:%'
            GROUP BY ALL
        )
        SELECT h.curie, h.filename, h.clique_leader, c.biolink_type, c.clique_identifier_count, chebi.members
        FROM hits h
        LEFT JOIN Clique c USING (filename, clique_leader)
        LEFT JOIN chebi USING (filename, clique_leader)
        ORDER BY h.curie, h.filename
        """
    ).fetchall()
    found = {}
    for curie, compendium, leader, biolink_type, size, chebi in rows:
        found.setdefault(curie, []).append(
            {
                "compendium": compendium,
                "clique_leader": leader,
                "biolink_type": biolink_type or "",
                "clique_size": size,
                "chebi_members": chebi or "",
            }
        )
    return found


def wrap_markdown(text, width=100):
    """Re-wrap each prose paragraph of ``text`` to ``width`` columns, the repository's Markdown line length
    (rumdl MD013), leaving headings and tables alone, so the generated file passes lint as written."""
    blocks = []
    for block in text.strip("\n").split("\n\n"):
        if block.startswith(("#", "|")):
            blocks.append(block)
        else:
            blocks.append(textwrap.fill(" ".join(block.split()), width, break_long_words=False, break_on_hyphens=False))
    return "\n\n".join(blocks) + "\n"


def markdown_table(header, rows):
    """A Markdown table, with numbers right-aligned and thousands-separated."""
    numeric = [all(isinstance(row[i], int) for row in rows) for i in range(len(header))]
    lines = [
        "| " + " | ".join(header) + " |",
        "|" + "|".join("---:" if n else "---" for n in numeric) + "|",
    ]
    for row in rows:
        lines.append("| " + " | ".join(f"{v:,}" if isinstance(v, int) else str(v) for v in row) + " |")
    return "\n".join(lines)


def write_report(output_dir, build, parquet_root, mesh_source, descriptors, labels, found):
    """Write d27_descriptors.tsv and README.md into output_dir.

    The TSV has one row per descriptor and compendium it is in, and one row for a descriptor in none."""
    os.makedirs(output_dir, exist_ok=True)
    records = []
    for curie, trees in sorted(descriptors.items()):
        other = [t for t in trees if t.split(".")[0] != D27]
        for hit in found.get(curie, [{}]):
            records.append(
                {
                    "curie": curie,
                    "label": labels.get(curie, ""),
                    "d27_only": "yes" if not other else "no",
                    "other_trees": " ".join(other),
                    "compendium": hit.get("compendium", ""),
                    "clique_leader": hit.get("clique_leader", ""),
                    "biolink_type": hit.get("biolink_type", ""),
                    "clique_size": hit.get("clique_size", ""),
                    "chebi_members": hit.get("chebi_members", ""),
                }
            )
    with open(os.path.join(output_dir, "d27_descriptors.tsv"), "w", newline="") as outf:
        writer = csv.DictWriter(outf, fieldnames=list(records[0]), delimiter="\t", lineterminator="\n")
        writer.writeheader()
        writer.writerows(records)

    d27_only = {curie for curie, trees in descriptors.items() if all(t.split(".")[0] == D27 for t in trees)}

    def count(only, present):
        return sum(1 for c in descriptors if (c in d27_only) == only and (c in found) == present)

    summary = [
        ["Only in D27", count(True, True), count(True, False), count(True, True) + count(True, False)],
        ["Also in another tree", count(False, True), count(False, False), count(False, True) + count(False, False)],
        ["All", len(found), len(descriptors) - len(found), len(descriptors)],
    ]

    groups = {}
    for r in records:
        if r["d27_only"] == "yes" and r["compendium"]:
            key = (r["compendium"], r["biolink_type"], r["clique_leader"].split(":")[0], bool(r["chebi_members"]))
            groups[key] = groups.get(key, 0) + 1
    landing = [
        [f"`{c}`", f"`{t}`", leader, "yes" if chebi else "no", n]
        for (c, t, leader, chebi), n in sorted(groups.items(), key=lambda kv: (-kv[1], kv[0]))
    ]

    def listing(rows):
        return [
            [f"`{r['curie']}`", r["label"], f"`{r['compendium']}`", f"`{r['clique_leader']}`", r["clique_size"]]
            for r in rows
        ]

    elsewhere = listing(
        r for r in records if r["d27_only"] == "yes" and r["compendium"] and r["compendium"] != "ChemicalEntity"
    )
    in_two = listing(r for r in records if len(found.get(r["curie"], [])) > 1)
    listing_header = ["Descriptor", "Label", "Compendium", "Clique leader", "Clique size"]
    in_two_section = (
        markdown_table(listing_header, in_two)
        if in_two
        else "None: every descriptor in the build is in one compendium."
    )

    year = mesh_source.get("mesh_year", "unknown")
    remote = parquet_root.startswith(("http://", "https://"))
    source = f"`{parquet_root}`" if remote else "a local copy of its `duckdb/parquet/`"
    with open(os.path.join(output_dir, "README.md"), "w") as outf:
        outf.write(
            wrap_markdown(
                f"""# MeSH D27 "Chemical Actions and Uses" in build {build}

Generated by [`scripts/measure_d27_coverage.py`](scripts/measure_d27_coverage.py); don't edit by hand. It
lists every descriptor with a D27 tree number in MeSH {year} (`{mesh_source.get("url", "")}`, SHA-1
`{mesh_source.get("sha1", "")}`) and looks each one up in the DuckDB `Edge` table of build {build}
({source}). No pipeline claims D27, so none of these is in an `ids/MESH`: a descriptor is in the build
only because a concord brought it into some clique. [`../Ingestion.md`](../Ingestion.md) ("Coverage audit")
says what this means for Babel. [`d27_descriptors.tsv`](d27_descriptors.tsv) has a row per descriptor and
compendium it is in, and one for each descriptor in none.

## Descriptors in the build

A descriptor "only in D27" has no tree number outside it. One also in another tree may be in the build because
a pipeline claims that other tree.

{markdown_table(["D27 descriptors", "In the build", "Not in the build", "Total"], summary)}

## Where the descriptors only in D27 land

"ChEBI member" says whether the clique also holds a `CHEBI:` CURIE. The ones checked by hand are ChEBI role
terms, which `ids/CHEBI` leaves out too (it takes only descendants of `CHEBI:24431` "chemical entity"). A
descriptor in two compendia counts once in each, so this table adds up to more than the one above.

{markdown_table(["Compendium", "Clique type", "Leader prefix", "ChEBI member", "Descriptors"], landing)}

## Descriptors only in D27 outside ChemicalEntity

{markdown_table(listing_header, elsewhere)}

## Descriptors in two compendia

A CURIE should be in one compendium at most. These D27 descriptors, whichever trees they are in, are in more.

{in_two_section}
"""
            )
        )


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument(
        "--mesh-dir", required=True, help="The build's MESH download directory, with mesh.nt, labels, rdf_source.json."
    )
    parser.add_argument(
        "--build", required=True, help="A published build's name, a local build or Parquet dir, or a URL."
    )
    parser.add_argument(
        "--build-name", help="The build's name for the report, when --build is a local path. Default: --build."
    )
    parser.add_argument("--output-dir", required=True, help="Where to write README.md and d27_descriptors.tsv.")
    args = parser.parse_args(argv)

    with open(os.path.join(args.mesh_dir, "rdf_source.json")) as inf:
        mesh_source = json.load(inf)
    descriptors = read_descriptor_trees(os.path.join(args.mesh_dir, "mesh.nt"))
    if not descriptors:
        raise ValueError(f"No descriptor in {args.mesh_dir}/mesh.nt has a {D27} tree number")
    labels = read_labels(os.path.join(args.mesh_dir, "labels"), descriptors.keys())
    parquet_root = resolve_parquet_root(args.build)
    found = query_build(find_parquet_files(parquet_root), descriptors)
    build_name = args.build_name or args.build
    write_report(args.output_dir, build_name, parquet_root, mesh_source, descriptors, labels, found)
    print(f"{len(descriptors):,} D27 descriptors, {len(found):,} in the build; wrote {args.output_dir}")


if __name__ == "__main__":
    main()
