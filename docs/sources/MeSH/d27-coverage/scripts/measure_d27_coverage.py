"""Measure which MeSH D27 "Chemical Actions and Uses" descriptors reach a finished build, and where they land.

No pipeline claims D27 (src/datahandlers/mesh/tree_numbers.py), so a descriptor that is only in D27 has no row in
any ``ids/MESH``. (One that is also in a tree a pipeline claims can have a row, because of that tree.) A concord can
still put a D27-only descriptor into a compendium (glom() takes every CURIE a concord names), so "Babel leaves D27
out" describes the ids files, not the output. This counts both halves: which D27 descriptors are in the build's
DuckDB ``Edge`` table, which are not, and what cliques the ones that are present sit in.

Inputs:

- ``--mesh-year``: the MeSH year the build was made from. With any other year, descriptors NLM added or retired in
  between count as missing or present for the wrong reason. It is ``mesh_year`` in the build's ``config.yaml``;
  builds from before that setting, 2026jul22 among them, read NLM's top-level dump, which was MeSH 2024. The year's
  dump is downloaded into ``--work-dir`` by the build's own fetch_mesh_nt() (about 120 MB compressed, 2 GB
  decompressed) and reused if already there.
- ``--build``: a finished build's DuckDB Parquet export, as ``babel-duckdb-checks`` takes it: a local build or
  ``duckdb/parquet/`` directory, a URL, or the name of a build published under https://stars.renci.org/var/babel/.
  Every compendium's ``Edge.parquet`` and ``Clique.parquet`` must be there; the other tables aren't read. A local
  copy is much faster, since the script scans every ``Edge.parquet`` twice. 2026jul22 is not published there, so it
  has to be read from a local copy.

Example, with 2026jul22 copied to ``data/2026jul22/`` (under a minute once the MeSH dump is downloaded):

    uv run python docs/sources/MeSH/d27-coverage/scripts/measure_d27_coverage.py \\
        --mesh-year 2024 --work-dir data/d27-coverage --build data/2026jul22 --build-name 2026jul22 \\
        --output-dir docs/sources/MeSH/d27-coverage

Writes ``README.md`` (the summary) and ``d27_descriptors.tsv`` (one row per D27 descriptor and compendium it is in)
to ``--output-dir``.
"""

import argparse
import csv
import json
import os
import sys
import tempfile
import textwrap

import duckdb
import pyoxigraph

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "..", "..", "..")))

from src.datahandlers.mesh import MESH_IRI_PREFIX, fetch_mesh_nt  # noqa: E402
from src.reports.duckdb_checks import find_missing_compendium_tables, find_parquet_files  # noqa: E402
from src.tools.duckdb_checks.cli import resolve_parquet_root  # noqa: E402

TREE_NUMBER_PREDICATE = "<http://id.nlm.nih.gov/mesh/vocab#treeNumber>"
LABEL_PREDICATE = "<http://www.w3.org/2000/01/rdf-schema#label>"
D27 = "D27"


def fetch_mesh(mesh_year, work_dir):
    """Download the MeSH dump for ``mesh_year`` into work_dir unless it is there. Return its path and its source
    record ({"mesh_year", "url", "sha1"}), which is written last, so a dump without one is downloaded again."""
    nt_path = os.path.join(work_dir, f"mesh{mesh_year}.nt")
    source_path = os.path.join(work_dir, f"mesh{mesh_year}-source.json")
    if not (os.path.exists(nt_path) and os.path.exists(source_path)):
        source = fetch_mesh_nt(mesh_year, nt_path)
        with open(source_path, "w") as outf:
            json.dump(source, outf, indent=2)
    with open(source_path) as inf:
        return nt_path, json.load(inf)


def read_d27_descriptors(mesh_nt):
    """Return ({MESH:Dnnn -> sorted tree numbers}, {MESH:Dnnn -> label}) for every descriptor with a D27 tree number.

    N-Triples puts one triple on a line, and a treeNumber triple holds only IRIs, so a line split is exact for
    those; it is several times faster than parsing the 2 GB file with pyoxigraph, which reads only the labels
    wanted. mesh.nt is as normalize_mesh_nt() leaves it, with no year in its IRIs."""
    trees, label_lines = {}, {}
    with open(mesh_nt, encoding="utf-8") as inf:
        for line in inf:
            if TREE_NUMBER_PREDICATE not in line and LABEL_PREDICATE not in line:
                continue
            subject, predicate, obj = line.split(" ", 2)
            curie = f"MESH:{subject[1:-1].removeprefix(MESH_IRI_PREFIX)}"
            if predicate == TREE_NUMBER_PREDICATE:
                trees.setdefault(curie, []).append(obj.split(" ")[0][1:-1].removeprefix(MESH_IRI_PREFIX))
            elif predicate == LABEL_PREDICATE and curie.startswith("MESH:D"):
                label_lines[curie] = line
    d27 = {curie: sorted(ts) for curie, ts in trees.items() if any(t.split(".")[0] == D27 for t in ts)}
    labels = {
        curie: next(iter(pyoxigraph.parse(label_lines[curie], format=pyoxigraph.RdfFormat.N_TRIPLES))).object.value
        for curie in d27
        if curie in label_lines
    }
    return d27, labels


