#!/usr/bin/env python
"""Measure what writing each GO concord row once does to the process cliques.

``build_process_obo_relationships()`` walks three GO roots, and a term under both ``GO:0007165`` "signal transduction"
and ``GO:0008150`` "biological_process" is returned by two walks. Written once per walk, each of its rows appears
twice in ``concords/GO``, and ``remove_overused_xrefs()``, which counts rows, drops it as a target two GO terms claim.
``ubergraph.write_concord_from_roots()`` now writes each row once.

This replays the production ``compute_cliques_for_impact_report()`` over a build's process ids and concords twice,
with the GO concord as the code before this change writes it (Wikipedia rows dropped, as ``GO_XREF_IGNORE_PREFIXES``
does, and doubled rows kept) and as it writes it now (each row once). Concords and ids go to glom() in
``config.yaml``'s order, as in a build. It reports:

  1. the GO concord's rows, and how many are written twice;
  2. the cliques that exist only after the change, each with the cliques it was made from and their types, as
     ``classify_process_clique()`` assigns them;
  3. how many identifiers change type, by prefix;
  4. the cliques that exist only before the change, other than those merged into a clique of section 2. There should
     be none: writing a row once can only let pairs through.

Usage, against a build's ``intermediate/`` directory holding ``process/ids/`` and ``process/concords/``, with any
number of ``CURIE<TAB>label`` files for the labels (``babel_downloads/GO/labels``)::

    uv run python docs/sources/GO/xref-renames/scripts/replay_write_once.py <intermediate> [--labels <file> ...]
"""

import argparse
import shutil
import tempfile
from collections import Counter
from pathlib import Path

from src.createcompendia.processactivitypathway import classify_process_clique, compute_cliques_for_impact_report
from src.prefixes import GO, WIKIPATHWAYS
from src.util import get_config


def cliques_of(dicts):
    return {frozenset(members) for members in dicts.values()}


def replay(intermediate, go_rows, workdir, name):
    """Build the process cliques with ``go_rows`` as concords/GO and the build's other files as they are."""
    concords = workdir / name
    concords.mkdir()
    config = get_config()
    paths = []
    for concord in config["process_concords"]:
        target = concords / concord
        if concord == GO:
            target.write_text("".join(go_rows))
        else:
            shutil.copy(intermediate / "process" / "concords" / concord, target)
        paths.append(str(target))
    ids = [str(intermediate / "process" / "ids" / prefix) for prefix in config["process_ids"]]
    return compute_cliques_for_impact_report(paths, ids)


def read_labels(paths):
    labels = {}
    for path in paths:
        with open(path) as inf:
            for line in inf:
                parts = line.rstrip("\r\n").split("\t")
                if len(parts) >= 2:
                    labels.setdefault(parts[0], parts[1])
    return labels


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("intermediate", type=Path, help="a build's intermediate/ directory")
    parser.add_argument("--labels", nargs="*", default=[], help="CURIE<TAB>label files")
    args = parser.parse_args()
    labels = read_labels(args.labels)

    with open(args.intermediate / "process" / "concords" / GO) as inf:
        # What the code before this change writes: no Wikipedia rows (the build may predate their removal, when they
        # were spelled WIKIPATHWAYS:), and doubled rows kept.
        doubled = [row for row in inf if f"\t{WIKIPATHWAYS}:" not in row and "\tWikipedia:" not in row]
    once = list(dict.fromkeys(doubled))
    repeats = Counter(doubled)

    print("# 1. The GO concord")
    print(f"rows, without Wikipedia rows\t{len(doubled)}")
    print(f"rows written twice\t{sum(1 for n in repeats.values() if n > 1)}")
    print(f"GO terms with a row written twice\t{len({row.split(chr(9))[0] for row, n in repeats.items() if n > 1})}")

    with tempfile.TemporaryDirectory() as tmp:
        before_dicts, types = replay(args.intermediate, doubled, Path(tmp), "before")
        after_dicts, _ = replay(args.intermediate, once, Path(tmp), "after")
    before, after = cliques_of(before_dicts), cliques_of(after_dicts)
    new = sorted(after - before, key=lambda clique: sorted(clique))
    gone = before - after

    def describe(curie):
        return f"{curie} {labels[curie]!r}" if curie in labels else curie

    print()
    print("# 2. Cliques only after the change")
    print(f"cliques before\t{len(before)}")
    print(f"cliques after\t{len(after)}")
    print(f"cliques only after\t{len(new)}")
    print("clique\ttype after\tmade from (type before)")
    changes = Counter()
    merged_away = set()
    for clique in new:
        parts = {frozenset(before_dicts[curie]) for curie in clique}
        merged_away |= parts
        after_type = classify_process_clique(clique, types)
        made_from = []
        for part in sorted(parts, key=lambda p: sorted(p)):
            before_type = classify_process_clique(part, types)
            made_from.append(f"[{', '.join(describe(c) for c in sorted(part))}] ({before_type})")
            for curie in part:
                if before_type != after_type:
                    changes[(curie.split(":", 1)[0], before_type, after_type)] += 1
        print(f"{', '.join(sorted(clique))}\t{after_type}\t{' + '.join(made_from)}")

    print()
    print("# 3. Identifiers that change type")
    print("prefix\ttype before\ttype after\tidentifiers")
    for (prefix, before_type, after_type), n in sorted(changes.items()):
        print(f"{prefix}\t{before_type}\t{after_type}\t{n}")

    print()
    print("# 4. Cliques only before the change, other than those merged into a clique above")
    split = gone - merged_away
    print(f"cliques\t{len(split)}")
    for clique in sorted(split, key=lambda c: sorted(c)):
        print(", ".join(sorted(clique)))


if __name__ == "__main__":
    main()
