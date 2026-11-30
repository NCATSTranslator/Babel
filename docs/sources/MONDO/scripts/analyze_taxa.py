"""Regenerate the MONDO taxa counts in ``docs/sources/MONDO/README.md`` ("Taxa") from live UberGraph.

Runs the production code end to end -- ``write_mondo_ids()`` for the ids, then ``fetch_mondo_taxa()`` and
``pick_mondo_taxa()`` -- so the counts are exactly what rule ``disease_mondo_taxa`` would write today. It
reports:

- how many MONDO ids get a taxon, and how many of those are human (exactly ``NCBITaxon:9606``);
- the non-human taxa, by number of terms;
- every term whose own taxon overrides an inherited one (pick_mondo_taxa()), with what it would have
  had without the override -- on 2026-11-30 the two Chiari terms whose ``is_a`` names a dog disease;
- every term still left with more than one taxon, which is worth reading on each MONDO release: it
  is how a new wrong ``is_a`` across species shows up;
- how many terms under "non-human animal disease" end up with ``NCBITaxon:9606`` (should be none).

Takes about two minutes, almost all of it UberGraph. Usage::

    uv run python docs/sources/MONDO/scripts/analyze_taxa.py --out docs/sources/MONDO/taxa-counts.json
"""

import argparse
import collections
import datetime
import json
import os
import tempfile

from src.createcompendia.diseasephenotype import (
    HUMAN_TAXON,
    fetch_mondo_taxa,
    pick_mondo_taxa,
    write_mondo_ids,
)
from src.prefixes import MONDO
from src.ubergraph import UberGraph

NON_HUMAN_ANIMAL_DISEASE = f"{MONDO}:0005583"


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--out", default="docs/sources/MONDO/taxa-counts.json")
    args = parser.parse_args()

    with tempfile.TemporaryDirectory() as tmp:
        idfile = os.path.join(tmp, "MONDO")
        write_mondo_ids(idfile)
        with open(idfile) as inf:
            mondo_ids = {line.split("\t", maxsplit=1)[0] for line in inf if line.strip()}

    uber = UberGraph()
    inherited, asserted, ancestors = fetch_mondo_taxa(uber)
    picked = pick_mondo_taxa(inherited, asserted, ancestors)
    without_override = pick_mondo_taxa(inherited, {}, ancestors)
    non_human_terms = {row["descendent"] for row in uber.get_subclasses_of(NON_HUMAN_ANIMAL_DISEASE)}

    taxed = mondo_ids & picked.keys()
    non_human_by_taxon = collections.Counter(
        taxon for curie in taxed for taxon in picked[curie] if picked[curie] != {HUMAN_TAXON}
    )
    counts = {
        "generated": datetime.date.today().isoformat(),
        "mondo_ids": len(mondo_ids),
        "terms_asserting_a_taxon": len(asserted),
        "ids_with_a_taxon": len(taxed),
        "ids_human": sum(1 for curie in taxed if picked[curie] == {HUMAN_TAXON}),
        "ids_non_human": sum(1 for curie in taxed if picked[curie] != {HUMAN_TAXON}),
        "non_human_ids_by_taxon": dict(non_human_by_taxon.most_common()),
        "own_taxon_overrides": {
            curie: {"own": sorted(picked[curie]), "inherited": sorted(without_override[curie])}
            for curie in sorted(taxed)
            if picked[curie] != without_override.get(curie)
        },
        "ids_with_several_taxa": {curie: sorted(picked[curie]) for curie in sorted(taxed) if len(picked[curie]) > 1},
        "non_human_animal_disease_terms_with_9606": sorted(
            curie for curie in non_human_terms & taxed if HUMAN_TAXON in picked[curie]
        ),
    }
    with open(args.out, "w") as outf:
        json.dump(counts, outf, indent=2)
        outf.write("\n")
    print(json.dumps({k: v for k, v in counts.items() if k != "non_human_ids_by_taxon"}, indent=2))


if __name__ == "__main__":
    main()
