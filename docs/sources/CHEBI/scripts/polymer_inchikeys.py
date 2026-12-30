"""Measure ChEBI polymers that carry their repeat unit's structure, in a build and with issue #1394's fix.

ChEBI draws a polymer as its repeat unit inside a polymer Sgroup (``src/sdfreader.py:POLYMER_SGROUP_TYPES``: SRU,
COP, MON), with a formula such as ``(O3P)n.HO``. InChI ignores Sgroups, so the SDF's ``INCHIKEY`` for such a record,
and its ``PubChem Compound Database Links`` value, describe the repeat unit alone: CHEBI:16838 "polyphosphate" carries
hydrogenphosphate's InChIKey and CID 3681305. UniChem takes the same InChIKey from ChEBI. Where the unit is a substance
of its own, ``chemicals.find_unit_structure_chebis()`` finds the polymer and the build leaves out both links.

The Markdown report has two parts:

- **The build.** For every such polymer, and every non-polymer ChEBI record with the same InChIKey but for its
  protonation (a *monomer*): which clique is it in, what leads it, and is the clique named after the polymer? Read
  from the build's DuckDB ``Edge.parquet`` and ``Clique.parquet``.
- **With the fix.** The chemical pipeline's own ``combine_unichem()`` and ``build_untyped_compendia()``, run twice over
  a slice of the build's ``Concord.parquet``: with every edge, and without the ones the fix leaves out. Both runs
  apply ``--badxrefs``, so the difference is the polymer rule's alone. The report compares the two, including any
  clique the fix *joins*: remove_overused_xrefs() drops a CID two ChEBI records claim, so taking a polymer's claim
  away lets the other record's through. It also lists the polymers whose clique still has an InChIKey, which is some
  other structure's, and counts the polymers the ChemicalParent conflation would group with a monomer, by the cliques'
  InChIKeys alone (chemicalparent.py's salts and carbon test are left out).

The slice is every concord edge within two steps of the cliques in question, plus every other claim on those edges'
objects, so that the InChIKey guard and the overused-xref filter see what they would see in a build. It leaves out
identifier types and the CUI-follows-MeSH filter, and a build older than #1207 has UniChem's keys for PubChem's CIDs
rather than PubChem's own. Its first run is checked against the build: ``--check-badxrefs`` names the pairs the
build applied (none, for 2026jul22 and earlier), and the report says how many cliques come out the same.

That comparison needs a build made before the fix, such as 2026jul22. A later build's concords already lack the edges
the fix leaves out, so both runs come out the same; there, read "Monomers in a clique with a polymer", which should be
0, and ``--kept-output``. docs/sources/CHEBI/README.md says when to run this again, and which DuckDB checks cover the
builds in between.

``--kept-output`` lists the polymers that keep their structure, with what each shares a clique with in the build. It is
what CHEBI_POLYMERS_WITH_ANOTHER_SOURCES_STRUCTURE was reviewed from: look for a record named for one molecule.

The SDF comes from ``src/datahandlers/chebi.py:pull_chebi()``; say which download the report used. Example, which takes
about a minute::

    uv run python docs/sources/CHEBI/scripts/polymer_inchikeys.py \\
        --sdf babel_downloads/CHEBI/ChEBI_complete.sdf --duckdb-dir data/2026jul22/duckdb --build 2026jul22 \\
        --output docs/sources/CHEBI/polymer-inchikeys-2026jul22.md \\
        --kept-output docs/sources/CHEBI/polymer-structures-kept-2026jul22.tsv
"""

import argparse
import contextlib
import glob
import io
import os
import sys
import tempfile
import textwrap
from collections import defaultdict

import duckdb
import jsonlines

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "..", "..")))

from src.createcompendia import chemicals  # noqa: E402
from src.createcompendia.chemicalparent import split_inchikey  # noqa: E402
from src.sdfreader import POLYMER_SGROUP_KEY, read_sdf  # noqa: E402
from src.util import get_config  # noqa: E402

# A build's concord for each of config.yaml's chemical_structure_concords, for builds made before it had its own.
UNICHEM_COPY = {"PUBCHEM_INCHIKEY": "UNICHEM_PUBCHEM.COMPOUND", "GTOPDB": "UNICHEM_GTOPDB"}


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


def cids_of(props):
    """The PubChem CIDs an SDF record links to, as CURIEs."""
    values = chemicals.split_chebi_sdf_values(props.get(chemicals.CHEBI_SDF_KEY_PUBCHEM, []))
    return {f"PUBCHEM.COMPOUND:{value}" for value in values}


