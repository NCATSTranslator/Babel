#!/usr/bin/env python
"""List the SNOMED CT codes that MRCONSO places on more than one CUI the anatomy pipeline claims.

The anatomy UMLS concord (build_anatomy_umls_relationships()) also takes SNOMEDCT_US atoms, so SNOMEDCT_CONCORD_TTYS
changes it too, but not as it changes disease. Anatomy runs every concord through remove_overused_xrefs(), which drops
a code that two CUIs are paired with, so a code listed here joined nothing while every term type counted. With only
its PT and FN counted, it is paired with one CUI, survives the filter, and joins that CUI's clique. A code with an atom
on just one anatomy CUI goes the other way: if its PT is on some other CUI, it loses its pair.

It selects anatomy's CUIs with anatomy.write_umls_ids() from ``--mrsty`` alone, without the MeSH ownership file, so a
few CUIs that follow their MeSH descriptor in or out are missed.

Writes ``anatomy_multi_cui.tsv`` beside the README (one row per code: the CUI holding its PT, then the other anatomy
CUIs with the term types of their atoms there) and a summary on stdout.

Usage:
    uv run python docs/sources/UMLS/snomed-term-types/scripts/anatomy_snomed_codes.py \\
        --mrconso babel_downloads/UMLS/MRCONSO.RRF --mrsty babel_downloads/UMLS/MRSTY.RRF \\
        --labels babel_downloads/UMLS/labels > docs/sources/UMLS/snomed-term-types/anatomy_snomed_codes.txt
"""

import argparse
import collections
import csv
import tempfile
from pathlib import Path

from src.createcompendia import anatomy
from src.datahandlers import umls

OUTPUT_DIR = Path(__file__).resolve().parent.parent


def snomed_atoms_by_code(mrconso):
    """Map each SNOMED CT code to {CUI: set of term types} over the English, unsuppressed atoms build_sets() reads.

    The same as replay_snomed_term_types.py's, repeated so that each script runs on its own."""
    atoms = collections.defaultdict(lambda: collections.defaultdict(set))
    with open(mrconso) as inf:
        for line in inf:
            if "|SNOMEDCT_US|" not in line or not umls.check_mrconso_line(line):
                continue
            x = line.split("|")
            if x[11] == "SNOMEDCT_US":
                atoms[x[13]][x[0]].add(x[12])
    return atoms


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--mrconso", required=True)
    parser.add_argument("--mrsty", required=True)
    parser.add_argument("--labels", required=True, help="UMLS CURIE<TAB>label file")
    args = parser.parse_args()

    with tempfile.TemporaryDirectory() as tmp:
        ids = Path(tmp) / "UMLS"
        anatomy.write_umls_ids(args.mrsty, str(ids), umls_labels=args.labels)
        with open(ids) as inf:
            claimed = {line.split("\t")[0].split(":")[1] for line in inf}
    labels = {}
    with open(args.labels) as inf:
        for line in inf:
            curie, _, label = line.rstrip("\n").partition("\t")
            labels[curie.removeprefix("UMLS:")] = label

    atoms = snomed_atoms_by_code(args.mrconso)
    multi = {code: cuis for code, cuis in atoms.items() if sum(cui in claimed for cui in cuis) > 1}
    lose = sum(
        1
        for cuis in atoms.values()
        if not any("PT" in ts and cui in claimed for cui, ts in cuis.items()) and any(cui in claimed for cui in cuis)
    )
    with open(OUTPUT_DIR / "anatomy_multi_cui.tsv", "w", newline="") as outf:
        writer = csv.writer(outf, delimiter="\t", lineterminator="\n")
        writer.writerow(["snomed_code", "pt_cui", "pt_cui_label", "other_anatomy_cuis"])
        for code, cuis in sorted(multi.items()):
            pt = next(cui for cui, ts in cuis.items() if "PT" in ts)
            others = sorted((cui, sorted(ts)) for cui, ts in cuis.items() if cui != pt and cui in claimed)
            writer.writerow(
                [
                    f"SNOMEDCT:{code}",
                    pt,
                    labels.get(pt, ""),
                    "; ".join(f"{cui} {labels.get(cui, '')} ({','.join(ts)})" for cui, ts in others),
                ]
            )
    print(f"Anatomy CUIs (by semantic type, without MeSH ownership): {len(claimed)}")
    gain = sum(1 for cuis in multi.values() if any("PT" in ts and cui in claimed for cui, ts in cuis.items()))
    print(f"SNOMED CT codes on more than one anatomy CUI (the overuse filter dropped them): {len(multi)}")
    print(f"  of which anatomy claims the PT CUI, so they now join its clique: {gain}")
    print(f"SNOMED CT codes whose PT CUI anatomy doesn't claim but another of whose CUIs it does: {lose}")


if __name__ == "__main__":
    main()
