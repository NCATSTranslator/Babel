"""Count, per MRCONSO source, how many codes are on more than one CUI (#1169).

umls.FOLLOWER_SOURCES lets a source's codes follow their CUI only if no code is on two CUIs, since such a code would
merge its CUIs' cliques. Reads the same rows as umls.build_sets() (check_mrconso_line(): English, unsuppressed). --ttys keeps only atoms of
those term types, to count a source under a term-type restriction such as SNOMED CT's PT and FN (#1447).

    uv run python docs/sources/UMLS/meddra-follows-cui/scripts/count_codes_per_cui.py \
        babel_downloads/UMLS/MRCONSO.RRF MDR SNOMEDCT_US
    uv run python docs/sources/UMLS/meddra-follows-cui/scripts/count_codes_per_cui.py \
        babel_downloads/UMLS/MRCONSO.RRF SNOMEDCT_US --ttys PT FN
"""

import argparse
from collections import defaultdict

from src.datahandlers.umls import check_mrconso_line


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("mrconso")
    parser.add_argument("sources", nargs="+", help="MRCONSO SABs, e.g. MDR SNOMEDCT_US")
    parser.add_argument("--ttys", nargs="+", help="count only atoms of these term types, e.g. PT FN")
    args = parser.parse_args()

    cuis_by_code = {sab: defaultdict(set) for sab in args.sources}
    with open(args.mrconso) as inf:
        for line in inf:
            if not check_mrconso_line(line):
                continue
            x = line.split("|")
            if x[11] in cuis_by_code and (args.ttys is None or x[12] in args.ttys):
                cuis_by_code[x[11]][x[13]].add(x[0])

    print("source\tcodes\tcodes_on_2+_cuis")
    for sab, codes in cuis_by_code.items():
        print(f"{sab}\t{len(codes)}\t{sum(1 for cuis in codes.values() if len(cuis) > 1)}")


if __name__ == "__main__":
    main()
