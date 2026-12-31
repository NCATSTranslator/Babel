"""
Measure which retired ChEBI IDs a finished build puts in two cliques, and what replacing them before glom() changes.

A retired (secondary) ChEBI ID is added to its replacement's clique by write_compendium(). If a source still uses
it, it also reaches glom() and gets a clique there (#1125). This script takes a finished build's concords and ids
files, keeps the rows around every retired ID, and runs the pipeline's own combine_unichem(),
build_untyped_compendia() and create_typed_sets() over them twice: as the build had them, and with retired IDs
handled as they are now: the three concord writers redirect them, and ids/CHEBI no longer has any. It reports the rows that name a retired ID, the
ChEBI IDs in two cliques each way, and every clique that changes. Both runs skip the pairs now in
input_data/chemical_badxrefs.txt, so "as the build had them" is about retired IDs only.

It covers only cliques within two steps of a retired ID, which keeps it to a few seconds and little memory. It
doesn't model write_compendium()'s prefix filtering, UMLS ownership or food types, none of which reads a ChEBI ID.

Usage:
    uv run python docs/sources/CHEBI/scripts/replay_retired_ids.py \\
        <build>/duckdb <secondary_ids.tsv[.gz]> <compounds.tsv[.gz]>

<build>/duckdb needs Concord.parquet, Identifier.parquet and parquet/filename=*/Edge.parquet. The other two files are in
https://ftp.ebi.ac.uk/pub/databases/chebi/flat_files/ and should be from the same release. Writes a Markdown report to stdout.
"""

import contextlib
import sys
import tempfile
import textwrap
from collections import Counter, defaultdict
from pathlib import Path

import duckdb

from src.babel_utils import read_badxrefs
from src.createcompendia.chemicals import (
    CHEMICAL_BAD_XREFS,
    build_untyped_compendia,
    combine_unichem,
    create_typed_sets,
    read_chebi_replacements,
    read_untyped_compendium,
    redirect_retired_chebi_ids,
    redirect_retired_unichem_rows,
)
from src.datahandlers.chebi import read_chebi_secondary_ids
from src.prefixes import CHEBI
from src.util import get_config

STEPS = 2  # How many times to widen from the retired IDs to whole cliques and the concord rows touching them.


def load_neighbourhood(build, replacements):
    """Return ({concord name: [(subject, object)]}, {ids name: [(curie, type)]}) for the rows around retired IDs."""
    db = duckdb.connect()
    db.execute("SET memory_limit = '10GB'; SET threads = 6")
    chemical = [
        f"{build}/parquet/filename={name.removesuffix('.txt')}/Edge.parquet"
        for name in get_config()["chemical_outputs"]
    ]
    db.execute("CREATE TABLE near (curie VARCHAR)")
    db.executemany("INSERT INTO near VALUES (?)", [(curie,) for curie in replacements])
    db.execute(
        f"""CREATE VIEW concord AS SELECT regexp_extract(filename, '[^/]+$') AS name, subj, obj
        FROM '{build}/Concord.parquet' WHERE filename LIKE '%/chemicals/concords/%'"""
    )
    # Only the retired IDs that some input names matter: the rest reach a clique through their replacement alone.
    db.execute(
        f"""CREATE OR REPLACE TABLE near AS SELECT curie FROM near WHERE curie IN (
            SELECT subj FROM concord UNION SELECT obj FROM concord
            UNION SELECT curie FROM '{build}/Identifier.parquet' WHERE filename LIKE '%/chemicals/ids/%')"""
    )
    db.executemany(
        "INSERT INTO near VALUES (?)",
        [(replacements[curie],) for (curie,) in db.execute("SELECT curie FROM near").fetchall()],
    )
    for _ in range(STEPS):
        db.execute(
            """CREATE OR REPLACE TABLE near AS SELECT curie FROM near
            UNION SELECT obj FROM concord WHERE subj IN (SELECT curie FROM near)
            UNION SELECT subj FROM concord WHERE obj IN (SELECT curie FROM near)"""
        )
        db.execute(
            """CREATE OR REPLACE TABLE near AS SELECT curie FROM near UNION
            SELECT curie FROM read_parquet($1) WHERE clique_leader IN (
                SELECT clique_leader FROM read_parquet($1) WHERE curie IN (SELECT curie FROM near))""",
            [chemical],
        )
    concords, ids = defaultdict(list), defaultdict(list)
    for name, subj, obj in db.execute(
        "SELECT * FROM concord WHERE subj IN (SELECT curie FROM near) OR obj IN (SELECT curie FROM near) ORDER BY ALL"
    ).fetchall():
        concords[name].append((subj, obj))
    for name, curie, biolink_type in db.execute(
        f"""SELECT regexp_extract(filename, '[^/]+$'), curie, biolink_type FROM '{build}/Identifier.parquet'
        WHERE filename LIKE '%/chemicals/ids/%' AND curie IN (SELECT curie FROM near) ORDER BY ALL"""
    ).fetchall():
        ids[name].append((curie, biolink_type))
    return concords, ids