def parent_keys(curies):
    """The InChIKeys among some CURIEs, without their protonation block. ChEBI has none that isn't from InChI v1."""
    return {split_inchikey(curie)[0] for curie in curies if curie.startswith("INCHIKEY:")}


def load_slice(con, concord, seeds):
    """Load the concord edges around ``seeds`` into the table ``slice`` (concord, subj, obj). See the module docstring.

    ``concord`` names each edge's file: ``UNICHEM_CHEBI``, ``DrugCentral``, ...
    """
    con.execute("CREATE TEMP TABLE near(curie VARCHAR)")
    con.executemany("INSERT INTO near VALUES (?)", [(curie,) for curie in sorted(seeds)])
    rows = (
        "SELECT regexp_extract(filename, '([^/]+)$', 1) AS concord, subj, obj FROM read_parquet(?) "
        "WHERE filename LIKE '%/chemicals/concords/%' AND "
    )
    for step in ("one", "two"):
        con.execute(
            f"CREATE TEMP TABLE {step} AS {rows} (subj IN (SELECT curie FROM near) OR obj IN (SELECT curie FROM near))",
            [concord],
        )
        con.execute(f"INSERT INTO near SELECT subj FROM {step} UNION SELECT obj FROM {step}")
    # Sorted, since a concord's row order decides which of two conflicting links glom() applies, and a scan's order
    # varies from run to run.
    con.execute(
        f"CREATE TEMP TABLE slice AS SELECT DISTINCT * FROM ({rows} obj IN (SELECT obj FROM two) "
        "UNION ALL SELECT * FROM two) ORDER BY ALL",
        [concord],
    )


