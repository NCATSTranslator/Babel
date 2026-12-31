"""Rerun the chemical pipeline's glom and typing around some UMLS-UNII pairs, for what replay_umls_unii.py can't show.

``replay_umls_unii.py`` judges each pair against a build's finished cliques. Three things are out of its sight, and this
script measures them by running ``combine_unichem()``, ``build_untyped_compendia()`` and
``create_typed_sets()`` over a slice of the build's concords, with ``UMLS_UNII`` and without it:

- **UNIIs that end in a clique whose class doesn't register UNII.** ``write_compendium()`` drops them, so a UNII that
  normalized on its own before the concord would stop normalizing. Biolink registers UNII for every chemical output
  class but ``biolink:Polypeptide``. A finished build can't show which cliques are of that type: the MESH and CHEBI
  members that make them so are dropped as well. ``config.yaml: chemical_extra_prefixes_by_biolink_class`` keeps UNII
  there, and the report lists the UNIIs that depend on it.
- **CUIs new to chemicals.** Ownership moves some CUIs into chemicals that a build without it had elsewhere. The first
  replay takes each for a clique of its own, so it counts its pair as a merge even where the CUI's MeSH descriptor or
  DrugBank ingredient, whose links the CUI brings with it, is in the UNII's clique already.
- **ChEBI polymers.** Builds up to 2026jul22 merged some polymers with the molecule they are drawn from (#1394), and a
  structure decides what the INCHIKEY guard refuses. The report compares the pairs around those polymers with and
  without the links ``find_unit_structure_chebis()`` now leaves out. A later build's concords lack them already.

The slices come from ``load_slice()`` and are glommed by ``replay()``, both in
``docs/sources/CHEBI/scripts/polymer_inchikeys.py``; its docstring says how far a slice reaches. ``UMLS`` and
``UMLS_UNII`` are written afresh from UMLS under the ownership rules, and pairs naming a CUI another pipeline owns are
left out, as the build does.

Inputs: those of ``replay_umls_unii.py``, the build's ``duckdb`` directory (``Concord.parquet``,
``Identifier.parquet``, ``parquet/``) and ChEBI's SDF (``uv run snakemake --cores 1 get_chebi``). About a minute:

    uv run python docs/sources/UMLS/umls-unii/scripts/replay_neighbourhoods.py \\
        --ids-dir data/duplicate-curies/ids --duckdb-dir data/2026jul22/duckdb \\
        --sdf babel_downloads/CHEBI/ChEBI_complete.sdf \\
        --output docs/sources/UMLS/umls-unii/2026jul22-neighbourhoods.md
"""

import argparse
import glob
import os
import sys
import tempfile
from collections import Counter

import duckdb

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.abspath(os.path.join(HERE, "..", "..", "..", "CHEBI", "scripts")))

from polymer_inchikeys import fill, load_slice, md_escape, md_table, replay  # noqa: E402
from replay_umls_unii import build_concord  # noqa: E402

from src.createcompendia import chemicals  # noqa: E402
from src.datahandlers import umls  # noqa: E402
from src.datahandlers.unii import read_unii_records  # noqa: E402
from src.prefixes import UNII  # noqa: E402
from src.sdfreader import POLYMER_SGROUP_KEY, read_sdf  # noqa: E402
from src.util import get_biolink_model_toolkit, get_config  # noqa: E402
from src.utils.extra_prefixes import extra_prefixes_from_config  # noqa: E402

# The name the fresh UMLS concord has while a slice is loaded beside the build's own UMLS concord, which it replaces.
FRESH_UMLS = "UMLS_fresh"
CONCORD_DIR = "intermediate/chemicals/concords"


