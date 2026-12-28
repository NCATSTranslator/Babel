"""Replay pubchemsort() (src/node.py) over a finished build's cliques, to check that the PubChem CID leading a clique
doesn't depend on the order its members arrive in (#1027). See ../../README.md for how the leader is chosen.

For every clique led by a PubChem CID that holds at least two, this calls the pubchemsort() in this checkout twice, with
the clique's members in opposite orders, and reports per compendium:

- cliques: how many such cliques there are;
- tied: those in which two or more CIDs share a label, ignoring case;
- order-dependent: those where the two orders gave different leaders. This is a lower bound on what a broken tie-break
  leaves to chance, since two orders can agree by luck when three or more CIDs tie. It should always be 0;
- differs from build: those whose leader isn't the one the build wrote. On a build made with this checkout's
  pubchemsort() it should be 0.

It reads the Clique, Edge and Node Parquet exports of a build on disk (`<build>/duckdb/parquet/filename=<Type>/`).
Compendia whose exports are missing are an error, not skipped.

Usage: uv run python docs/sources/PUBCHEM.COMPOUND/leader-ties/scripts/replay_leader_choice.py <build>

For 2026jul22 that takes about a minute and stays under DuckDB's 12 GB limit below.
"""

import argparse
import logging
import tempfile
from collections import Counter
from pathlib import Path

import duckdb

from src.LabeledID import LabeledID
from src.node import pubchemsort
from src.prefixes import PUBCHEMCOMPOUND
from src.util import get_config

PUBCHEM = f"{PUBCHEMCOMPOUND}:"
COLUMNS = ["cliques", "tied", "order-dependent", "differs from build"]


def pubchem_led_cliques(db, parquet_dir):
    """Yield (leader, [(curie, label or None), ...]) for each clique led by a PubChem CID that holds at least two."""
    clique, edge, node = (f"read_parquet('{parquet_dir / name}.parquet')" for name in ("Clique", "Edge", "Node"))
    # Narrow the cliques before touching labels: Node is by far the largest table, and most cliques hold one CID.
    # Each step is a table of its own, and none uses DISTINCT (an Edge row is unique to its clique and CURIE): written
    # as one query with DISTINCT, this spills to disk and takes four minutes rather than one.
    db.execute(
        f"""CREATE OR REPLACE TEMP TABLE edges AS SELECT clique_leader, curie FROM {edge} SEMI JOIN (
            SELECT clique_leader FROM {clique}
            WHERE clique_identifier_count >= 2 AND starts_with(clique_leader, '{PUBCHEM}')) USING (clique_leader)"""
    )
    db.execute(
        f"""CREATE OR REPLACE TEMP TABLE several AS SELECT clique_leader FROM edges
        WHERE starts_with(curie, '{PUBCHEM}') GROUP BY clique_leader HAVING count(*) > 1"""
    )
    db.execute("CREATE OR REPLACE TEMP TABLE member AS SELECT * FROM edges SEMI JOIN several USING (clique_leader)")
    db.execute("DROP TABLE edges")
    cursor = db.execute(
        f"""WITH label AS (SELECT curie, max(label) AS label FROM {node} SEMI JOIN member USING (curie)
                           WHERE label <> '' GROUP BY curie)
        SELECT clique_leader, list(curie ORDER BY curie), list(label ORDER BY curie)
        FROM member LEFT JOIN label USING (curie) GROUP BY clique_leader"""
    )
    while rows := cursor.fetchmany(20_000):
        for leader, curies, labels in rows:
            yield leader, list(zip(curies, labels, strict=True))


def replay(cliques):
    """Count the COLUMNS over an iterable of (leader, members)."""
    counts = Counter()
    for leader, members in cliques:
        # As create_node() builds them: labelled members as LabeledID, unlabelled ones as bare strings, and the
        # PubChem ones again as sorted (curie, json) tuples.
        labeled = [LabeledID(identifier=curie, label=label) if label else curie for curie, label in members]
        pubchem = sorted((curie, {"identifier": curie}) for curie, _ in members if curie.startswith(PUBCHEM))
        pubchem_labels = [label.upper() for curie, label in members if label and curie.startswith(PUBCHEM)]
        # pubchemsort() edits the list it is given, so each call gets its own copy.
        forward = pubchemsort(list(pubchem), labeled)[0][0]
        backward = pubchemsort(list(pubchem), labeled[::-1])[0][0]
        counts["cliques"] += 1
        counts["tied"] += len(set(pubchem_labels)) < len(pubchem_labels)
        counts["order-dependent"] += forward != backward
        counts["differs from build"] += forward != leader
    return counts


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("build", type=Path, help="a build directory holding duckdb/parquet/")
    args = parser.parse_args()

    # pubchemsort() warns about every unlabelled identifier, which here is hundreds of thousands of lines.
    logging.getLogger("src.node").setLevel(logging.ERROR)

    total = Counter()
    print("| Compendium | " + " | ".join(COLUMNS) + " |")
    print("|---|" + "---:|" * len(COLUMNS))
    with tempfile.TemporaryDirectory() as spill:
        settings = {"memory_limit": "12GB", "temp_directory": spill, "preserve_insertion_order": False}
        with duckdb.connect(config=settings) as db:
            for output in get_config()["chemical_outputs"]:
                name = output.removesuffix(".txt")
                counts = replay(pubchem_led_cliques(db, args.build / "duckdb" / "parquet" / f"filename={name}"))
                total += counts
                print(f"| {name} | " + " | ".join(f"{counts[c]:,}" for c in COLUMNS) + " |", flush=True)
    print("| Total | " + " | ".join(f"{total[c]:,}" for c in COLUMNS) + " |")


if __name__ == "__main__":
    main()
