"""Find ChEBI records whose InChIKey describes only a repeat unit, and what that key does to a build's cliques.

ChEBI draws a polymer, or a class such as "aldose", as a repeat unit inside a structural repeat unit (SRU) Sgroup:
``M  STY ... SRU`` in the molfile, with a formula such as ``(O3P)n.HO``. The SDF's ``INCHI`` and ``INCHIKEY`` for
such a record describe the repeat unit alone, because InChI ignores Sgroups. So CHEBI:16838 "polyphosphate" carries
hydrogenphosphate's InChIKey, NBIIXXVUZAFLBC-UHFFFAOYSA-L, and the SDF's PubChem Compound link for it is the
hydrogenphosphate CID. UniChem takes the same InChIKey from ChEBI, so Babel's concords join the repeat-unit record to
whatever monomer has that structure.

For every SDF record with an SRU Sgroup and an InChIKey, this reports whether a build put it in the clique holding
that InChIKey, and for every *other* ChEBI record with the same InChIKey (the monomer, which should own the key)
which clique it is in, what leads that clique and what the clique is called. The clique data come from the build's
DuckDB ``Edge.parquet`` and ``Clique.parquet`` exports. Example::

    uv run python docs/sources/CHEBI/scripts/repeat_unit_inchikeys.py \\
        --sdf babel_downloads/CHEBI/ChEBI_complete.sdf \\
        --parquet-dir data/2026jul22/duckdb/parquet --build 2026jul22 \\
        --output docs/sources/CHEBI/repeat-unit-inchikeys-2026jul22.md

The SDF is downloaded by ``src/datahandlers/chebi.py:pull_chebi()``; any recent one will do, but say which.
"""

import argparse
import glob
import os
import textwrap

import duckdb


def read_sdf_records(sdf):
    """Yield (ChEBI ID, name, has an SRU Sgroup, InChIKey or None) for each record of a ChEBI SDF."""
    with open(sdf) as f:
        in_molfile, tag, fields, repeat_unit = True, None, {}, False
        for line in f:
            line = line.rstrip("\n")
            if line == "$$$$":
                yield fields.get("ChEBI ID"), fields.get("ChEBI NAME"), repeat_unit, fields.get("INCHIKEY") or None
                in_molfile, tag, fields, repeat_unit = True, None, {}, False
            elif in_molfile:
                # "M  STY  n  i1 t1  i2 t2 ...": Sgroup index and type pairs after the count.
                if line.startswith("M  STY") and "SRU" in line.split()[4::2]:
                    repeat_unit = True
                elif line == "M  END":
                    in_molfile = False
            elif line.startswith("> <"):
                tag = line[3 : line.index(">", 3)]
            elif tag is not None and line:
                fields.setdefault(tag, line)


def md_table(header, rows):
    """Render a Markdown table."""
    lines = ["| " + " | ".join(header) + " |", "|" + "|".join("---" for _ in header) + "|"]
    lines += ["| " + " | ".join(str(c) for c in row) + " |" for row in rows]
    return "\n".join(lines)


def md_escape(text):
    """Escape a ChEBI name for a Markdown table: names such as ``[...](n)`` would otherwise render as links."""
    return (text or "").replace("\\", "\\\\").replace("[", "\\[").replace("]", "\\]").replace("|", "\\|")