def write_fresh_concords(tmpdir, umls_dir, umls_ids, pairs):
    """Write the UMLS and UMLS_UNII concords this checkout makes to a parquet file with Concord.parquet's columns."""
    umls_concord = os.path.join(tmpdir, "UMLS")
    # The same call rule get_chemical_umls_relationships makes.
    chemicals.build_chemical_umls_relationships(
        os.path.join(umls_dir, "MRCONSO.RRF"), umls_ids, umls_concord, os.path.join(tmpdir, "metadata-UMLS.yaml")
    )
    umls_unii = os.path.join(tmpdir, "pairs.tsv")
    with open(umls_unii, "w") as outf:
        outf.writelines(f"{cui}\teq\t{unii}\n" for cui, unii in pairs)
    fresh = os.path.join(tmpdir, "fresh.parquet")
    columns = "columns = {'subj': 'VARCHAR', 'pred': 'VARCHAR', 'obj': 'VARCHAR'}, delim = '\t', header = false"
    duckdb.connect().execute(
        f"""COPY (
            SELECT '{CONCORD_DIR}/{FRESH_UMLS}' AS filename, subj, obj FROM read_csv('{umls_concord}', {columns})
            UNION ALL
            SELECT '{CONCORD_DIR}/UMLS_UNII', subj, obj FROM read_csv('{umls_unii}', {columns})
        ) TO '{fresh}' (FORMAT parquet)"""
    )
    return fresh


def slice_around(concords, seeds, owned_elsewhere):
    """A connection whose table ``slice`` holds the concord edges around ``seeds``, as this checkout would glom them."""
    con = duckdb.connect()
    load_slice(con, concords, seeds)
    con.execute("DELETE FROM slice WHERE concord = 'UMLS'")
    con.execute("UPDATE slice SET concord = 'UMLS' WHERE concord = ?", [FRESH_UMLS])
    con.execute("CREATE TEMP TABLE owned(curie VARCHAR)")
    con.execute("INSERT INTO owned SELECT unnest(?)", [sorted(owned_elsewhere)])
    con.execute(
        "DELETE FROM slice WHERE subj IN (SELECT curie FROM owned) OR obj IN (SELECT curie FROM owned)",
    )
    # An UPDATE or DELETE can leave rows out of order, and glom() applies a concord in order.
    con.execute("CREATE OR REPLACE TEMP TABLE slice AS SELECT * FROM slice ORDER BY ALL")
    return con


def slice_holding_whole_cliques(concords, seeds, owned_elsewhere, exclusions=(frozenset(),)):
    """slice_around(), widened until every member of every seed's clique is a seed.

    load_slice() stops two edges from a seed, and a clique cut off there can be wrong either way: a member that decides
    its type may be missing, or a record may join that its own InChIKey, one edge further, would have kept out. PubChem's
    anidulafungin has another InChIKey than ChEBI's, and with that edge missing it made a Polypeptide clique a
    SmallMolecule. Once every member is a seed, the slice has each member's neighbours and those neighbours' keys.

    :param exclusions: the ``excluded`` sets the slice will be replayed with; it is widened for each.
    """
    seeds = set(seeds)
    while True:
        con = slice_around(concords, seeds, owned_elsewhere)
        members = set()
        for excluded in exclusions:
            cliques = replay(con, excluded, chemicals.CHEMICAL_BAD_XREFS)
            members.update(curie for seed in seeds for curie in cliques.get(seed, ()))
        if members <= seeds:
            return con
        seeds |= members


def glom_both_ways(con, excluded=frozenset()):
    """replay()'s cliques without the UMLS_UNII concord, and with it."""
    con.execute("CREATE OR REPLACE TEMP TABLE all_edges AS SELECT * FROM slice")
    con.execute("DELETE FROM slice WHERE concord = 'UMLS_UNII'")
    without = replay(con, excluded, chemicals.CHEMICAL_BAD_XREFS)
    con.execute("CREATE OR REPLACE TEMP TABLE slice AS SELECT * FROM all_edges ORDER BY ALL")
    return without, replay(con, excluded, chemicals.CHEMICAL_BAD_XREFS)


