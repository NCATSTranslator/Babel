#!/usr/bin/env python
"""Measure what ignoring GO's Wikipedia xrefs, instead of renaming them to WIKIPATHWAYS, does to the process concord.

``build_process_obo_relationships()`` read GO's ``hasDbXref`` targets from UberGraph with a rename map that sent
``Wikipedia:`` to ``WIKIPATHWAYS:``, so GO's link to a Wikipedia article (``GO:0038003`` -> ``Wikipedia:Opioid_receptor``)
was written to ``concords/GO`` as a WikiPathways identifier (``WIKIPATHWAYS:Opioid_receptor``). Now the rename is gone
and ``GO_XREF_IGNORE_PREFIXES`` drops Wikipedia targets, so those rows are not written at all.

Removing rows changes which other rows survive, because the process pipeline runs ``remove_overused_xrefs(bothways=True)``
over the GO concord: a pair is dropped when its GO term has two or more rows, or its target has two or more. A GO term
whose only other row was a Wikipedia link now keeps that row. This replays the filter over a build's GO concord twice --
as written, and without the Wikipedia rows -- and reports:

  1. the concord's rows, the ``WIKIPATHWAYS:`` targets among them, and how many of those have the ``WP<n>`` shape of a
     real WikiPathways identifier (none, when measured, so every one of them is a Wikipedia article). Also the rows the
     concord holds more than once: ``build_sets()`` runs once per root, and a build made before
     ``write_concord_from_roots()`` wrote a term under both ``GO:0007165`` "signal transduction" and ``GO:0008150``
     "biological_process" twice, which the overuse filter counts as two claimants (see the README);
  2. the pairs that survive the filter only once the Wikipedia rows are gone: the new merges this change makes. With
     ``--parquet-dir``, each member's label and the clique it was in, from that build's DuckDB export;
  3. the pairs that survive only as written, which must all be Wikipedia rows.

Usage, with a build's GO concord (``intermediate/process/concords/GO``), or the build's ``duckdb/Concord.parquet``,
which holds every concord row with the file it came from::

    uv run python docs/sources/GO/xref-renames/scripts/replay_drop_wikipedia_xrefs.py <GO concord or Concord.parquet> \\
        [--parquet-dir <build>/duckdb/parquet]
"""

import argparse
import re
from collections import Counter
from pathlib import Path

import duckdb

from src.babel_utils import remove_overused_xrefs
from src.prefixes import WIKIPATHWAYS

WIKIPATHWAYS_ID = re.compile(r"^WP\d+$")


def read_go_concord(path):
    """Return the GO concord's (subject, object) pairs, one per row, duplicates kept."""
    if path.suffix == ".parquet":
        rows = duckdb.sql(
            f"SELECT subj, obj FROM read_parquet('{path}') WHERE filename LIKE '%/process/concords/GO'"
        ).fetchall()
        if not rows:
            raise ValueError(f"{path} holds no rows from a process/concords/GO file")
        return [tuple(r) for r in rows]
    with open(path) as inf:
        return [tuple(line.rstrip("\r\n").split("\t")[0::2]) for line in inf if line.strip()]


