"""Measure ChEBI polymer records whose InChIKey is their repeat unit's, in a build and with issue #1394's fix.

ChEBI draws a polymer as its repeat unit inside a polymer Sgroup (``src/sdfreader.py:POLYMER_SGROUP_TYPES``: SRU,
COP, MON), with a formula such as ``(O3P)n.HO``. InChI ignores Sgroups, so the SDF's ``INCHIKEY`` for such a record,
and its ``PubChem Compound Database Links`` value, describe the repeat unit alone: CHEBI:16838 "polyphosphate" carries
hydrogenphosphate's InChIKey and CID 3681305. UniChem takes the same InChIKey from ChEBI.

The report has two parts:

- **The build.** For every polymer record with an InChIKey: is it in the clique holding that key, and does it lead
  it? For every other ChEBI record with the same InChIKey (a *monomer*): which clique is it in, what leads it, and
  is the clique named after the polymer? Read from the build's DuckDB ``Edge.parquet`` and ``Clique.parquet``.
- **With the fix.** make_chebi_relations() skips a polymer's PubChem Compound links, and write_unichem_concords()
  its UniChem InChIKey. This removes those edges from the build's ``Concord.parquet`` and recomputes connectivity
  among the members of every clique a polymer, a monomer or a polymer's InChIKey is in, to show which monomers would
  no longer share a clique with a polymer. It approximates glom(): it ignores remove_overused_xrefs() and the
  INCHIKEY unique-prefix guard, which only ever remove edges, so it can only overstate what stays merged; and it
  cannot see edges from outside those cliques that the change would let through.

Polymers are found with the pipeline's own ``is_polymer_sgroup_line()``, so this can't drift from the build. The
SDF comes from ``src/datahandlers/chebi.py:pull_chebi()``; say which download the report used. Example::

    uv run python docs/sources/CHEBI/scripts/polymer_inchikeys.py \\
        --sdf babel_downloads/CHEBI/ChEBI_complete.sdf --duckdb-dir data/2026jul22/duckdb --build 2026jul22 \\
        --output docs/sources/CHEBI/polymer-inchikeys-2026jul22.md
"""

import argparse
import glob
import os
import sys
import textwrap

import duckdb

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "..", "..")))

from src.sdfreader import is_polymer_sgroup_line  # noqa: E402

# The concord edges the fix removes, as a SQL condition on Concord.parquet's filename, subj and obj; subj must also be
# a polymer record.
FIXED_EDGES_SQL = (
    "((filename LIKE '%/concords/UNICHEM/UNICHEM_CHEBI' AND obj LIKE 'INCHIKEY:%') OR "
    "(filename LIKE '%/concords/CHEBI' AND obj LIKE 'PUBCHEM.COMPOUND:%'))"
)


def read_sdf_records(sdf):
    """Yield (ChEBI ID, name, is a polymer, InChIKey or None) for each record of a ChEBI SDF.

    A lighter reader than src/sdfreader.read_sdf(), which holds the whole file in memory; the polymer test is the
    pipeline's.
    """
    with open(sdf) as f:
        in_molfile, tag, fields, polymer = True, None, {}, False
        for line in f:
            line = line.rstrip("\n")
            if line == "$$$$":
                yield fields.get("ChEBI ID"), fields.get("ChEBI NAME"), polymer, fields.get("INCHIKEY") or None
                in_molfile, tag, fields, polymer = True, None, {}, False
            elif in_molfile:
                if is_polymer_sgroup_line(line):
                    polymer = True
                elif line == "M  END":
                    in_molfile = False
            elif line.startswith("> <"):
                tag = line[3 : line.index(">", 3)]
            elif tag is not None and line:
                fields.setdefault(tag, line)


def md_escape(text):
    """Escape a ChEBI name for a Markdown table: names such as ``[...](n)`` would otherwise render as links.

    Parentheses are escaped as well as brackets, so the text never holds ``](``: tests/test_docs_links.py's link
    pattern would read ``\\](n)`` as a relative link to ``n``.
    """
    escaped = (text or "").replace("\\", "\\\\")
    for char in "[]()|":
        escaped = escaped.replace(char, "\\" + char)
    return escaped


def md_table(header, rows):
    """Render a Markdown table."""
    lines = ["| " + " | ".join(header) + " |", "|" + "|".join("---" for _ in header) + "|"]
    lines += ["| " + " | ".join(str(c) for c in row) + " |" for row in rows]
    return "\n".join(lines)


def fill(text):
    """Wrap a paragraph to the repository's Markdown width."""
    return textwrap.fill(text, width=100, break_long_words=False, break_on_hyphens=False)


