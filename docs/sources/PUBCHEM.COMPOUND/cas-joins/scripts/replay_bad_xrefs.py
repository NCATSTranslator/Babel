"""Replay the chemical clique building over a finished build, to see what the PubChem rows of
input_data/chemical_badxrefs.txt split.

It takes the build's cliques that hold a CID named in a "PUBCHEM.COMPOUND:... CAS:..." row (or only the CIDs given), and
the cliques of everything a concord ties to them. It runs chemicals.build_untyped_compendia() and create_typed_sets()
on every concord row among their members twice: without the rows that name those CIDs, then with the whole file. It
prints both clique counts, any identifier lost, any row that matched nothing, and each clique split off.

"As built" counts the first replay's cliques that match the build's. All of them should, for a build made before the
rows were added; if not, the replay is missing something. ChEBI's secondary IDs are left out of that comparison, since
write_compendium() adds them later. For a build that already applied the rows, both replays differ from it.

Usage, for a build directory on disk that holds duckdb/Concord.parquet, duckdb/Identifier.parquet and duckdb/parquet/:

    uv run python docs/sources/PUBCHEM.COMPOUND/cas-joins/scripts/replay_bad_xrefs.py <build> [CID ...]

It takes about ten seconds.
"""

import argparse
import ast
import contextlib
import io
import json
import tempfile
from collections import defaultdict
from pathlib import Path
from unittest import mock

import duckdb

from src.babel_utils import read_badxrefs
from src.createcompendia import chemicals
from src.prefixes import PUBCHEMCOMPOUND
from src.util import get_config


def load(db, build, seeds):
    """Return (the build's cliques, their concord rows, {curie: type from the ids files}, {curie: label})."""
    duckdb_dir = build / "duckdb"
    concord, identifier = f"'{duckdb_dir / 'Concord.parquet'}'", f"'{duckdb_dir / 'Identifier.parquet'}'"
    names = [output.removesuffix(".txt") for output in get_config()["chemical_outputs"]]
    edges, nodes = (
        [str(duckdb_dir / "parquet" / f"filename={name}" / f"{table}.parquet") for name in names]
        for table in ("Edge", "Node")
    )
    # UniChem's rows are left out here only: they are the bulk of the file, and tie a CID to its own InChIKey.
    neighbours = db.execute(
        f"""SELECT DISTINCT unnest([subj, obj]) FROM {concord}
        WHERE contains(filename, '/chemicals/concords/') AND NOT contains(filename, '/UNICHEM/')
          AND (subj IN (SELECT unnest(?)) OR obj IN (SELECT unnest(?)))""",
        [seeds, seeds],
    ).fetchall()
    db.execute(
        """CREATE TEMP TABLE member AS SELECT DISTINCT curie, clique_leader FROM read_parquet($edges)
        WHERE clique_leader IN (SELECT clique_leader FROM read_parquet($edges) WHERE curie IN (SELECT unnest($seeds)))""",
        {"edges": edges, "seeds": seeds + [curie for (curie,) in neighbours]},
    )
    built = db.execute("SELECT list(curie) FROM member GROUP BY clique_leader").fetchall()
    rows = db.execute(
        f"""SELECT DISTINCT split_part(filename, '/concords/', 2), subj, pred, obj FROM {concord}
        WHERE contains(filename, '/chemicals/concords/')
          AND subj IN (SELECT curie FROM member) AND obj IN (SELECT curie FROM member) ORDER BY ALL"""
    ).fetchall()
    types = db.execute(
        f"""SELECT curie, max(biolink_type) FROM {identifier}
        WHERE contains(filename, '/chemicals/ids/') AND curie IN (SELECT curie FROM member) GROUP BY curie"""
    ).fetchall()
    labels = db.execute(
        """SELECT n.curie, max(n.label) FROM read_parquet(?) n
        WHERE n.curie IN (SELECT curie FROM member) AND n.label <> '' GROUP BY n.curie""",
        [nodes],
    ).fetchall()
    return [frozenset(curies) for (curies,) in built], rows, dict(types), dict(labels)