def clique_lookup(parquet_dir, curies):
    """Map each CURIE to (clique leader, Biolink type, label) in the build's process compendia."""
    if parquet_dir is None:
        return {}
    process = [f"{parquet_dir}/filename={t}" for t in ("Pathway", "BiologicalProcess", "MolecularActivity")]
    edges = ", ".join(f"'{d}/Edge.parquet'" for d in process)
    # A build's export may have no Node.parquet for a type (2026jul22 has none for Pathway); its labels are then blank.
    nodes = ", ".join(f"'{d}/Node.parquet'" for d in process if Path(d, "Node.parquet").exists())
    con = duckdb.connect()
    con.execute("CREATE TABLE wanted AS SELECT unnest(?::VARCHAR[]) AS curie", [sorted(curies)])
    con.execute(
        f"CREATE TABLE placed AS SELECT w.curie, e.clique_leader, e.biolink_type FROM wanted w "
        f"LEFT JOIN read_parquet([{edges}]) e USING (curie)"
    )
    labels = {}
    if nodes:
        labels = dict(
            con.execute(
                f"SELECT curie, any_value(label) FROM read_parquet([{nodes}]) WHERE curie IN (SELECT curie FROM wanted) "
                "GROUP BY 1"
            ).fetchall()
        )
    return {
        curie: (leader, btype, labels.get(curie))
        for curie, leader, btype in con.execute("SELECT * FROM placed").fetchall()
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("concord", type=Path, help="a build's process/concords/GO, or its duckdb/Concord.parquet")
    parser.add_argument("--parquet-dir", help="the same build's duckdb/parquet directory, for labels and cliques")
    args = parser.parse_args()

    rows = read_go_concord(args.concord)
    wiki = [r for r in rows if r[1].startswith(f"{WIKIPATHWAYS}:")]
    wp_shaped = [r for r in wiki if WIKIPATHWAYS_ID.match(r[1].split(":", 1)[1])]
    repeats = Counter(rows)
    repeated = {pair: n for pair, n in repeats.items() if n > 1}

    print("# 1. The GO concord as written")
    print(f"rows\t{len(rows)}")
    print(f"distinct pairs\t{len(repeats)}")
    print(f"{WIKIPATHWAYS}: rows\t{len(wiki)}")
    print(f"{WIKIPATHWAYS}: rows with a WP<n> local id\t{len(wp_shaped)}")
    print(f"distinct {WIKIPATHWAYS}: targets\t{len({o for _, o in wiki})}")
    print(f"pairs written more than once\t{len(repeated)}")
    print(f"GO terms with a pair written more than once\t{len({s for s, _ in repeated})}")
    print("target prefix\tpairs written more than once")
    for prefix, n in Counter(o.split(":", 1)[0] for _, o in repeated).most_common():
        print(f"{prefix}\t{n}")

    if wp_shaped:
        raise SystemExit(f"{len(wp_shaped)} WIKIPATHWAYS: targets look like real WikiPathways ids: {wp_shaped[:5]}")

    without_wiki = [r for r in rows if not r[1].startswith(f"{WIKIPATHWAYS}:")]
    before = set(remove_overused_xrefs(rows, bothways=True))
    after = set(remove_overused_xrefs(without_wiki, bothways=True))
    gained = sorted(after - before)
    lost = sorted(before - after)

    print()
    print("# 2. Pairs that survive the overuse filter only without the Wikipedia rows")
    print(f"pairs surviving as written\t{len(before)}")
    print(f"pairs surviving without the Wikipedia rows\t{len(after)}")
    print(f"pairs gained\t{len(gained)}")
    print("target prefix\tpairs gained")
    for prefix, n in Counter(o.split(":", 1)[0] for _, o in gained).most_common():
        print(f"{prefix}\t{n}")
    found = clique_lookup(args.parquet_dir, {c for pair in gained for c in pair})
    print("GO term\tGO label\tGO type\ttarget\ttarget label\ttarget's clique before\tsame clique before")
    for go, target in gained:
        go_leader, go_type, go_label = found.get(go, (None, None, None))
        t_leader, _, t_label = found.get(target, (None, None, None))
        same = "" if not found else ("yes" if go_leader is not None and go_leader == t_leader else "no")
        print(f"{go}\t{go_label or ''}\t{go_type or ''}\t{target}\t{t_label or ''}\t{t_leader or ''}\t{same}")

    print()
    print("# 3. Pairs that survive only as written")
    print(f"pairs lost\t{len(lost)}")
    not_wiki = [pair for pair in lost if not pair[1].startswith(f"{WIKIPATHWAYS}:")]
    print(f"of which not Wikipedia rows\t{len(not_wiki)}")
    for go, target in not_wiki:
        print(f"{go}\t{target}")


if __name__ == "__main__":
    main()
