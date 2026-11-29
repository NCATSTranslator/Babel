#!/usr/bin/env python
"""Report what re-homing excluded NCIT terms into another pipeline does, against a finished build.

The anatomy pipeline leaves several NCIT branches out of its ids/NCIT
(``anatomy.NCIT_ANATOMY_EXCLUDED_BRANCHES``). A re-homing pipeline (protein domains, genomic
features) writes an ids file giving some of those terms a non-anatomy type, and anatomy's
compendium build then skips concord pairs naming them (config.yaml: anatomy_ncit_rehoming_pipelines).

This script replays anatomy's real clique building over a build's ``intermediate/anatomy/`` twice:

- **shipped**: the build's inputs as they are, i.e. what that build released.
- **after**: ids/NCIT without the excluded CURIEs that ``../anatomy-exclusions/excluded_curies.tsv``
  lists, and with the given re-homed ids files passed as ``rehomed_ids``.

For every re-homed CURIE it records the type the build shipped it with (blank if the build did not
have it), its new type, and the anatomy identifiers it shared a clique with, which stay behind in
anatomy. It asserts that no re-homed CURIE is left in an anatomy clique, and that every clique
that keeps a member keeps its type.

Usage::

    uv run python docs/sources/NCIT/scripts/rehoming_report.py \\
        path/to/intermediate babel_downloads/NCIT/labels OUTDIR REHOMED_IDS [REHOMED_IDS ...]

It writes ``rehomed.tsv`` (one row per re-homed CURIE) and ``summary.tsv`` to OUTDIR. It needs no
network access, and takes a few seconds.
"""

import argparse
import csv
import sys
import tempfile
from collections import Counter
from pathlib import Path

# Allow running this script directly from a checkout without installing the package.
sys.path.insert(0, str(Path(__file__).resolve().parents[4]))

from src.createcompendia import anatomy  # noqa: E402
from src.util import get_config  # noqa: E402

EXCLUDED_CURIES_TSV = Path(__file__).resolve().parents[1] / "anatomy-exclusions" / "excluded_curies.tsv"


def typed_cliques(concords, identifiers, rehomed_ids=()):
    """Return {curie: (biolink type, clique frozenset)} from the production anatomy code path."""
    dicts, types = anatomy.compute_cliques_for_impact_report(concords, identifiers, rehomed_ids=rehomed_ids)
    typed_sets = anatomy.create_typed_sets({frozenset(x) for x in dicts.values()}, types)
    return {c: (t, clique) for t, cliques in typed_sets.items() for clique in cliques for c in clique}


def read_two_columns(path):
    with open(path) as inf:
        return dict(line.rstrip("\n").split("\t", 1)[:2] for line in inf if "\t" in line)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("intermediate", type=Path, help="a build's intermediate/ directory")
    parser.add_argument("labels", type=Path, help="babel_downloads/NCIT/labels")
    parser.add_argument("outdir", type=Path)
    parser.add_argument("rehomed_ids", type=Path, nargs="+", help="the re-homing pipeline's ids file(s)")
    args = parser.parse_args()

    config = get_config()
    anatomy_dir = args.intermediate / "anatomy"
    concords = [str(anatomy_dir / "concords" / name) for name in config["anatomy_concords"]]
    identifiers = [str(anatomy_dir / "ids" / name) for name in config["anatomy_ids"]]
    ncit_ids = anatomy_dir / "ids" / "NCIT"
    with open(EXCLUDED_CURIES_TSV) as inf:
        excluded = {row["curie"] for row in csv.DictReader(inf, delimiter="\t")}

    rehomed = {}
    for path in args.rehomed_ids:
        rehomed.update(read_two_columns(path))
    stray = sorted(set(rehomed) - excluded)
    if stray:
        # Fine for a term the build did not have yet; anything else means anatomy still claims it.
        in_build = [c for c in stray if c in read_two_columns(ncit_ids)]
        if in_build:
            raise AssertionError(f"Re-homed CURIEs that anatomy does not exclude: {in_build[:10]}")

    shipped = typed_cliques(concords, identifiers)
    with tempfile.TemporaryDirectory() as tmp:
        filtered = Path(tmp) / "NCIT"
        with open(ncit_ids) as inf, open(filtered, "w") as outf:
            outf.writelines(line for line in inf if line.split("\t", 1)[0] not in excluded)
        after = typed_cliques(
            concords,
            [str(filtered) if p == str(ncit_ids) else p for p in identifiers],
            rehomed_ids=[str(p) for p in args.rehomed_ids],
        )

    still_in_anatomy = sorted(set(rehomed) & set(after))
    if still_in_anatomy:
        raise AssertionError(f"Re-homed CURIEs still in an anatomy clique: {still_in_anatomy[:10]}")
    retyped = sorted(c for c in after if c in shipped and after[c][0] != shipped[c][0])
    if retyped:
        raise AssertionError(f"{len(retyped)} anatomy CURIEs changed type, e.g. {retyped[:5]}")

    labels = read_two_columns(args.labels)
    rows = []
    for curie in sorted(rehomed, key=lambda c: (rehomed[c], labels.get(c, ""), c)):
        shipped_type, shipped_clique = shipped.get(curie, ("", frozenset()))
        left_behind = sorted(shipped_clique - {curie})
        rows.append(
            {
                "curie": curie,
                "label": labels.get(curie, ""),
                "new_type": rehomed[curie],
                "shipped_type": shipped_type,
                "left_in_anatomy": " ".join(left_behind),
                "left_in_anatomy_type": after[left_behind[0]][0] if left_behind else "",
            }
        )

    args.outdir.mkdir(parents=True, exist_ok=True)
    with open(args.outdir / "rehomed.tsv", "w", newline="") as outf:
        writer = csv.DictWriter(outf, fieldnames=list(rows[0]), delimiter="\t", lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)

    def shape(row):
        if not row["shipped_type"]:
            return "not in the build"
        return "shared a clique: partner stays in anatomy" if row["left_in_anatomy"] else "was a singleton"

    counts = Counter((r["new_type"], r["shipped_type"], shape(r)) for r in rows)
    with open(args.outdir / "summary.tsv", "w") as outf:
        outf.write("new_type\tshipped_type\tshape\tcuries\n")
        for (new_type, shipped_type, how), n in sorted(counts.items()):
            outf.write(f"{new_type}\t{shipped_type}\t{how}\t{n}\n")
        outf.write(f"TOTAL\t\tre-homed\t{len(rows)}\n")
    print((args.outdir / "summary.tsv").read_text())


if __name__ == "__main__":
    main()
