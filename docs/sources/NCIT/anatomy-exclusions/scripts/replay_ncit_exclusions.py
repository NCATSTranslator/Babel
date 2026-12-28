#!/usr/bin/env python
"""Measure what anatomy.NCIT_ANATOMY_EXCLUDED_BRANCHES does to a finished build's anatomy cliques.

``anatomy.write_ncit_ids()`` leaves the excluded NCIT branches out of ``ids/NCIT``, but that is
the only effect it has. An excluded CURIE that a concord pairs with a kept identifier still
joins that clique. This script replays the real anatomy clique building
(``compute_cliques_for_impact_report`` followed by ``create_typed_sets``) over a build's
``intermediate/anatomy/`` twice: once with its ``ids/NCIT`` as it is, and once with the excluded
CURIEs removed. It reports which excluded CURIEs leave the compendia and which stay. It asserts
that every surviving clique keeps its type and is its old clique minus the removed CURIEs.

The excluded set is computed the way production computes it, from the UberGraph subclass
closure of each branch, so the script needs network access. Each excluded CURIE is credited to
the first branch in NCIT_ANATOMY_EXCLUDED_BRANCHES that contains it.

Usage::

    uv run python docs/sources/NCIT/anatomy-exclusions/scripts/replay_ncit_exclusions.py \\
        path/to/intermediate path/to/babel_downloads/NCIT/labels docs/sources/NCIT/anatomy-exclusions

It writes ``summary.tsv`` (counts per branch) and ``excluded_curies.tsv`` (one row per excluded
CURIE that the build's ``ids/NCIT`` held) into the output directory. The replay passes
``mesh_ownership=None``, so if the build used a ``umls/mesh_ownership.tsv`` its cliques can
differ slightly from this replay's.
"""

import argparse
import csv
import sys
import tempfile
from collections import Counter
from pathlib import Path

# Allow running this script directly from a checkout without installing the package.
sys.path.insert(0, str(Path(__file__).resolve().parents[5]))

from src.createcompendia import anatomy  # noqa: E402
from src.ubergraph import UberGraph  # noqa: E402
from src.util import get_config  # noqa: E402


def excluded_curies_by_branch():
    """Map each excluded NCIT CURIE to the first NCIT_ANATOMY_EXCLUDED_BRANCHES key whose closure has it."""
    uber = UberGraph()
    owner = {}
    for branch in anatomy.NCIT_ANATOMY_EXCLUDED_BRANCHES:
        for row in uber.get_subclasses_of(branch):
            owner.setdefault(row["descendent"], branch)
    return owner


def typed_cliques(concords, identifiers):
    """Return {curie: (biolink type, clique frozenset)} from the production anatomy code path."""
    dicts, types = anatomy.compute_cliques_for_impact_report(concords, identifiers)
    typed_sets = anatomy.create_typed_sets({frozenset(x) for x in dicts.values()}, types)
    return {
        curie: (biolink_type, clique)
        for biolink_type, cliques in typed_sets.items()
        for clique in cliques
        for curie in clique
    }


def read_labels(path):
    with open(path) as inf:
        return dict(line.rstrip("\n").split("\t", 1) for line in inf if "\t" in line)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("intermediate", type=Path, help="a build's intermediate/ directory")
    parser.add_argument("labels", type=Path, help="babel_downloads/NCIT/labels, for readable output")
    parser.add_argument("outdir", type=Path)
    args = parser.parse_args()

    config = get_config()
    anatomy_dir = args.intermediate / "anatomy"
    concords = [str(anatomy_dir / "concords" / name) for name in config["anatomy_concords"]]
    identifiers = [str(anatomy_dir / "ids" / name) for name in config["anatomy_ids"]]
    ncit_ids = anatomy_dir / "ids" / "NCIT"

    owner = excluded_curies_by_branch()
    with open(ncit_ids) as inf:
        ncit_rows = [line for line in inf if line.strip()]
    excluded = {line.split("\t", 1)[0] for line in ncit_rows} & owner.keys()

    before = typed_cliques(concords, identifiers)
    with tempfile.TemporaryDirectory() as tmp:
        filtered = Path(tmp) / "NCIT"
        filtered.write_text("".join(line for line in ncit_rows if line.split("\t", 1)[0] not in excluded))
        after = typed_cliques(concords, [str(filtered) if p == str(ncit_ids) else p for p in identifiers])

    # Every clique that keeps any identifier that wasn't excluded must keep its type. Removing an
    # ids row can only take a declared type out of the vote, so check that it never changed one.
    retyped = sorted(
        (curie, before[curie][0], after[curie][0])
        for curie in after
        if curie in before and before[curie][0] != after[curie][0]
    )
    if retyped:
        raise AssertionError(f"{len(retyped)} CURIEs changed type, e.g. {retyped[:5]}")
    if set(after) - set(before):
        raise AssertionError(f"CURIEs appeared that were not in the baseline: {sorted(set(after) - set(before))[:5]}")
    # And no clique split, merged or moved: each surviving clique is its old clique minus the CURIEs
    # that left the compendia.
    removed = set(before) - set(after)
    reshaped = [curie for curie in after if after[curie][1] != before[curie][1] - removed]
    if reshaped:
        raise AssertionError(f"{len(reshaped)} CURIEs are in a clique that changed shape, e.g. {reshaped[:5]}")

    labels = read_labels(args.labels)
    rows = []
    for curie in sorted(excluded, key=lambda c: (owner[c], c)):
        before_type, before_clique = before[curie]
        if curie in after:
            after_type, after_clique = after[curie]
            outcome = "kept_via_concord"
            partners = sorted(after_clique - {curie})
        else:
            after_type, outcome, partners = "", "removed", []
        rows.append(
            {
                "curie": curie,
                "label": labels.get(curie, ""),
                "branch": owner[curie],
                "branch_label": anatomy.NCIT_ANATOMY_EXCLUDED_BRANCHES[owner[curie]],
                "outcome": outcome,
                "before_type": before_type,
                "before_clique_size": len(before_clique),
                "after_type": after_type,
                "example_partner": partners[0] if partners else "",
            }
        )

    args.outdir.mkdir(parents=True, exist_ok=True)
    with open(args.outdir / "excluded_curies.tsv", "w", newline="") as outf:
        writer = csv.DictWriter(outf, fieldnames=list(rows[0]), delimiter="\t", lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)

    counts = Counter((r["branch"], r["branch_label"], r["outcome"], r["before_type"]) for r in rows)
    removed_singletons = sum(1 for r in rows if r["outcome"] == "removed" and r["before_clique_size"] == 1)
    with open(args.outdir / "summary.tsv", "w") as outf:
        outf.write("branch\tbranch_label\toutcome\ttype\tcuries\n")
        for (branch, label, outcome, biolink_type), n in sorted(counts.items()):
            outf.write(f"{branch}\t{label}\t{outcome}\t{biolink_type}\t{n}\n")
        outf.write(f"TOTAL\t\texcluded from ids/NCIT\t\t{len(rows)}\n")
        outf.write(f"TOTAL\t\tremoved\t\t{sum(r['outcome'] == 'removed' for r in rows)}\n")
        outf.write(f"TOTAL\t\tremoved (were single-identifier cliques)\t\t{removed_singletons}\n")
        outf.write(f"TOTAL\t\tkept_via_concord\t\t{sum(r['outcome'] == 'kept_via_concord' for r in rows)}\n")
        outf.write(f"TOTAL\t\tCURIEs that changed type\t\t{len(retyped)}\n")
    print((args.outdir / "summary.tsv").read_text())


if __name__ == "__main__":
    main()
