"""Measure what the SNOMED shape checks would flag if they were run on UBERON's FMA xrefs, and why they are not.

anatomy.find_uberon_snomed_xrefs_to_review() flags UBERON SNOMED xrefs in two shapes (a UMLS concept that
lumps several codes, and an UBERON term reaching several UMLS concepts). FMA xrefs are instead reviewed only when
the UMLS concept they reach shares no name with the UBERON term (anatomy.find_uberon_umls_joins_to_review()). This
script runs the same function with target_prefix=FMA and reports:

- how many FMA xrefs each shape flags;
- what the lumped UMLS concepts are: how many hold an FMA "Set of X", "Pair of X" or similar collective term
  beside its member term, with a seeded sample of the rest by name;
- whether the shape checks flag the wrong FMA xrefs listed in input_data/anatomy_badxrefs.txt. Those pairs are left in for this, so the checks see the concords as they were before the drop.

Its output, committed as fma-xref-shapes.txt, is why the shape checks stay SNOMED-only (README, "Why the shape
checks are SNOMED-only").

Usage (from the repository root, after `uv run snakemake anatomy`):

    uv run python docs/sources/UBERON/umls-joins/scripts/fma_xref_shapes.py > docs/sources/UBERON/umls-joins/fma-xref-shapes.txt
"""

import argparse
import random
import re
from collections import Counter
from pathlib import Path

from src.babel_utils import read_badxrefs
from src.createcompendia.anatomy import ANATOMY_BAD_XREFS, find_uberon_snomed_xrefs_to_review
from src.model.intermediates import read_concords
from src.prefixes import FMA

REPO = Path(__file__).resolve().parents[5]

# An FMA preferred term naming a collection of the thing its partner names: "Set of coronary arteries"
# beside "Coronary artery", "Pair of vocal folds" beside "Vocal fold".
COLLECTIVE_TERM = re.compile(r"^(Set|Pair|Group|Collection|Cluster|Plexus) of ", re.IGNORECASE)
SAMPLE_SIZE = 20


def read_fma_names(mrconso):
    """Return {FMA CURIE: FMA preferred term} from the FMA atoms (TTY PT) in MRCONSO."""
    names = {}
    with open(mrconso) as inf:
        for line in inf:
            x = line.split("|")
            if x[11] == "FMA" and x[12] == "PT":
                names[f"{FMA}:{x[13]}"] = x[14]
    return names


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--uberon-concord", default=REPO / "babel_outputs/intermediate/anatomy/concords/UBERON")
    parser.add_argument("--umls-concord", default=REPO / "babel_outputs/intermediate/anatomy/concords/UMLS")
    parser.add_argument("--mrconso", default=REPO / "babel_downloads/UMLS/MRCONSO.RRF")
    args = parser.parse_args()

    all_bad = {frozenset(pair) for pair in read_badxrefs(ANATOMY_BAD_XREFS)}
    # Only the UBERON->FMA drops; a UMLS-side drop (a lumped code) is not an UBERON xref the check could flag.
    bad_fma = sorted(
        tuple(sorted(pair))
        for pair in all_bad
        if any(c.startswith(f"{FMA}:") for c in pair) and any(c.startswith("UBERON:") for c in pair)
    )
    flagged = find_uberon_snomed_xrefs_to_review(
        args.uberon_concord, args.umls_concord, all_bad - {frozenset(p) for p in bad_fma}, target_prefix=FMA
    )
    reasons = Counter(r for rs in flagged.values() for r in rs)
    print(f"UBERON FMA xrefs flagged: {len(flagged)} on {len({u for u, _ in flagged})} UBERON terms")
    for reason, n in reasons.most_common():
        print(f"  {reason}: {n}")

    fma_cuis, cui_fmas = {}, {}
    for cui, _, target in read_concords(args.umls_concord):
        if target.startswith(f"{FMA}:"):
            fma_cuis.setdefault(target, set()).add(cui)
            cui_fmas.setdefault(cui, set()).add(target)
    lumped = sorted(
        {
            cui
            for (_, fma), rs in flagged.items()
            if f"UMLS concept holds other {FMA} codes" in rs
            for cui in fma_cuis.get(fma, ())
            if len(cui_fmas[cui]) > 1
        }
    )
    names = read_fma_names(args.mrconso)
    collective = [c for c in lumped if any(COLLECTIVE_TERM.match(names.get(f, "")) for f in cui_fmas[c])]
    print(f"\nLumped UMLS concepts those xrefs reach: {len(lumped)}")
    print(f"  holding an FMA collective term (Set/Pair/Group/... of X) beside its member: {len(collective)}")
    rest = sorted(set(lumped) - set(collective))
    print(f"  others: {len(rest)}; a seeded sample of {min(SAMPLE_SIZE, len(rest))}:")
    for cui in sorted(random.Random(0).sample(rest, min(SAMPLE_SIZE, len(rest)))):
        print(f"    {cui}: " + " | ".join(f"{f} {names.get(f, '?')}" for f in sorted(cui_fmas[cui])))

    caught = sum((uberon, fma) in flagged for fma, uberon in bad_fma)
    print(f"\nWrong FMA xrefs in {Path(ANATOMY_BAD_XREFS).name}: {len(bad_fma)}, of which flagged: {caught}")
    for pair in bad_fma:
        uberon, fma = sorted(pair, key=lambda c: not c.startswith("UBERON:"))
        rs = flagged.get((uberon, fma))
        print(f"  {uberon} {fma} {names.get(fma, '?')}: " + ("; ".join(sorted(rs)) if rs else "not flagged"))


if __name__ == "__main__":
    main()