def replace_retired_chebi_types(rows, replacements):
    """
    Return the (CURIE, Biolink type) `rows` of a build's ids/CHEBI with each retired ID changed to its replacement, or left out
    if the replacement has a row of its own.

    Each CURIE is returned once. If two retired IDs with one replacement have different types, it gets the one
    config.yaml's chemical_type_order prefers, as a clique would. With a row for each, read_identifier_file() would
    keep the last, so the type would depend on the order they are listed in.

    Only for replaying a build whose ids/CHEBI came from UberGraph, which still lists some retired IDs. ids/CHEBI now comes
    from ChEBI's ontology, which has none (chemicals.write_chebi_ids()).

    :param rows: A list of (CURIE, Biolink type) pairs.
    :param replacements: read_chebi_replacements()'s mapping.
    """
    order = get_config()["chemical_type_order"]
    listed = {curie for curie, _ in rows}
    types = {}
    for curie, biolink_type in rows:
        current = replacements.get(curie, curie)
        if current != curie and current in listed:
            continue
        types[current] = min(types.get(current, biolink_type), biolink_type, key=order.index)
    return list(types.items())


def handle_retired_ids(concords, ids, replacements):
    """Do to the rows what a build now does: redirect or drop in the concords, name the replacement in ids."""
    bad_pairs = read_badxrefs(CHEMICAL_BAD_XREFS)
    new_concords = {
        name: redirect_retired_unichem_rows(pairs, replacements)
        if name == "UNICHEM_CHEBI"
        else redirect_retired_chebi_ids(pairs, replacements, bad_pairs=bad_pairs)
        for name, pairs in concords.items()
        # ChEBI's own concord comes from the same release as secondary_ids.tsv, so it names no retired ID in a build.
        # Here it is older; drop those rows.
        if name != "CHEBI"
    }
    new_concords["CHEBI"] = [pair for pair in concords["CHEBI"] if pair[0] not in replacements]
    return new_concords, {**ids, "CHEBI": replace_retired_chebi_types(ids["CHEBI"], replacements)}


def build(concords, ids, secondaries, replacements):
    """Run the pipeline over the rows; return {clique with secondary IDs added: Biolink type}.

    For rows from handle_retired_ids(), pass `replacements`, so that the bad xref pairs match them too; otherwise {}."""
    config = get_config()
    with tempfile.TemporaryDirectory() as tmp, contextlib.redirect_stdout(sys.stderr):
        tmp = Path(tmp)
        paths = {}
        for name, pairs in concords.items():
            if pairs:
                paths[name] = tmp / f"concord-{name}"
                paths[name].write_text("".join(f"{s}\txref\t{o}\n" for s, o in pairs))
        id_paths = []
        for name in config["chemical_ids"]:
            if ids.get(name):
                id_paths.append(tmp / f"ids-{name}")
                id_paths[-1].write_text("".join(f"{c}\t{t}\n" if t else f"{c}\n" for c, t in ids[name]))
        unichem = [path for name, path in sorted(paths.items()) if name.startswith("UNICHEM_")]
        combine_unichem(unichem, str(tmp / "partial"))
        build_untyped_compendia(
            [str(paths[name]) for name in config["chemical_concords"] if name in paths],
            [str(path) for path in id_paths],
            str(tmp / "partial"),
            str(tmp / "untyped"),
            str(tmp / "types"),
            str(tmp / "metadata.yaml"),
            [],
            chebi_replacements=replacements,
        )
        types = dict(line.split("\t") for line in (tmp / "types").read_text().splitlines())
        typed = create_typed_sets(read_untyped_compendium(str(tmp / "untyped")), types, {})
    return {
        frozenset(clique).union(*(secondaries.get(curie, ()) for curie in clique)): biolink_type
        for biolink_type, cliques in typed.items()
        for clique in cliques
    }


