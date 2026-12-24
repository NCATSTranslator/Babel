"""Break UMLS "Cell or Molecular Dysfunction" (T049) CUIs down by their NCIt ancestors.

Asks whether anything in UMLS can tell a T049 concept that is a sequence variant ("EGFR
NM_005228.3:c.2239_2247del9") from one that is a cellular phenotype ("DNA Damage"), so that the
first could be typed ``biolink:SequenceVariant``. It reports:

- the other semantic types T049 CUIs carry (in UMLS 2026AA, none: T049 is always alone);
- how many have an NCIt path in ``MRHIER.RRF``, and for each NCIt ancestor at depths 1-3, how
  many of the CUIs under it have a variant-like name (``VARIANT_LIKE`` in count_t049_retyping.py)
  and how many do not;
- every CUI under NCIt C97926 "Molecular Sequence Variation" whose name is not variant-like, which
  is where a rule keyed on that branch would go wrong.

    uv run python docs/sources/UMLS/cell-or-molecular-dysfunction/scripts/ncit_breakdown.py \\
        --umls-meta <UMLS release>/META --out docs/sources/UMLS/cell-or-molecular-dysfunction/output

``--umls-meta`` is a directory holding MRSTY.RRF, MRCONSO.RRF and MRHIER.RRF.
"""

import argparse
import json
import os
from collections import Counter, defaultdict

from count_t049_retyping import VARIANT_LIKE

T049 = "T049"
SEQUENCE_VARIATION = "C97926"  # NCIt "Molecular Sequence Variation"
DEPTHS = (1, 2, 3)


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--umls-meta", required=True)
    parser.add_argument("--out", required=True)
    args = parser.parse_args()
    os.makedirs(args.out, exist_ok=True)

    stys = defaultdict(set)
    with open(os.path.join(args.umls_meta, "MRSTY.RRF")) as f:
        for line in f:
            cui, tui = line.split("|")[:2]
            stys[cui].add(tui)
    t049 = {cui for cui, tuis in stys.items() if T049 in tuis}
    co_types = Counter(tui for cui in t049 for tui in stys[cui] if tui != T049)

    names, ncit, labels = {}, {}, {}  # CUI -> name; NCI AUI -> (NCIt code, string); NCIt code -> preferred term
    with open(os.path.join(args.umls_meta, "MRCONSO.RRF")) as f:
        for line in f:
            x = line.split("|")
            if x[11] == "NCI":
                ncit[x[7]] = (x[13], x[14])
                if x[12] == "PT":
                    labels[x[13]] = x[14]
            if x[0] in t049 and x[1] == "ENG" and x[2] == "P" and x[4] == "PF" and x[6] == "Y":
                names[x[0]] = x[14]
    variant_like = {cui: bool(VARIANT_LIKE.search(names.get(cui, ""))) for cui in t049}

    ancestors = defaultdict(set)  # CUI -> {(depth, NCIt code)}
    under_sequence_variation = set()
    with open(os.path.join(args.umls_meta, "MRHIER.RRF")) as f:
        for line in f:
            x = line.split("|")
            if x[4] != "NCI" or x[0] not in t049:
                continue
            path = [ncit.get(aui, ("?", ""))[0] for aui in x[6].split(".")] if x[6] else []
            for depth in DEPTHS:
                if len(path) > depth:
                    ancestors[x[0]].add((depth, path[depth]))
            if SEQUENCE_VARIATION in path:
                under_sequence_variation.add(x[0])

    counts = Counter()
    for cui in t049:
        for depth, code in ancestors[cui]:
            counts[(depth, code, variant_like[cui])] += 1
    with open(os.path.join(args.out, "ncit_ancestors.tsv"), "w") as f:
        f.write("depth\tncit\tlabel\tvariant_like_names\tother_names\n")
        keys = {(d, c) for d, c, _ in counts}
        for depth, code in sorted(keys, key=lambda k: (k[0], -(counts[(*k, True)] + counts[(*k, False)]), k[1])):
            f.write(f"{depth}\tNCIT:{code}\t{labels.get(code, '')}\t{counts[(depth, code, True)]}\t")
            f.write(f"{counts[(depth, code, False)]}\n")

    exceptions = sorted(cui for cui in under_sequence_variation if not variant_like[cui])
    with open(os.path.join(args.out, "sequence_variation_not_variant_like.tsv"), "w") as f:
        f.write("cui\tname\n")
        for cui in exceptions:
            f.write(f"UMLS:{cui}\t{names.get(cui, '')}\n")

    no_path = [cui for cui in t049 if not ancestors[cui]]
    summary = {
        "t049_cuis": len(t049),
        "other_semantic_types_on_t049_cuis": dict(co_types),
        "variant_like_names": sum(variant_like.values()),
        "with_an_ncit_path": len(t049) - len(no_path),
        "without_an_ncit_path": {
            "variant_like_names": sum(variant_like[c] for c in no_path),
            "other_names": sum(not variant_like[c] for c in no_path),
        },
        "under_ncit_molecular_sequence_variation": {
            "variant_like_names": len(under_sequence_variation) - len(exceptions),
            "other_names": len(exceptions),
        },
    }
    with open(os.path.join(args.out, "ncit_summary.json"), "w") as f:
        json.dump(summary, f, indent=2)
        f.write("\n")
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