def type_of_each(cliques, types, food_types):
    """{CURIE: the Biolink type create_typed_sets() gives its clique}."""
    typed = chemicals.create_typed_sets(set(cliques.values()), types, food_types)
    return {curie: biolink_type for biolink_type, members in typed.items() for clique in members for curie in clique}


def read_types(identifiers, curies, umls_ids):
    """The ids files' types of ``curies``, and the food and extract types; ``umls_ids`` stands in for ids/UMLS."""
    con = duckdb.connect()
    con.execute("CREATE TEMP TABLE wanted AS SELECT unnest(?) AS curie", [sorted(curies)])
    types, food_types = {}, {}
    for name, curie, biolink_type in con.execute(
        """SELECT regexp_extract(filename, '[^/]+$'), curie, biolink_type FROM read_parquet(?)
        WHERE filename LIKE '%/chemicals/ids/%' AND biolink_type <> '' AND curie IN (SELECT curie FROM wanted)""",
        [identifiers],
    ).fetchall():
        if name == "DRUGBANK_food_extracts":
            food_types[curie] = biolink_type
        elif name != "UMLS":
            types[curie] = biolink_type
    with open(umls_ids) as inf:
        for line in inf:
            curie, _, biolink_type = line.rstrip("\n").partition("\t")
            if biolink_type and curie in curies:
                types[curie] = biolink_type
    return types, food_types


def pairs_near(concords, identifiers, biolink_types, pairs):
    """The pairs with a CURIE within two concord edges of an identifier whose ids file gives it one of these types."""
    con = duckdb.connect()
    con.execute(
        """CREATE TEMP TABLE near AS SELECT DISTINCT curie FROM read_parquet(?)
        WHERE filename LIKE '%/chemicals/ids/%' AND list_contains(?, biolink_type)""",
        [identifiers, biolink_types],
    )
    con.execute(
        """CREATE TEMP TABLE edge AS SELECT subj, obj FROM read_parquet(?)
        WHERE filename LIKE '%/chemicals/concords/%' AND filename NOT LIKE '%/UMLS_UNII'
          AND obj NOT LIKE 'CAS:%'""",
        [concords],
    )
    for _ in range(2):
        con.execute(
            """INSERT INTO near SELECT obj FROM edge WHERE subj IN (SELECT curie FROM near)
            UNION SELECT subj FROM edge WHERE obj IN (SELECT curie FROM near)"""
        )
    near = {curie for (curie,) in con.execute("SELECT DISTINCT curie FROM near").fetchall()}
    return [pair for pair in pairs if near.intersection(pair)]


def without_a_chemical_clique(edge_files, curies):
    """The CURIEs that are in none of the build's chemical cliques."""
    con = duckdb.connect()
    con.execute("CREATE TEMP TABLE wanted AS SELECT unnest(?) AS curie", [sorted(curies)])
    found = con.execute(
        "SELECT DISTINCT curie FROM read_parquet(?, union_by_name = true) WHERE curie IN (SELECT curie FROM wanted)",
        [edge_files],
    ).fetchall()
    return set(curies) - {curie for (curie,) in found}


def outcomes(pairs, without, with_pairs):
    """{pair: what the concord did with it}, from the cliques glommed without it and with it."""
    found = {}
    for cui, unii in pairs:
        if unii in without.get(cui, {cui}):
            found[cui, unii] = "already in one clique"
        elif unii in with_pairs.get(cui, {cui}):
            found[cui, unii] = "merges cliques"
        else:
            found[cui, unii] = "refused by a guard"
    return found


