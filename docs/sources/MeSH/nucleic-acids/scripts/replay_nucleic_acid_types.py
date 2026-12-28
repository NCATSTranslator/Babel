#!/usr/bin/env python
"""Measure what typing MeSH's nucleic acids as biolink:NucleicAcidEntity (#1579) changes in a finished build.

It takes the MeSH types today's code writes to ``chemicals/ids/MESH``, and re-types every clique of the build that
holds a record typed NucleicAcidEntity, with the production ``create_typed_sets()``. It reports:

- the type each clique had and the type it gets;
- the identifiers ``write_compendium()`` would drop, because neither Biolink nor
  ``config.yaml: chemical_extra_prefixes_by_biolink_class`` allows their prefix for NucleicAcidEntity;
- the cliques whose preferred identifier changes prefix, since each class ranks its prefixes differently.

It first re-types the same cliques with the types the build itself declared, and raises if that doesn't reproduce
the build's own types, because then the "after" column can't be trusted either.

A replay sees only the chemical cliques the build already made. A record that was only in a Protein clique, as most
of ``tree_numbers.NUCLEIC_ACID_SCRS`` were until #1580, is listed as being in no chemical clique.

Usage, from the repository root. ``<build>`` holds a build's ``duckdb/`` directory. The first command
takes about a minute and needs the MeSH download (``rule get_mesh``); the second takes a few seconds::

    uv run snakemake -c 1 babel_outputs/intermediate/chemicals/ids/MESH
    PYTHONPATH=. uv run python docs/sources/MeSH/nucleic-acids/scripts/replay_nucleic_acid_types.py \\
        --build <build> --mesh-ids babel_outputs/intermediate/chemicals/ids/MESH \\
        --csv docs/sources/MeSH/nucleic-acids/2026jul22.csv > docs/sources/MeSH/nucleic-acids/2026jul22.md
"""

import argparse
import csv
from collections import Counter, defaultdict
from pathlib import Path

import duckdb

from src.babel_utils import read_identifier_file
from src.categories import NUCLEIC_ACID_ENTITY
from src.createcompendia.chemicals import create_typed_sets
from src.util import get_biolink_model_toolkit, get_config
from src.utils.extra_prefixes import extra_prefixes_from_config