def fill(text):
    """Wrap a paragraph to the repository's Markdown width."""
    return textwrap.fill(text, width=100, break_long_words=False, break_on_hyphens=False)


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--sdf", required=True, help="ChEBI_complete.sdf")
    parser.add_argument("--parquet-dir", required=True, help="A build's duckdb/parquet directory")
    parser.add_argument("--build", required=True, help="Build name, for the report")
    parser.add_argument("--output", required=True, help="Markdown report to write")
    args = parser.parse_args()

    records = list(read_sdf_records(args.sdf))
    name_of = {chebi: md_escape(name) for chebi, name, _, _ in records}
    repeat_units = {chebi for chebi, _, repeat_unit, _ in records if repeat_unit}
    keyed = [(chebi, key) for chebi, _, repeat_unit, key in records if repeat_unit and key]
    repeat_unit_keys = {key for _, key in keyed}
    monomers = [(chebi, key) for chebi, _, repeat_unit, key in records if not repeat_unit and key in repeat_unit_keys]

    con = duckdb.connect()
    con.execute("CREATE TEMP TABLE r(chebi VARCHAR, inchikey VARCHAR, is_repeat_unit BOOLEAN)")
    con.executemany("INSERT INTO r VALUES (?, ?, true)", keyed)
    con.executemany("INSERT INTO r VALUES (?, ?, false)", monomers)
    edges = glob.glob(os.path.join(args.parquet_dir, "filename=*", "Edge.parquet"))
    cliques = glob.glob(os.path.join(args.parquet_dir, "filename=*", "Clique.parquet"))
    # One scan of every compendium's Edge table (conflations are exported as Conflation.parquet instead), kept to
    # the records' own CURIEs and their InChIKeys.
    con.execute(
        "CREATE TEMP TABLE e AS SELECT clique_leader, curie, regexp_extract(filename, 'filename=([^/]+)/', 1) AS "
        "compendium FROM read_parquet(?, filename = true, union_by_name = true) WHERE "
        "curie IN (SELECT chebi FROM r UNION SELECT 'INCHIKEY:' || inchikey FROM r)",
        [edges],
    )
    con.execute(
        "CREATE TEMP TABLE c AS SELECT clique_leader, preferred_name FROM read_parquet(?, union_by_name = true) "
        "WHERE clique_leader IN (SELECT clique_leader FROM e)",
        [cliques],
    )
    rows = con.execute(
        "SELECT r.chebi, r.inchikey, r.is_repeat_unit, own.clique_leader, own.compendium, k.clique_leader, "
        "c.preferred_name FROM r LEFT JOIN e own ON own.curie = r.chebi "
        "LEFT JOIN e k ON k.curie = 'INCHIKEY:' || r.inchikey "
        "LEFT JOIN c ON c.clique_leader = own.clique_leader ORDER BY r.chebi"
    ).fetchall()
    repeat_rows = [row for row in rows if row[2]]
    monomer_rows = [row for row in rows if not row[2]]

    in_key_clique = [row for row in repeat_rows if row[3] is not None and row[3] == row[5]]
    leading = [row for row in in_key_clique if row[3] == row[0]]
    with_monomer = [row for row in in_key_clique if row[1] in {key for _, key in monomers}]
    monomer_with_repeat_unit = [row for row in monomer_rows if row[3] is not None and row[3] == row[5]]
    led_by_repeat_unit = [row for row in monomer_with_repeat_unit if row[3] in repeat_units]
    named_after_it = [
        row for row in led_by_repeat_unit if md_escape(row[6]).lower() == (name_of.get(row[3]) or "").lower()
    ]
    displaced = [row for row in monomer_rows if row[3] is not None and row[3] != row[5]]
    unplaced = [row for row in monomer_rows if row[3] is None]

    out = [f"# ChEBI repeat-unit InChIKeys in {args.build}", ""]
    out.append(
        fill(
            "Generated by `docs/sources/CHEBI/scripts/repeat_unit_inchikeys.py` from "
            f"`{os.path.basename(args.sdf)}` and the {args.build} DuckDB `Edge.parquet` and `Clique.parquet` "
            "exports. A repeat-unit record is one whose molfile has an SRU (structural repeat unit) Sgroup; its "
            "InChIKey describes the repeat unit alone. A monomer is a ChEBI record without one that has the same "
            "InChIKey."
        )
    )
    out += ["", "## Counts", ""]
    out.append(
        md_table(
            ["Measure", "Count"],
            [
                ["ChEBI SDF records", f"{len(records):,}"],
                ["Repeat-unit records (SRU Sgroup)", f"{len(repeat_units):,}"],
                ["... with an InChIKey", f"{len(keyed):,}"],
                [f"... in the {args.build} clique holding that InChIKey", f"{len(in_key_clique):,}"],
                ["... ... leading it", f"{len(leading):,}"],
                ["... ... whose InChIKey a monomer also has", f"{len(with_monomer):,}"],
                ["Monomers (non-repeat-unit records with a repeat-unit record's InChIKey)", f"{len(monomers):,}"],
                ["... in the same clique as the repeat-unit record", f"{len(monomer_with_repeat_unit):,}"],
                ["... ... whose clique a repeat-unit record leads", f"{len(led_by_repeat_unit):,}"],
                ["... ... ... and is named after it", f"{len(named_after_it):,}"],
                ["... in a different clique from their InChIKey", f"{len(displaced):,}"],
                [f"... in no {args.build} clique", f"{len(unplaced):,}"],
            ],
        )
    )
    out += ["", "## Monomers whose clique a repeat-unit record leads", ""]
    out.append(fill("Sorted so that cliques named after the repeat-unit record come first."))
    out.append("")
    ordered = sorted(led_by_repeat_unit, key=lambda row: (row not in named_after_it, row[0]))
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
        out += ["", "## Monomers in a different clique from their InChIKey", ""]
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