def replay(con, excluded, badxrefs):
    """Glom the slice as the chemical pipeline would, and return {CURIE: its clique, a frozenset}.

    :param excluded: ChEBI polymers whose UniChem InChIKey and ChEBI PubChem links to leave out.
    :param badxrefs: the bad-xref file to apply.
    """
    config = get_config()
    present = {name for (name,) in con.execute("SELECT DISTINCT concord FROM slice").fetchall()}
    structure = [f"UNICHEM_{source}" for source in config["unichem_datasources"]]
    structure += [
        UNICHEM_COPY[name] if UNICHEM_COPY.get(name) in present else name
        for name in config["chemical_structure_concords"]
    ]
    with tempfile.TemporaryDirectory() as tmp:

        def write(name):
            """Write one concord's slice, returning its path, or None if it has no rows."""
            rows = [
                (subj, obj)
                for subj, obj in con.execute("SELECT subj, obj FROM slice WHERE concord = ?", [name]).fetchall()
                if not (
                    subj in excluded
                    and (name == "UNICHEM_CHEBI" or (name == "CHEBI" and obj.startswith("PUBCHEM.COMPOUND:")))
                )
            ]
            if not rows:
                return None
            path = os.path.join(tmp, name)
            with open(path, "w") as f:
                f.writelines(f"{subj}\txref\t{obj}\n" for subj, obj in rows)
            return path

        partial, untyped = os.path.join(tmp, "partial"), os.path.join(tmp, "untyped")
        with contextlib.redirect_stdout(io.StringIO()):  # Both functions print each file they read.
            chemicals.combine_unichem([path for path in map(write, structure) if path], partial)
            chemicals.build_untyped_compendia(
                [path for path in map(write, config["chemical_concords"]) if path],
                [],
                partial,
                untyped,
                os.path.join(tmp, "types"),
                os.path.join(tmp, "metadata.yaml"),
                [],
                badxrefs=badxrefs,
                # The slice names the IDs the build did. For a build that replaced retired ones, its
                # applied_badxrefs.txt lists the pairs under both IDs.
                chebi_replacements={},
            )
        with jsonlines.open(untyped) as reader:
            cliques = [frozenset(clique) for clique in reader]
    return {curie: clique for clique in cliques for curie in clique}


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--sdf", required=True, help="ChEBI_complete.sdf")
    parser.add_argument("--duckdb-dir", required=True, help="A build's duckdb directory (Concord.parquet, parquet/)")
    parser.add_argument("--build", required=True, help="Build name, for the report")
    parser.add_argument("--badxrefs", default=chemicals.CHEMICAL_BAD_XREFS, help="Bad xrefs both replays apply")
    parser.add_argument("--check-badxrefs", default=os.devnull, help="Bad xrefs the build itself applied")
    parser.add_argument("--output", required=True, help="Markdown report to write")
    parser.add_argument("--kept-output", required=True, help="TSV of the polymers that keep their structure to write")
    args = parser.parse_args()

    records = read_sdf(args.sdf, chemicals.CHEBI_SDF_KEYS | {POLYMER_SGROUP_KEY})
    name_of = {chebi: md_escape(props["chebiname"][0]) for chebi, props in records.items()}
    key_of = {
        chebi: "INCHIKEY:" + props[chemicals.CHEBI_SDF_KEY_INCHIKEY][0]
        for chebi, props in records.items()
        if props.get(chemicals.CHEBI_SDF_KEY_INCHIKEY)
    }
    polymers = {chebi for chebi, props in records.items() if POLYMER_SGROUP_KEY in props}
    unit = chemicals.find_unit_structure_chebis(records)
    listed = unit & chemicals.CHEBI_POLYMERS_WITH_ANOTHER_SOURCES_STRUCTURE
    kept = {chebi for chebi in polymers - unit if chebi in key_of or cids_of(records[chebi])}
    unit_keys = {key_of[chebi] for chebi in unit}
    unit_parents = parent_keys(unit_keys)
    monomers = {chebi for chebi, key in key_of.items() if chebi not in polymers and parent_keys([key]) <= unit_parents}

    con = duckdb.connect()
    parquet = os.path.join(args.duckdb_dir, "parquet")
    types = [name.removesuffix(".txt") for name in get_config()["chemical_outputs"]]

    def files(table):
        return [f for t in types for f in glob.glob(os.path.join(parquet, f"filename={t}", f"{table}.parquet"))]

    con.execute("CREATE TEMP TABLE seed(curie VARCHAR)")
    seeds = polymers | monomers | unit_keys | {cid for chebi in unit for cid in cids_of(records[chebi])}
    con.executemany("INSERT INTO seed VALUES (?)", [(curie,) for curie in sorted(seeds)])
    # m: every member of every chemical clique holding a seed, with its label and the clique's name and type. Two
    # filtered scans, since a DISTINCT over every chemical edge (256M rows) takes longer than all the rest.
    con.execute(
        "CREATE TEMP TABLE touched AS SELECT DISTINCT clique_leader FROM read_parquet(?, union_by_name = true) "
        "WHERE curie IN (SELECT curie FROM seed)",
        [files("Edge")],
    )
    con.execute(
        "CREATE TEMP TABLE m AS SELECT DISTINCT clique_leader, curie, "
        "regexp_extract(filename, 'filename=([^/]+)/', 1) AS compendium "
        "FROM read_parquet(?, filename = true, union_by_name = true) "
        "WHERE clique_leader IN (SELECT clique_leader FROM touched)",
        [files("Edge")],
    )
    leader_of, compendium_of, members_of = {}, {}, defaultdict(set)
    for leader, curie, compendium in con.execute("SELECT * FROM m").fetchall():
        leader_of[curie], compendium_of[curie] = leader, compendium
        members_of[leader].add(curie)
    preferred_name = dict(
        con.execute(
            "SELECT clique_leader, preferred_name FROM read_parquet(?, union_by_name = true) "
            "WHERE clique_leader IN (SELECT clique_leader FROM m)",
            [files("Clique")],
        ).fetchall()
    )
    label_of = dict(
        con.execute(
            "SELECT DISTINCT curie, label FROM read_parquet(?, union_by_name = true) "
            "WHERE curie IN (SELECT curie FROM m) AND label <> ''",
            [files("Node")],
        ).fetchall()
    )

    merged = sorted(
        chebi for chebi in monomers if chebi in leader_of and any(p in unit for p in members_of[leader_of[chebi]])
    )
    led_by_polymer = [chebi for chebi in merged if leader_of[chebi] in polymers]
    named_after_it = [
        chebi
        for chebi in led_by_polymer
        if md_escape(preferred_name[leader_of[chebi]]).lower() == name_of[leader_of[chebi]].lower()
    ]

    load_slice(con, os.path.join(args.duckdb_dir, "Concord.parquet"), seeds | set(leader_of))
    # A build's clique can hold a member no concord names, or lose one Biolink doesn't register, so compare what both
    # have: the ChEBI records and structures.
    as_built = replay(con, set(), args.check_badxrefs)
    compared = [chebi for chebi in sorted(polymers | monomers) if chebi in leader_of and chebi in as_built]

    def chebis(curies):
        return {curie for curie in curies if curie in records or curie.startswith("INCHIKEY:")}

    same = [chebi for chebi in compared if chebis(members_of[leader_of[chebi]]) == chebis(as_built[chebi])]
    before, after = replay(con, set(), args.badxrefs), replay(con, unit, args.badxrefs)

    def clique(cliques, curie):
        return cliques.get(curie, frozenset({curie}))

    before_merged = [chebi for chebi in sorted(monomers) if clique(before, chebi) & unit]
    still_merged = [chebi for chebi in sorted(monomers) if clique(after, chebi) & unit]
    with_own_key = [chebi for chebi in monomers if key_of[chebi] in clique(after, chebi)]
    listed_separated = [chebi for chebi in listed if key_of[chebi] not in clique(after, chebi)]
    # A kept polymer is only safe if nothing about it changes.
    kept_changed = [chebi for chebi in sorted(kept) if clique(before, chebi) != clique(after, chebi)]
    joined = []
    for members in {clique(after, curie) for curie in after}:
        parts = {clique(before, curie) for curie in members}
        if len(parts) > 1:
            joined.append(sorted((sorted(part & members) for part in parts), key=lambda part: (-len(part), part)))
    with_a_key = [chebi for chebi in sorted(unit) if parent_keys(clique(after, chebi))]

    def grouped_with_monomer(cliques):
        """The polymers whose clique isn't a monomer's, but would be conflated with one by ChemicalParent."""
        monomer_parents = parent_keys(curie for chebi in monomers for curie in clique(cliques, chebi))
        return [
            chebi
            for chebi in polymers
            if not clique(cliques, chebi) & monomers and parent_keys(clique(cliques, chebi)) & monomer_parents
        ]

    edges = con.execute("SELECT concord, subj, obj FROM slice").fetchall()
    removed_unichem = sum(name == "UNICHEM_CHEBI" and subj in unit for name, subj, _ in edges)
    removed_pubchem = sum(
        name == "CHEBI" and subj in unit and obj.startswith("PUBCHEM.COMPOUND:") for name, subj, obj in edges
    )

    def describe(curie):
        label = name_of.get(curie) or md_escape(label_of.get(curie))
        return f"`{curie}` {label}".strip()

    out = [f"# ChEBI polymer InChIKeys in {args.build}", ""]
    out.append(
        fill(
            "Generated by `docs/sources/CHEBI/scripts/polymer_inchikeys.py` from "
            f"`{os.path.basename(args.sdf)}` and the {args.build} DuckDB export. A polymer record is one whose "
            "molfile has an SRU, COP or MON Sgroup. A monomer is a ChEBI record without one whose InChIKey a polymer "
            "that loses its structure has too, not counting the last letter, the protonation."
        )
    )
    out += ["", "## In ChEBI", ""]
    out.append(
        md_table(
            ["Measure", "Count"],
            [
                ["ChEBI SDF records", f"{len(records):,}"],
                ["Polymer records", f"{len(polymers):,}"],
                ["... with an InChIKey or a PubChem link", f"{len(kept | unit):,}"],
                ["... ... that lose them: a non-polymer ChEBI record has the InChIKey", f"{len(unit - listed):,}"],
                ["... ... that lose them: reviewed, another source has the molecule", f"{len(listed):,}"],
                ["... ... that keep them", f"{len(kept):,}"],
                ["Monomers", f"{len(monomers):,}"],
            ],
        )
    )
    out += ["", f"## In {args.build}", ""]
    out.append(
        md_table(
            ["Measure", "Count"],
            [
                ["Monomers in a clique with a polymer", f"{len(merged):,}"],
                ["... whose clique a polymer leads", f"{len(led_by_polymer):,}"],
                ["... ... and is named after it", f"{len(named_after_it):,}"],
            ],
        )
    )
    out += ["", "## With the fix", ""]
    out.append(
        fill(
            "`combine_unichem()` and `build_untyped_compendia()` run over the concord edges around these records, "
            "with and without the edges the fix leaves out, and with today's `input_data/chemical_badxrefs.txt` both "
            f"times. Run with the bad xrefs {args.build} itself applied, the replay gives {len(same):,} of "
            f"{len(compared):,} polymers and monomers the same ChEBI records and InChIKey as the build did."
        )
    )
    out.append("")
    out.append(
        md_table(
            ["Measure", "Count"],
            [
                ["`UNICHEM_CHEBI` polymer -> InChIKey edges left out", f"{removed_unichem:,}"],
                ["`CHEBI` polymer -> PubChem Compound edges left out", f"{removed_pubchem:,}"],
                ["Monomers in a clique with such a polymer, without the fix", f"{len(before_merged):,}"],
                ["... with the fix", f"{len(still_merged):,}"],
                [
                    "Monomers in the clique holding their own InChIKey, with the fix",
                    f"{len(with_own_key):,} of {len(monomers):,}",
                ],
                [
                    "Reviewed polymers separated from the molecule's InChIKey",
                    f"{len(listed_separated):,} of {len(listed):,}",
                ],
                ["Polymers that keep their structure and whose clique changes", f"{len(kept_changed):,}"],
                ["Polymers that lose their structure and whose clique still has an InChIKey", f"{len(with_a_key):,}"],
                [
                    "Polymers ChemicalParent would group with a monomer, without the fix",
                    f"{len(grouped_with_monomer(before)):,}",
                ],
                ["... with the fix", f"{len(grouped_with_monomer(after)):,}"],
                ["Cliques that join identifiers the fix found apart", f"{len(joined):,}"],
            ],
        )
    )
    if still_merged:
        out += ["", "### Monomers still in a clique with a polymer", ""]
        out.append(
            md_table(
                ["Monomer", "Polymers in its clique"],
                [[describe(m), ", ".join(map(describe, sorted(clique(after, m) & unit)))] for m in still_merged],
            )
        )
    if kept_changed:
        out += ["", "### Polymers that keep their structure and whose clique changes", ""]
        out.append(
            md_table(
                ["Polymer", "Leaves its clique", "Joins its clique"],
                [
                    [
                        describe(p),
                        ", ".join(map(describe, sorted(clique(before, p) - clique(after, p)))) or "nothing",
                        ", ".join(map(describe, sorted(clique(after, p) - clique(before, p)))) or "nothing",
                    ]
                    for p in kept_changed
                ],
            )
        )
    if with_a_key:
        out += ["", "### Polymers that lose their structure and whose clique still has an InChIKey", ""]
        out.append(
            fill(
                "Other sources' mappings lead there. Where the InChIKey is the repeat unit's, or one differing from it "
                "only in stereochemistry, the polymer is still merged with a molecule."
            )
        )
        out.append("")
        out.append(
            md_table(
                ["Polymer", "Its own InChIKey, left out", "InChIKey in its clique", "Also in its clique"],
                [
                    [
                        describe(p),
                        f"`{key_of[p]}`",
                        ", ".join(f"`{c}`" for c in sorted(clique(after, p)) if c.startswith("INCHIKEY:")),
                        ", ".join(describe(c) for c in sorted(clique(after, p) - {p}) if not c.startswith("INCHIKEY:")),
                    ]
                    for p in with_a_key
                ],
            )
        )
    if joined:
        out += ["", "### Cliques that join identifiers the fix found apart", ""]
        out.append(
            fill(
                "Usually a record regaining the PubChem CID a polymer's claim had made overused. Each cell after the "
                "first is what joined."
            )
        )
        out.append("")
        out.append(
            md_table(
                ["Clique", "Joined by"],
                sorted(
                    [describe(min(parts[0])), "; ".join(", ".join(map(describe, part)) for part in parts[1:])]
                    for parts in joined
                ),
            )
        )
    out += ["", f"## Monomers whose clique a polymer leads in {args.build}", ""]
    out.append(fill("Sorted so that cliques named after the polymer come first."))
    out.append("")
    out.append(
        md_table(
            ["Monomer", "Clique leader", "Clique's preferred name", "Compendium"],
            [
                [
                    describe(chebi),
                    describe(leader_of[chebi]),
                    md_escape(preferred_name[leader_of[chebi]]),
                    compendium_of[chebi],
                ]
                for chebi in sorted(led_by_polymer, key=lambda chebi: (chebi not in named_after_it, chebi))
            ],
        )
    )
    out.append("")
    with open(args.output, "w") as f:
        f.write("\n".join(out))
    print("\n".join(out))

    with open(args.kept_output, "w") as f:
        f.write("chebi_id\tname\tsmiles\tclique_mates_in_build\n")
        for chebi in sorted(kept, key=lambda chebi: int(chebi.split(":")[1])):
            mates = members_of.get(leader_of.get(chebi), set()) - {chebi}
            shown = [f"{c} {label_of[c]}" if c in label_of else c for c in sorted(mates)]
            smiles = (records[chebi].get("smiles") or [""])[0]
            f.write("\t".join([chebi, records[chebi]["chebiname"][0], smiles, " | ".join(shown)]) + "\n")


if __name__ == "__main__":
    main()