def in_two_cliques(cliques):
    """Return the ChEBI IDs in more than one clique, which is what the build check chebi_ids_in_one_clique counts."""
    counts = Counter(curie for clique in cliques for curie in clique if curie.startswith(f"{CHEBI}:"))
    return sorted(curie for curie, n in counts.items() if n > 1)


def bullet(text):
    """Format a Markdown list item, wrapped as rumdl wants it."""
    return textwrap.fill(f"- {text}", 100, subsequent_indent="  ", break_long_words=False, break_on_hyphens=False)


def main(build_dir, secondary_ids_tsv, compounds_tsv):
    replacements = read_chebi_replacements(secondary_ids_tsv, compounds_tsv)
    # Every secondary ID, as write_compendium() adds them, including those of an entry ChEBI has withdrawn.
    secondaries = defaultdict(set)
    for current, retired in read_chebi_secondary_ids(secondary_ids_tsv):
        secondaries[current].add(retired)
    every_retired = {retired: current for current, group in secondaries.items() for retired in group}
    concords, ids = load_neighbourhood(build_dir, every_retired)
    before = build(concords, ids, secondaries, {})
    after = build(*handle_retired_ids(concords, ids, replacements), secondaries, replacements)

    def fmt(clique, biolink_type):
        return bullet(f"{biolink_type.removeprefix('biolink:')}: " + ", ".join(f"`{c}`" for c in sorted(clique)))

    print("# Retired ChEBI IDs that reach the chemical cliques\n")
    print("Generated by `docs/sources/CHEBI/scripts/replay_retired_ids.py`.\n")
    print("| File | Rows naming a retired ID |\n| --- | ---: |")
    for name, pairs in sorted(concords.items()):
        if n := sum(1 for pair in pairs if pair[0] in every_retired or pair[1] in every_retired):
            print(f"| `concords/{name}` | {n} |")
    for name, rows in sorted(ids.items()):
        if n := sum(1 for curie, _ in rows if curie in every_retired):
            print(f"| `ids/{name}` | {n} |")
    kept = sorted(
        {c for pairs in concords.values() for pair in pairs for c in pair}.union(
            c for rows in ids.values() for c, _ in rows
        )
        & (every_retired.keys() - replacements.keys())
    )
    print(f"\n- Cliques replayed: **{len(before)}**")
    print(
        bullet(
            f"Retired IDs left as they are, because ChEBI doesn't publish the replacement: **{len(kept)}** "
            f"{', '.join(f'`{c}` (now `{every_retired[c]}`)' for c in kept)}"
        )
    )
    for label, cliques in (("as the build had them", before), ("with retired IDs replaced", after)):
        found = in_two_cliques(cliques)
        print(bullet(f"ChEBI IDs in two cliques, {label}: **{len(found)}** {', '.join(f'`{c}`' for c in found)}"))
    lost = sorted(set().union(*before) - set().union(*after))
    print(
        bullet(f"Identifiers in a clique before but in none after: **{len(lost)}** {', '.join(f'`{c}`' for c in lost)}")
    )
    print("\n## Cliques that change")
    changed_before = [c for c in before if after.get(c) != before[c]]
    changed_after = [c for c in after if before.get(c) != after[c]]
    for title, cliques, types in (("Before", changed_before, before), ("After", changed_after, after)):
        print(f"\n### {title}\n")
        for clique in sorted(cliques, key=lambda c: (min(replacements.get(x, x) for x in c), sorted(c))):
            print(fmt(clique, types[clique]))


if __name__ == "__main__":
    if len(sys.argv) != 4:
        raise SystemExit(__doc__)
    main(*sys.argv[1:])