def find_build_files(parquet_root):
    """Return find_parquet_files(parquet_root), raising if any compendium lacks its Edge or Clique table.

    With one missing, that compendium's descriptors would be reported as not in the build. A compendium with neither
    table (nor Node) can't be seen from the files, so the README lists the compendia read."""
    files_by_table = find_parquet_files(parquet_root)
    missing = {t: c for t, c in find_missing_compendium_tables(files_by_table).items() if t in ("Edge", "Clique")}
    if missing:
        raise ValueError(f"{parquet_root} is incomplete; compendia without each table: {missing}")
    return files_by_table


def query_build(files_by_table, descriptors):
    """Look the D27 descriptors up in the build. Return the sorted names of the compendia read, and {CURIE ->
    [{compendium, clique_leader, biolink_type, clique_size, chebi_members}, ...]} for each descriptor the build's
    Edge table holds: one entry per compendium, since a build can wrongly put a CURIE in two, and this report is
    where that should show rather than stop it."""
    db = duckdb.connect()
    db.execute("INSTALL httpfs; LOAD httpfs;")
    for table in ("Edge", "Clique"):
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
    compendia = sorted(f.rsplit("/", 2)[-2].removeprefix("filename=") for f in files_by_table["Edge"])
    return compendia, found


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


def write_report(output_dir, build, parquet_root, compendia, mesh_source, descriptors, labels, found):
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

    remote = parquet_root.startswith(("http://", "https://"))
    source = f"`{parquet_root}`" if remote else "a local copy of its `duckdb/parquet/`"
    with open(os.path.join(output_dir, "README.md"), "w") as outf:
        outf.write(
            wrap_markdown(
                f"""# MeSH D27 "Chemical Actions and Uses" in build {build}

Generated by [`scripts/measure_d27_coverage.py`](scripts/measure_d27_coverage.py), whose docstring has the
command; don't edit by hand. It lists every descriptor with a D27 tree number in MeSH {mesh_source["mesh_year"]},
the year the build was made from (`{mesh_source["url"]}`, SHA-1 `{mesh_source["sha1"]}`), and looks each one up in
the DuckDB `Edge` table of build {build} ({source}). [`../Ingestion.md`](../Ingestion.md) ("Coverage audit") says
what this means for Babel. [`d27_descriptors.tsv`](d27_descriptors.tsv) has a row per descriptor and compendium it
is in, and one for each descriptor in none.

The {len(compendia)} compendia read, so that one missing from the copy of the build can be noticed:
{", ".join(f"`{c}`" for c in compendia)}.

## Descriptors in the build

A descriptor "only in D27" has no tree number outside it. No pipeline claims D27, so it has no row in any
`ids/MESH`, and is in the build only because a concord brought it into some clique. One also in another tree may
instead have an `ids/MESH` row, because a pipeline claims that other tree, so only the first row measures what
concords bring in.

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
    parser.add_argument("--mesh-year", required=True, help="The MeSH year the build was made from, such as 2024.")
    parser.add_argument("--work-dir", required=True, help="Where to download the MeSH dump, or find it.")
    parser.add_argument(
        "--build", required=True, help="A published build's name, a local build or Parquet dir, or a URL."
    )
    parser.add_argument(
        "--build-name", help="The build's name for the report, when --build is a local path. Default: --build."
    )
    parser.add_argument("--output-dir", required=True, help="Where to write README.md and d27_descriptors.tsv.")
    args = parser.parse_args(argv)

    # First, so that an incomplete copy of the build fails before the MeSH download.
    parquet_root = resolve_parquet_root(args.build)
    files_by_table = find_build_files(parquet_root)
    mesh_nt, mesh_source = fetch_mesh(args.mesh_year, args.work_dir)
    descriptors, labels = read_d27_descriptors(mesh_nt)
    if not descriptors:
        raise ValueError(f"No descriptor in {mesh_nt} has a {D27} tree number")
    compendia, found = query_build(files_by_table, descriptors)
    build_name = args.build_name or args.build
    write_report(args.output_dir, build_name, parquet_root, compendia, mesh_source, descriptors, labels, found)
    print(f"{len(descriptors):,} D27 descriptors, {len(found):,} in the build; wrote {args.output_dir}")


if __name__ == "__main__":
    main()
