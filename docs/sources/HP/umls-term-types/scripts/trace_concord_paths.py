#!/usr/bin/env python
"""Print the shortest chain of concord rows joining each pair of CURIEs, over the replay's inputs.

The README's table of joins into already over-merged cliques names, for each, the edge that puts the CURIE there. This
finds those edges: a breadth-first search over every concord in ``--intermediate`` (the directory assemble_inputs.py
builds), with the UMLS concord built as the replay's HPO_CONCORD_TTYS side builds it. Each hop is labelled with the
concord file it came from.

The search never passes through an HP term other than the two ends: disease_unique_prefixes allows one HP term per
clique, so a chain through a second one is not what joined them. It reads the concords raw, without the bad-xref files
or remove_overused_xrefs, so check that a printed edge survives both before citing it.

Usage::

    uv run python docs/sources/HP/umls-term-types/scripts/trace_concord_paths.py \\
        --intermediate data/hp-replay/intermediate/disease --mrconso babel_downloads/UMLS/MRCONSO.RRF \\
        HP:0011743 MONDO:0015129  UMLS:C0011053 MONDO:0044702
"""

import argparse
import collections
import tempfile
from pathlib import Path

from replay_hpo_term_types import build_umls_concord

from src.datahandlers import umls
from src.model.intermediates import read_concords


def shortest_path(graph, start, end):
    """The shortest list of CURIEs from start to end that passes through no other HP term, or None."""
    previous = {start: None}
    queue = collections.deque([start])
    while queue:
        node = queue.popleft()
        if node == end:
            path = []
            while node is not None:
                path.append(node)
                node = previous[node]
            return path[::-1]
        for neighbour in sorted(graph[node]):
            if neighbour.startswith("HP:") and neighbour != end:
                continue
            if neighbour not in previous:
                previous[neighbour] = node
                queue.append(neighbour)
    return None


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--intermediate", required=True, type=Path, help="the replay's intermediate/disease directory")
    parser.add_argument("--mrconso", required=True)
    parser.add_argument("curies", nargs="+", help="pairs of CURIEs: from to [from to ...]")
    args = parser.parse_args()
    if len(args.curies) % 2:
        parser.error("CURIEs come in pairs")

    graph = collections.defaultdict(set)
    source = {}
    with tempfile.TemporaryDirectory() as tmp:
        umls_concord = Path(tmp) / "UMLS"
        build_umls_concord(args.intermediate, args.mrconso, umls.DEFAULT_ACCEPTABLE_TTYS, umls_concord)
        paths = [umls_concord] + sorted(
            p
            for p in (args.intermediate / "concords").iterdir()
            if p.is_file() and not p.name.startswith("metadata") and p.name not in ("UMLS", "MONDO_close")
        )
        for path in paths:
            for subject, _predicate, obj in read_concords(str(path)):
                graph[subject].add(obj)
                graph[obj].add(subject)
                source.setdefault(frozenset((subject, obj)), path.name)

    for start, end in zip(args.curies[::2], args.curies[1::2]):
        path = shortest_path(graph, start, end)
        if path is None:
            print(f"{start} -> {end}: no path")
            continue
        hops = "".join(f" -[{source[frozenset(pair)]}]- {pair[1]}" for pair in zip(path, path[1:]))
        print(f"{start} -> {end}: {start}{hops}")


if __name__ == "__main__":
    main()