def replay(rows, types, bad):
    """Build the cliques from the concord rows. Returns (cliques, {curie: type}, ["subject object", ...] that matched nothing)."""
    with tempfile.TemporaryDirectory() as directory:
        tmp = Path(directory)
        concords, unichem = defaultdict(str), defaultdict(set)
        for name, subject, predicate, obj in rows:
            if name.startswith("UNICHEM/"):
                unichem[obj] |= {subject, obj}  # As combine_unichem() does: everything that shares an InChIKey.
            else:
                concords[tmp / f"concord_{name}"] += f"{subject}\t{predicate}\t{obj}\n"
        for path, text in concords.items():
            path.write_text(text)
        (tmp / "unichem").write_text("".join(json.dumps(sorted(group)) + "\n" for group in unichem.values()))
        (tmp / "ids").write_text("".join(f"{curie}\t{biolink_type}\n" for curie, biolink_type in types.items()))
        (tmp / "bad").write_text("".join(f"{subject} {obj}\n" for subject, obj in sorted(bad)))
        with (
            mock.patch.object(chemicals, "write_combined_metadata") as metadata,
            contextlib.redirect_stdout(io.StringIO()),  # It prints every file it reads.
        ):
            chemicals.build_untyped_compendia(
                [str(path) for path in sorted(concords)],
                [str(tmp / "ids")],
                str(tmp / "unichem"),
                str(tmp / "untyped"),
                str(tmp / "types"),
                str(tmp / "metadata"),
                [],
                badxrefs=str(tmp / "bad"),
            )
            cliques = [frozenset(ast.literal_eval(line)) for line in (tmp / "untyped").read_text().splitlines()]
            typed = chemicals.create_typed_sets(cliques, types, {})
        unmatched = metadata.call_args.kwargs["counts"]["bad_xref_pairs_unmatched"]
    return cliques, {curie: kind for kind, group in typed.items() for clique in group for curie in clique}, unmatched


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("build", type=Path, help="a build directory holding duckdb/")
    parser.add_argument("cid", nargs="*", help="PubChem CIDs, without a prefix (default: all with a CAS row)")
    args = parser.parse_args()

    bad = read_badxrefs(chemicals.CHEMICAL_BAD_XREFS)
    wanted = {f"{PUBCHEMCOMPOUND}:{cid}" for cid in args.cid} or {
        subject for subject, obj in bad if subject.startswith(f"{PUBCHEMCOMPOUND}:") and obj.startswith("CAS:")
    }
    replayed = {pair for pair in bad if wanted & set(pair)}
    if not replayed:
        parser.error("no row of chemical_badxrefs.txt names those CIDs")
    with duckdb.connect(config={"memory_limit": "12GB"}) as db:
        built, rows, types, labels = load(db, args.build, sorted({curie for pair in replayed for curie in pair}))

    before, _, _ = replay(rows, types, bad - replayed)
    after, kinds, unmatched = replay(rows, types, bad)
    known = frozenset().union(*before)
    matching = len({clique & known for clique in built} & set(before))
    print(f"Rows replayed: {len(replayed)}, naming {len(wanted)} CIDs")
    print(f"Cliques before: {len(before)} ({matching} of {len(built)} as built); after: {len(after)}")
    print(f"Identifiers: {len(known)}; lost: {sorted(known - frozenset().union(*after)) or 'none'}")
    print(f"Rows that matched nothing: {[pair for pair in unmatched if wanted & set(pair.split())] or 'none'}")
    print("Split off:")
    for clique in sorted(set(after) - set(before), key=min):
        if not wanted & clique:
            members = "; ".join(f"{curie} {labels.get(curie, '')}".strip() for curie in sorted(clique))
            print(f"  {kinds.get(min(clique), 'untyped')}  {members}")


if __name__ == "__main__":
    main()