def main():
    cfg = get_config()
    downloads = cfg["download_directory"]
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--umls-dir", default=os.path.join(downloads, "UMLS"))
    parser.add_argument("--unii-records", default=os.path.join(downloads, "UNII", "Latest_UNII_Records.txt"))
    parser.add_argument(
        "--ids-dir", required=True, help="Directory with <pipeline>/{MESH,UMLS,DRUGBANK,UNII} ids files"
    )
    parser.add_argument("--duckdb-dir", required=True, help="The build's duckdb directory")
    parser.add_argument("--sdf", required=True, help="ChEBI_complete.sdf")
    parser.add_argument("--build", default="2026jul22")
    parser.add_argument("--output", required=True, help="Markdown report to write")
    args = parser.parse_args()
    identifiers = os.path.join(args.duckdb_dir, "Identifier.parquet")

    toolkit = get_biolink_model_toolkit(cfg["biolink_version"])
    classes = [f"biolink:{name.removesuffix('.txt')}" for name in cfg["chemical_outputs"]]
    unregistered = [c for c in classes if UNII not in toolkit.get_element(c).id_prefixes]
    keeps = extra_prefixes_from_config("chemical_extra_prefixes_by_biolink_class")
    unkept = [c for c in unregistered if UNII not in keeps(c)]

    with tempfile.TemporaryDirectory() as tmpdir:
        _, pairs, umls_ids, ownership = build_concord(args.umls_dir, args.unii_records, args.ids_dir, tmpdir)
        owned_elsewhere = umls.read_cuis_owned_elsewhere(ownership, "chemicals")
        fresh = write_fresh_concords(tmpdir, args.umls_dir, umls_ids, pairs)
        concords = [os.path.join(args.duckdb_dir, "Concord.parquet"), fresh]

        near_unregistered = pairs_near(concords, identifiers, unregistered, pairs)
        records = read_sdf(args.sdf, chemicals.CHEBI_SDF_KEYS | {POLYMER_SGROUP_KEY})
        unit = chemicals.find_unit_structure_chebis(records)
        edge_files = [
            f
            for name in cfg["chemical_outputs"]
            for f in glob.glob(
                os.path.join(args.duckdb_dir, "parquet", f"filename={name.removesuffix('.txt')}", "Edge.parquet")
            )
        ]
        polymer_cliques = {
            curie
            for (curie,) in duckdb.connect()
            .execute(
                """WITH edge AS (SELECT curie, clique_leader FROM read_parquet($1, union_by_name = true))
                SELECT DISTINCT curie FROM edge
                WHERE clique_leader IN (SELECT clique_leader FROM edge WHERE list_contains($2, curie))""",
                [edge_files, sorted(unit)],
            )
            .fetchall()
        }
        near_polymers = [pair for pair in pairs if polymer_cliques.intersection(pair)]
        new_cuis = without_a_chemical_clique(edge_files, {cui for cui, _ in pairs})
        new_pairs = [pair for pair in pairs if pair[0] in new_cuis]
        seeds = polymer_cliques | {c for pair in [*near_unregistered, *new_pairs, *near_polymers] for c in pair}
        con = slice_holding_whole_cliques(concords, seeds, owned_elsewhere, (frozenset(), unit))
        without_apart, with_apart = glom_both_ways(con, unit)
        without, with_pairs = glom_both_ways(con)
        type_without = type_of_each(without, *read_types(identifiers, set(without), umls_ids))
        type_with = type_of_each(with_pairs, *read_types(identifiers, set(with_pairs), umls_ids))
        new_outcomes = outcomes(new_pairs, without, with_pairs)
        merged_polymers = outcomes(near_polymers, without, with_pairs)
        split_polymers = outcomes(near_polymers, without_apart, with_apart)

    rows = {f"{UNII}:{row['UNII']}": row for row in read_unii_records(args.unii_records)}
    cui_of = {unii: cui for cui, unii in pairs}

    def name(unii):
        return md_escape(rows[unii]["DISPLAY_NAME"]) if unii in rows else ""

    dropped_before = {c for c, t in type_without.items() if c.startswith(f"{UNII}:") and t in unregistered}
    dropped_after = {c for c, t in type_with.items() if c.startswith(f"{UNII}:") and t in unregistered}
    newly = sorted(dropped_after - dropped_before)
    out = [f"# The UMLS-UNII concord's neighbourhoods in {args.build}", ""]
    out.append(
        fill(
            "Generated by `docs/sources/UMLS/umls-unii/scripts/replay_neighbourhoods.py` (see its docstring), which "
            f"runs the chemical pipeline's glom and typing over slices of the {args.build} concords, with the "
            "`UMLS_UNII` concord and without it."
        )
    )
    out += ["", "## UNIIs in a clique whose class doesn't register UNII", ""]
    out.append(
        fill(
            f"Biolink {cfg['biolink_version']} doesn't register UNII for {', '.join(f'`{c}`' for c in unregistered)}. "
            f"{len(near_unregistered):,} of the {len(pairs):,} written pairs are within two concord edges of an "
            "identifier typed that way. In the cliques around them:"
        )
    )
    out += [
        "",
        md_table(
            ["UNIIs in a clique of such a class", "Count"],
            [
                ["without the concord", f"{len(dropped_before):,}"],
                ["with the concord", f"{len(dropped_after):,}"],
                ["... of which the concord moves there", f"{len(newly):,}"],
                [
                    "... that `chemical_extra_prefixes_by_biolink_class` doesn't keep",
                    f"{sum(type_with[unii] in unkept for unii in dropped_after):,}",
                ],
            ],
        ),
    ]
    out += ["", "The UNIIs the concord moves there:", ""]
    out.append(
        md_table(
            ["UNII", "FDA name", "CUI", "type without the concord"],
            [
                [f"`{u}`", name(u), f"`{cui_of.get(u, '')}`", f"`{type_without.get(u, '(a clique of its own)')}`"]
                for u in newly
            ],
        )
    )
    out += ["", "## CUIs new to chemicals", ""]
    out.append(
        fill(
            f"{len(new_pairs):,} written pairs have a CUI that is in none of the {args.build} chemical cliques, because "
            "that build did not apply the ownership rules. With the CUI's own MeSH, DrugBank and RxNorm links applied "
            "first, as builds now do, the concord's effect on them is:"
        )
    )
    new_counts = Counter(new_outcomes.values())
    out += ["", md_table(["Effect", "Pairs"], [[effect, f"{n:,}"] for effect, n in sorted(new_counts.items())])]
    out += ["", "## Pairs around ChEBI polymers", ""]
    changed = [pair for pair in near_polymers if merged_polymers[pair] != split_polymers[pair]]
    out.append(
        fill(
            f"{len(near_polymers):,} written pairs have a CUI or a UNII in one of the {args.build} cliques that hold "
            f"a ChEBI polymer drawn as another substance ({len(unit):,} polymers). What the concord does with them, "
            "with those polymers' structure links as the build had them, and without them as builds now are:"
        )
    )
    before, after = Counter(merged_polymers.values()), Counter(split_polymers.values())
    out += [
        "",
        md_table(
            ["Effect", "Polymers merged", "Polymers apart"],
            [[effect, before[effect], after[effect]] for effect in sorted(before | after)],
        ),
        "",
    ]
    if changed:
        out += [
            f"The {len(changed):,} pairs whose outcome changes:",
            "",
            md_table(
                ["CUI", "UNII", "FDA name", "Polymers merged", "Polymers apart"],
                [[f"`{c}`", f"`{u}`", name(u), merged_polymers[c, u], split_polymers[c, u]] for c, u in changed],
            ),
        ]
    else:
        out.append("No pair's outcome changes.")
    os.makedirs(os.path.dirname(os.path.abspath(args.output)), exist_ok=True)
    with open(args.output, "w") as outf:
        outf.write("\n".join(out) + "\n")
    print(f"Wrote {args.output}")  # noqa: T201


if __name__ == "__main__":
    main()
