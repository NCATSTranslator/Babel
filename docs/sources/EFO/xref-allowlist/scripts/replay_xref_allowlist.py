#!/usr/bin/env python
"""Measure what keeping EFO's hasDbXref to ``EFO_ALLOWED_XREF_PREFIXES`` does to the disease/phenotype cliques.

Replays the production ``compute_cliques_for_impact_report()`` twice over a build's disease intermediate files: with
``concords/EFO`` as it was before the allowlist (less the publications and MP terms already excluded then), and with
the allowlist applied to its hasDbXref rows. It prints:

  1. every xref prefix, whether it is allowed, its rows and targets, and how many targets another concord names;
  2. the cliques that differ, leaving out members with a dropped prefix, which no disease, phenotype or finding class
     registers, so ``write_compendium()`` never writes them. It exits with an error if any does.

``--dropped`` also writes every dropped row with its EFO label, for review.

``concords/EFO`` must still have all of EFO's xrefs, which no build with the allowlist does.
``docs/sources/EFO/pmid-xrefs/scripts/assemble_current_inputs.py`` makes one::

    uv run python docs/sources/EFO/xref-allowlist/scripts/replay_xref_allowlist.py <intermediate>
"""

import argparse
import shutil
import tempfile
from collections import Counter, defaultdict
from pathlib import Path

from src.createcompendia.diseasephenotype import (
    DEFAULT_BAD_XREFS,
    EFO_ALLOWED_XREF_PREFIXES,
    EFO_EXCLUDED_XREF_PREFIXES,
    compute_cliques_for_impact_report,
)
from src.model.intermediates import read_concords
from src.util import get_config

ALLOWED = {prefix.upper() for prefix in EFO_ALLOWED_XREF_PREFIXES}
EXCLUDED = {prefix.upper() for prefix in EFO_EXCLUDED_XREF_PREFIXES}


def prefix_of(curie):
    return curie.split(":", 1)[0]


def is_allowed(row):
    """EFOgraph.get_xrefs()'s rule: only hasDbXref targets are held to the allowlist."""
    return row[1] != "oboInOwl:hasDbXref" or prefix_of(row[2]).upper() in ALLOWED


def cliques(intermediate, efo_rows, dropped_prefixes):
    """The build's cliques with ``efo_rows`` as concords/EFO, each without its dropped-prefix members, and how many
    such members there were."""
    config = get_config()
    disease = intermediate / "disease"
    ownership = intermediate / "umls" / "mesh_ownership.tsv"
    with tempfile.TemporaryDirectory() as tmp:
        concords = Path(tmp) / "concords"
        shutil.copytree(disease / "concords", concords)
        (concords / "EFO").write_text("".join("\t".join(row) + "\n" for row in efo_rows))
        # config.yaml's order, as in a build, since the order decides which merges win.
        dicts, _types = compute_cliques_for_impact_report(
            [str(concords / name) for name in [*config["disease_concords"], "MONDO_close"]],
            [str(disease / "ids" / name) for name in config["disease_ids"]],
            badxrefs=DEFAULT_BAD_XREFS,
            mesh_ownership=str(ownership) if ownership.exists() else None,
        )
    kept = {frozenset(c for c in members if prefix_of(c) not in dropped_prefixes) for members in dicts.values()}
    return kept - {frozenset()}, sum(1 for curie in dicts if prefix_of(curie) in dropped_prefixes)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("intermediate", type=Path, help="A build's intermediate/ directory (needs disease/).")
    parser.add_argument("--dropped", type=Path, help="Write every dropped row here, with its EFO label.")
    parser.add_argument("--labels", type=Path, default=Path("babel_downloads/EFO/labels"), help="EFO's labels file.")
    args = parser.parse_args(argv)
    concords = args.intermediate / "disease" / "concords"

    before = [row for row in read_concords(str(concords / "EFO")) if prefix_of(row[2]).upper() not in EXCLUDED]
    after = [row for row in before if is_allowed(row)]
    dropped = [row for row in before if not is_allowed(row)]
    named_elsewhere = {
        curie
        for path in concords.iterdir()
        if path.name != "EFO" and not path.name.startswith("metadata")
        for subject, _predicate, target in read_concords(str(path))
        for curie in (subject, target)
    }

    print("# 1. EFO's hasDbXref targets by prefix")
    print("prefix\tallowed\trows\ttargets\ttargets another concord names")
    by_prefix = defaultdict(Counter)
    for _subject, predicate, target in before:
        if predicate == "oboInOwl:hasDbXref":
            by_prefix[prefix_of(target)][target] += 1
    for prefix, targets in sorted(by_prefix.items(), key=lambda kv: (kv[0].upper() in ALLOWED, -kv[1].total(), kv[0])):
        allowed = "yes" if prefix.upper() in ALLOWED else "no"
        print(f"{prefix}\t{allowed}\t{targets.total()}\t{len(targets)}\t{len(targets.keys() & named_elsewhere)}")
    print(f"\nrows before\t{len(before)}\nrows after\t{len(after)}\nrows dropped\t{len(dropped)}")

    if args.dropped:
        with open(args.labels) as inf:
            labels = dict(line.rstrip("\n").split("\t", 1) for line in inf)
        with open(args.dropped, "w") as outf:
            outf.write("prefix\tsubject\tlabel\ttarget\n")
            for subject, _predicate, target in sorted(dropped, key=lambda row: (prefix_of(row[2]), row)):
                outf.write(f"{prefix_of(target)}\t{subject}\t{labels.get(subject, '')}\t{target}\n")

    # EFO itself is one of them, for the one class whose xref is to itself; its identifiers do reach the output.
    dropped_prefixes = {prefix_of(row[2]) for row in dropped} - {"EFO"}
    cliques_before, members_before = cliques(args.intermediate, before, dropped_prefixes)
    cliques_after, members_after = cliques(args.intermediate, after, dropped_prefixes)
    print("\n# 2. Cliques changed (members with a dropped prefix left out)")
    # Shows that the replay is sensitive: the dropped targets did reach glom() as clique members. What is left after
    # the allowlist comes from other concords: MONDO's exactMatches to web addresses.
    print(f"members with a dropped prefix, before\t{members_before}")
    print(f"members with a dropped prefix, after (from other concords)\t{members_after}")
    print(f"cliques before\t{len(cliques_before)}\ncliques after\t{len(cliques_after)}")
    only_before, only_after = cliques_before - cliques_after, cliques_after - cliques_before
    print(f"only before\t{len(only_before)}\nonly after\t{len(only_after)}")
    for name, changed in (("before", only_before), ("after", only_after)):
        for members in sorted(sorted(clique) for clique in changed)[:20]:
            print(f"{name}:\t" + " ".join(members))
    if only_before or only_after:
        raise SystemExit("The allowlist changed cliques; see the rows above.")


if __name__ == "__main__":
    main()