def components(members, edges):
    """Union-find over ``members``: map each member to a representative of its connected component."""
    parent = {m: m for m in members}

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    for a, b in edges:
        if a in parent and b in parent:
            ra, rb = find(a), find(b)
            if ra != rb:
                parent[ra] = rb
    return {m: find(m) for m in members}


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--sdf", required=True, help="ChEBI_complete.sdf")
    parser.add_argument("--duckdb-dir", required=True, help="A build's duckdb directory (Concord.parquet, parquet/)")
    parser.add_argument("--build", required=True, help="Build name, for the report")
    parser.add_argument("--output", required=True, help="Markdown report to write")
    args = parser.parse_args()

    records = list(read_sdf_records(args.sdf))
    name_of = {chebi: md_escape(name) for chebi, name, _, _ in records}
    polymers = {chebi for chebi, _, polymer, _ in records if polymer}
    keyed = [(chebi, key) for chebi, _, polymer, key in records if polymer and key]
    polymer_keys = {key for _, key in keyed}
    monomers = [(chebi, key) for chebi, _, polymer, key in records if not polymer and key in polymer_keys]
    # From the SDF alone, so these counts describe ChEBI's release rather than a build.
    sharing_in_sdf = [(chebi, key) for chebi, key in keyed if key in {k for _, k in monomers}]

    con = duckdb.connect()
    con.execute("CREATE TEMP TABLE r(chebi VARCHAR, inchikey VARCHAR, is_polymer BOOLEAN)")
    con.executemany("INSERT INTO r VALUES (?, ?, true)", keyed)
    con.executemany("INSERT INTO r VALUES (?, ?, false)", monomers)
    con.execute("CREATE TEMP TABLE polymer(chebi VARCHAR)")
    con.executemany("INSERT INTO polymer VALUES (?)", [(c,) for c in sorted(polymers)])
    parquet = os.path.join(args.duckdb_dir, "parquet")
    edges = glob.glob(os.path.join(parquet, "filename=*", "Edge.parquet"))
    cliques = glob.glob(os.path.join(parquet, "filename=*", "Clique.parquet"))
    # m: every member of every clique holding a polymer, a monomer or a polymer's InChIKey.
    # Two filtered scans rather than one table of every Edge row: Gene, Protein and Publication alone are 340M rows.
    con.execute(
        "CREATE TEMP TABLE touched AS SELECT DISTINCT clique_leader FROM read_parquet(?, union_by_name = true) "
        "WHERE curie IN (SELECT chebi FROM r UNION SELECT 'INCHIKEY:' || inchikey FROM r)",
        [edges],
    )
    con.execute(
        "CREATE TEMP TABLE m AS SELECT clique_leader, curie, regexp_extract(filename, 'filename=([^/]+)/', 1) AS "
        "compendium FROM read_parquet(?, filename = true, union_by_name = true) "
        "WHERE clique_leader IN (SELECT clique_leader FROM touched)",
        [edges],
    )
    con.execute(
        "CREATE TEMP TABLE c AS SELECT clique_leader, preferred_name FROM read_parquet(?, union_by_name = true) "
        "WHERE clique_leader IN (SELECT clique_leader FROM m)",
        [cliques],
    )

    rows = con.execute(
        "SELECT r.chebi, r.inchikey, r.is_polymer, own.clique_leader, own.compendium, k.clique_leader, "
        "c.preferred_name FROM r LEFT JOIN m own ON own.curie = r.chebi "
        "LEFT JOIN m k ON k.curie = 'INCHIKEY:' || r.inchikey "
        "LEFT JOIN c ON c.clique_leader = own.clique_leader ORDER BY r.chebi"
    ).fetchall()
    polymer_rows = [row for row in rows if row[2]]
    monomer_rows = [row for row in rows if not row[2]]
    in_key_clique = [row for row in polymer_rows if row[3] is not None and row[3] == row[5]]
    leading = [row for row in in_key_clique if row[3] == row[0]]
    with_monomer = [row for row in in_key_clique if row[1] in {key for _, key in monomers}]
    merged = [row for row in monomer_rows if row[3] is not None and row[3] == row[5]]
    led_by_polymer = [row for row in merged if row[3] in polymers]
    named_after_it = [row for row in led_by_polymer if md_escape(row[6]).lower() == (name_of.get(row[3]) or "").lower()]
    displaced = [row for row in monomer_rows if row[3] is not None and row[3] != row[5]]
    unplaced = [row for row in monomer_rows if row[3] is None]

    # With the fix: the concord edges among these cliques' members, minus the edges the fix removes.
    concord = os.path.join(args.duckdb_dir, "Concord.parquet")
    kept_edges = con.execute(
        "SELECT subj, obj FROM read_parquet(?) WHERE subj IN (SELECT curie FROM m) AND obj IN (SELECT curie FROM m) "
        f"AND NOT (subj IN (SELECT chebi FROM polymer) AND {FIXED_EDGES_SQL})",
        [concord],
    ).fetchall()
    removed_unichem, removed_pubchem = con.execute(
        "SELECT count(*) FILTER (WHERE obj LIKE 'INCHIKEY:%'), count(*) FILTER (WHERE obj LIKE 'PUBCHEM.COMPOUND:%') "
        f"FROM read_parquet(?) WHERE subj IN (SELECT chebi FROM polymer) AND {FIXED_EDGES_SQL}",
        [concord],
    ).fetchone()
    members = [curie for (curie,) in con.execute("SELECT curie FROM m").fetchall()]
    component = components(members, kept_edges)
    polymers_in = {}
    for chebi in polymers:
        if chebi in component:
            polymers_in.setdefault(component[chebi], []).append(chebi)
    still_merged = [row for row in merged if row[0] in component and component[row[0]] in polymers_in]
    separated = [row for row in merged if row not in still_merged]
    with_own_key = [
        row for row in monomer_rows if row[0] in component and component[row[0]] == component.get("INCHIKEY:" + row[1])
    ]

    out = [f"# ChEBI polymer InChIKeys in {args.build}", ""]
    out.append(
        fill(
            "Generated by `docs/sources/CHEBI/scripts/polymer_inchikeys.py` from "
            f"`{os.path.basename(args.sdf)}` and the {args.build} DuckDB export (`Edge.parquet`, `Clique.parquet`, "
            "`Concord.parquet`). A polymer record is one whose molfile has an SRU, COP or MON Sgroup; its InChIKey "
            "describes the repeat unit alone. A monomer is a ChEBI record without one that has the same InChIKey."
        )
    )
    out += ["", "## In the build", ""]
    out.append(
        md_table(
            ["Measure", "Count"],
            [
                ["ChEBI SDF records", f"{len(records):,}"],
                ["Polymer records", f"{len(polymers):,}"],
                ["... with an InChIKey", f"{len(keyed):,}"],
                ["... ... that a non-polymer record also has (from the SDF alone)", f"{len(sharing_in_sdf):,}"],
                [f"... ... in the {args.build} clique holding it", f"{len(in_key_clique):,}"],
                ["... ... ... leading it", f"{len(leading):,}"],
                ["... ... ... whose InChIKey a monomer also has", f"{len(with_monomer):,}"],
                [
                    "Monomers (non-polymer records with a polymer record's InChIKey; from the SDF alone)",
                    f"{len(monomers):,}",
                ],
                ["... in the same clique as the polymer", f"{len(merged):,}"],
                ["... ... whose clique a polymer leads", f"{len(led_by_polymer):,}"],
                ["... ... ... and is named after it", f"{len(named_after_it):,}"],
                ["... in a different clique from their InChIKey", f"{len(displaced):,}"],
                [f"... in no {args.build} clique", f"{len(unplaced):,}"],
            ],
        )
    )
    out += ["", "## With the fix", ""]
    out.append(
        fill(
            "Connectivity among the members of the affected cliques without the edges the fix removes. An "
            "approximation of glom() that can only overstate what stays merged; see the script's docstring."
        )
    )
    out.append("")
    out.append(
        md_table(
            ["Measure", "Count"],
            [
                ["`UNICHEM_CHEBI` polymer -> InChIKey edges removed", f"{removed_unichem:,}"],
                ["`CHEBI` polymer -> PubChem Compound edges removed", f"{removed_pubchem:,}"],
                ["Monomers merged with a polymer that are separated from every polymer", f"{len(separated):,}"],
                ["... still connected to a polymer by other edges", f"{len(still_merged):,}"],
                ["Monomers connected to their own InChIKey", f"{len(with_own_key):,} of {len(monomers):,}"],
            ],
        )
    )
    if still_merged:
        out += ["", "### Monomers still connected to a polymer", ""]
        out.append(
            md_table(
                ["Monomer", "Polymers in its component"],
                [
                    [
                        f"`{row[0]}` {name_of.get(row[0])}",
                        ", ".join(f"`{p}` {name_of.get(p)}" for p in sorted(polymers_in[component[row[0]]])),
                    ]
                    for row in still_merged
                ],
            )
        )
    out += ["", "## Monomers whose clique a polymer leads in the build", ""]
    out.append(fill("Sorted so that cliques named after the polymer come first."))
    out.append("")
    ordered = sorted(led_by_polymer, key=lambda row: (row not in named_after_it, row[0]))
    out.append(
        md_table(
            ["Monomer", "Clique leader", "Clique's preferred name", "Compendium"],
            [
                [f"`{row[0]}` {name_of.get(row[0])}", f"`{row[3]}` {name_of.get(row[3])}", md_escape(row[6]), row[4]]
                for row in ordered
            ],
        )
    )
    if displaced:
        out += ["", "## Monomers in a different clique from their InChIKey in the build", ""]
        out.append(
            md_table(
                ["Monomer", "Its clique", "Clique holding its InChIKey"],
                [
                    [f"`{row[0]}` {name_of.get(row[0])}", f"`{row[3]}` ({row[4]})", f"`{row[5]}` {name_of.get(row[5])}"]
                    for row in displaced
                ],
            )
        )
    out.append("")
    with open(args.output, "w") as f:
        f.write("\n".join(out))
    print("\n".join(out))


if __name__ == "__main__":
    main()
