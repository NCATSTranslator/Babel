"""Count the T033/T034 CUIs the disease pipeline doesn't claim that MRCONSO ties to an HP term.

Since #818 the disease pipeline doesn't claim T033 "Finding" or T034 "Laboratory or Test Result" CUIs, so the UMLS
concord (umls.build_sets()) writes none of their HPO pairs. HP's own UMLS xrefs, the other route into an HP clique,
went with HP's 2026-09-01 release (#1203). This counts what those two together leave out: unclaimed T033/T034 CUIs
holding an HPO atom, split by whether the atom is the HP term's preferred term (PT, the only HPO atom the UMLS
concord takes once #1446 lands) or only a synonym or entry term, and how many MedDRA codes those CUIs hold.

Reads the rows umls.build_sets() reads (check_mrconso_line(): English, unsuppressed). The ids files say what the
disease pipeline claims and which HP terms it holds; take them from the build being asked about. With --hp-concord
and --umls-concord (an earlier build's intermediate/disease/concords/HP and UMLS), it also counts how many of the HP
term -> CUI links each of those concords had: HP's own xrefs, and, in a build from before #818, the UMLS concord.

    uv run python docs/sources/UMLS/unclaimed-finding-cuis/scripts/count_hp_atoms.py \
        babel_downloads/UMLS/MRCONSO.RRF babel_downloads/UMLS/MRSTY.RRF \
        babel_outputs/intermediate/disease/ids/UMLS babel_outputs/intermediate/disease/ids/HP \
        --hp-concord <earlier build>/intermediate/disease/concords/HP \
        --umls-concord <earlier build>/intermediate/disease/concords/UMLS
"""

import argparse
from collections import defaultdict

from src.datahandlers.umls import check_mrconso_line
from src.model.intermediates import read_concords

FINDING_TUIS = {"T033", "T034"}
SAMPLE_SIZE = 10


def first_column(path):
    with open(path) as inf:
        return {line.split("\t")[0].strip() for line in inf if line.strip()}


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("mrconso")
    parser.add_argument("mrsty")
    parser.add_argument("umls_ids", help="the disease pipeline's ids/UMLS")
    parser.add_argument("hp_ids", help="the disease pipeline's ids/HP")
    parser.add_argument("--hp-concord", help="an earlier build's intermediate/disease/concords/HP, to compare with")
    parser.add_argument("--umls-concord", help="an earlier build's intermediate/disease/concords/UMLS, to compare with")
    args = parser.parse_args()

    claimed = {curie.removeprefix("UMLS:") for curie in first_column(args.umls_ids)}
    hp_terms = first_column(args.hp_ids)
    with open(args.mrsty) as inf:
        finding = {x[0] for x in (line.split("|") for line in inf) if x[1] in FINDING_TUIS}
    unclaimed = finding - claimed

    hpo_ttys = defaultdict(lambda: defaultdict(set))  # CUI -> HP term -> term types
    meddra = defaultdict(set)
    hp_labels = {}
    with open(args.mrconso) as inf:
        for line in inf:
            if not check_mrconso_line(line):
                continue
            x = line.split("|")
            cui = x[0]
            if cui not in unclaimed:
                continue
            if x[11] == "HPO":
                hpo_ttys[cui][x[13]].add(x[12])
                if x[12] == "PT":
                    hp_labels[x[13]] = x[14]
            elif x[11] == "MDR":
                meddra[cui].add(x[13])

    pt_cuis = {cui for cui, terms in hpo_ttys.items() if any("PT" in ttys for ttys in terms.values())}
    pt_links = {(term, f"UMLS:{cui}") for cui in pt_cuis for term, ttys in hpo_ttys[cui].items() if "PT" in ttys}
    pt_terms = {term for term, _cui in pt_links}
    other_cuis = set(hpo_ttys) - pt_cuis

    print(f"T033/T034 CUIs: {len(finding)}; not in ids/UMLS: {len(unclaimed)}")
    print(f"  ...holding an HPO atom: {len(hpo_ttys)}, with {sum(len(meddra[c]) for c in hpo_ttys)} MedDRA codes")
    print(
        f"  ...holding an HP term's PT atom: {len(pt_cuis)}, with {sum(len(meddra[c]) for c in pt_cuis)} MedDRA "
        f"codes; {len(pt_terms)} HP terms, {len(pt_terms & hp_terms)} of them in ids/HP"
    )
    print(f"  ...holding only HPO synonym or entry-term atoms: {len(other_cuis)}")
    # Rows run HP -> UMLS in the HP concord and UMLS -> HP in the UMLS concord; compare them as (HP term, CUI).
    earlier = {}
    if args.hp_concord:
        earlier["HP"] = {(subject, obj) for subject, _predicate, obj in read_concords(args.hp_concord)}
    if args.umls_concord:
        earlier["UMLS"] = {(obj, subject) for subject, _predicate, obj in read_concords(args.umls_concord)}
    for name, links in earlier.items():
        print(f"  ...of those {len(pt_links)} HP term -> PT CUI links, the {name} concord has {len(pt_links & links)}")
    if len(earlier) == 2:
        print(f"  ...and the two together have {len(pt_links & (earlier['HP'] | earlier['UMLS']))}")
    print("Sample (HP term, its label, the CUI holding its PT atom, that CUI's MedDRA codes):")
    for term, cui in sorted(pt_links)[:SAMPLE_SIZE]:
        print(f"  {term}\t{hp_labels[term]}\t{cui}\t{len(meddra[cui.removeprefix('UMLS:')])}")


if __name__ == "__main__":
    main()