def allowed_prefixes(biolink_type):
    """The prefixes write_compendium() keeps for a chemical clique of this type, most preferred first."""
    config = get_config()
    registered = get_biolink_model_toolkit(config["biolink_version"]).get_element(biolink_type).id_prefixes
    extra = extra_prefixes_from_config("chemical_extra_prefixes_by_biolink_class")(biolink_type)
    return list(dict.fromkeys([*registered, *extra]))


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--build", required=True, type=Path)
    parser.add_argument("--mesh-ids", required=True, help="chemicals/ids/MESH, as written by today's code")
    parser.add_argument("--csv", required=True, help="write one row per clique here")
    args = parser.parse_args()

    _, mesh_types = read_identifier_file(args.mesh_ids)
    nucleic = sorted(curie for curie, t in mesh_types.items() if t == NUCLEIC_ACID_ENTITY)

    db = duckdb.connect()
    db.execute("CREATE TABLE nucleic AS SELECT unnest(?::VARCHAR[]) AS curie", [nucleic])
    parquet = args.build / "duckdb" / "parquet"
    # A type added to chemical_outputs since the build has no directory in it.
    edges = [parquet / f"filename={o.removesuffix('.txt')}" / "Edge.parquet" for o in get_config()["chemical_outputs"]]
    edges = [str(path) for path in edges if path.exists()]
    db.execute("CREATE VIEW edge AS SELECT * FROM read_parquet(?, union_by_name = true)".replace("?", repr(edges)))
    db.execute("""CREATE TABLE hit AS SELECT DISTINCT filename, clique_leader FROM edge
                  WHERE curie_prefix = 'MESH' AND curie IN (SELECT curie FROM nucleic)""")
    db.execute(
        "CREATE TABLE member AS SELECT filename, clique_leader, curie FROM edge JOIN hit USING (filename, clique_leader)"
    )
    names = {}
    for (output,) in db.execute("SELECT DISTINCT filename FROM hit").fetchall():
        path = parquet / f"filename={output}" / "Clique.parquet"
        names |= dict(
            db.execute(
                f"SELECT clique_leader, preferred_name FROM read_parquet('{path}') "
                "WHERE clique_leader IN (SELECT clique_leader FROM hit WHERE filename = ?)",
                [output],
            ).fetchall()
        )
    declared, food_types = {}, {}
    for filename, curie, biolink_type in db.execute(
        f"""SELECT filename, curie, biolink_type FROM read_parquet('{args.build / "duckdb" / "Identifier.parquet"}')
            WHERE filename LIKE '%/chemicals/ids/%' AND curie IN (SELECT curie FROM member)"""
    ).fetchall():
        (food_types if filename.endswith("DRUGBANK_food_extracts") else declared)[curie] = biolink_type

    cliques = defaultdict(list)
    for output, leader, curie in db.execute("SELECT * FROM member ORDER BY ALL").fetchall():
        cliques[(leader, output)].append(curie)

    def retype(members, types):
        ((biolink_type, _),) = create_typed_sets([frozenset(members)], types, food_types).items()
        return biolink_type.removeprefix("biolink:")

    rows, mismatches = [], []
    kept = allowed_prefixes(NUCLEIC_ACID_ENTITY)
    for (leader, output), members in sorted(cliques.items()):
        prefixes = {curie: curie.split(":", 1)[0] for curie in members}
        old_types = {c: declared[c] for c in members if c in declared}
        if retype(members, old_types) != output:
            mismatches.append((leader, output, retype(members, old_types)))
        after = retype(members, old_types | {c: mesh_types[c] for c in members if c in mesh_types})
        dropped, new_leader_prefix = [], ""
        if after == NUCLEIC_ACID_ENTITY.removeprefix("biolink:"):
            dropped = [c for c in members if prefixes[c] not in kept]
            first = min((p for p in prefixes.values() if p in kept), key=kept.index)
            new_leader_prefix = first if first != prefixes[leader] else ""
        rows.append(
            (leader, names.get(leader) or "", output, after, " ".join(dropped), new_leader_prefix, " ".join(members))
        )
    if mismatches:
        raise RuntimeError(f"The replay doesn't reproduce the build's type for {len(mismatches)}: {mismatches[:10]}")

    with open(args.csv, "w", newline="", encoding="utf-8") as outf:
        writer = csv.writer(outf, lineterminator="\n")
        writer.writerow(["leader", "name", "type_before", "type_after", "dropped", "new_leader_prefix", "members"])
        writer.writerows(rows)

    def table(header, body):
        print("| " + " | ".join(header) + " |\n|" + "---|" * len(header))
        for row in body:
            print("| " + " | ".join(str(cell) for cell in row) + " |")
        print()

    print(f"# MeSH nucleic acids re-typed over {args.build.resolve().name}\n")
    print("Written by `scripts/replay_nucleic_acid_types.py`, whose docstring says how to run it.")
    print(f"One row per clique is in [`{Path(args.csv).name}`]({Path(args.csv).name}).\n")
    print(f"- MeSH records typed NucleicAcidEntity: {len(nucleic):,}")
    in_a_clique = {curie for members in cliques.values() for curie in members}
    print(f"- Of those, in no chemical clique of the build: {len(set(nucleic) - in_a_clique):,}")
    print(f"- Chemical cliques holding one: {len(rows):,}")
    print(f"- Cliques that become NucleicAcidEntity: {sum(r[3] == 'NucleicAcidEntity' for r in rows):,}\n")
    print("## Type before and after\n")
    table(
        ["Before", "After", "Cliques"],
        [(b, a, f"{n:,}") for (b, a), n in Counter((r[2], r[3]) for r in rows).most_common()],
    )
    print("## Identifiers dropped\n")
    drops = [(r[0], r[1], c) for r in rows for c in r[4].split()]
    print(f"{len(drops)} identifiers.\n")
    if drops:
        table(["Clique", "Name", "Dropped"], drops[:20])
    print("## Preferred identifiers that change prefix\n")
    moves = Counter((r[0].split(":")[0], r[5]) for r in rows if r[5])
    print(f"{sum(moves.values())} cliques.\n")
    if moves:
        table(["From", "To", "Cliques"], [(b, a, n) for (b, a), n in moves.most_common()])


if __name__ == "__main__":
    main()
