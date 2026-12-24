#!/usr/bin/env python
"""Measure what blocking the GO xrefs in BAD_CONCORDS does to the process cliques.

Replays the production ``compute_cliques_for_impact_report()`` twice over a build's process ids and concords, with the GO
concord's Wikipedia rows left out as ``GO_XREF_IGNORE_PREFIXES`` leaves them out: once with ``BAD_CONCORDS`` emptied,
once as it stands. It lists the cliques that blocking splits, and any it creates by letting another xref through:
``BAD_CONCORDS`` pairs are dropped before the overuse filter counts rows, so a term left with one xref keeps it. That
second list should be empty; review any pair in it as ``review_gained_pairs.py`` does.

Usage, against a build's ``intermediate/`` directory holding ``process/ids/`` and ``process/concords/``::

    uv run python docs/sources/GO/xref-renames/scripts/replay_blocked_pairs.py <build>/intermediate \\
        > docs/sources/GO/xref-renames/replay_blocked_pairs.txt
"""

import argparse
import tempfile
from pathlib import Path
from unittest.mock import patch

from src.createcompendia import processactivitypathway
from src.prefixes import GO, REACT, TCDB, WIKIPATHWAYS
from src.util import get_config


def cliques(concords, ids):
    dicts, _ = processactivitypathway.compute_cliques_for_impact_report(concords, ids)
    return {frozenset(members) for members in dicts.values()}


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("intermediate", type=Path, help="a build's intermediate/ directory")
    args = parser.parse_args()

    process = args.intermediate / "process"
    config = get_config()
    ids = [str(process / "ids" / prefix) for prefix in config["process_ids"]]
    with tempfile.TemporaryDirectory() as tmp:
        go_concord = Path(tmp) / GO
        with open(process / "concords" / GO) as inf, open(go_concord, "w") as outf:
            outf.writelines(line for line in inf if f"\t{WIKIPATHWAYS}:" not in line)
        # In config.yaml's order, as a build reads them.
        concords = [str(go_concord if c == GO else process / "concords" / c) for c in config["process_concords"]]
        with patch.object(processactivitypathway, "BAD_CONCORDS", set()):
            unblocked = cliques(concords, ids)
        blocked = cliques(concords, ids)

    split = sorted(sorted(c) for c in unblocked - blocked)
    # Blocking a pair leaves the pieces of its clique. A new clique that is not a piece of an old one is a new merge.
    merged = sorted(sorted(c) for c in blocked - unblocked if not any(c < set(old) for old in split))
    print(f"cliques without the blocks\t{len(unblocked)}")
    print(f"cliques with the blocks\t{len(blocked)}")
    for title, found in (("cliques the blocks split", split), ("cliques the blocks newly merge", merged)):
        print(f"\n# {title}: {len(found)}")
        for members in found:
            # The Reactome or TCDB member first: it is the one split off.
            print(", ".join(sorted(members, key=lambda c: (c.split(":", 1)[0] not in (REACT, TCDB), c))))


if __name__ == "__main__":
    main()
