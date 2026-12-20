#!/usr/bin/env python
"""Compare two would-be sources of HP-UMLS links with the HPO atoms Babel already reads from MRCONSO.

HP 2026-09-01 removed its UMLS xrefs (#1203). HPO's mappings page points to Monarch's ``umls_hp.sssom.tsv`` instead,
and the last HP release with xrefs, 2026-06-23, could be pinned. Babel already links HP terms to UMLS through
MRCONSO's HPO atoms (diseasephenotype.build_disease_umls_relationships()), so this asks what either source would add.
Each (CUI, HP term) pair is put in one class:

  - ``PT``: MRCONSO has the HP term's preferred-term atom on that CUI, so Babel reads the pair already;
  - ``HPO atom of another type``: only an entry term, synonym or obsolete name of the HP term is on that CUI, the
    kind of pair #1446 stops reading because it ties one HP term to several CUIs;
  - ``HP's PT is on another CUI``: the pair ties the HP term to a second CUI, which would merge the two;
  - ``HP term has no PT in UMLS``: the only pairs that would link a term MRCONSO doesn't.

Usage, with UMLS's MRCONSO.RRF and a directory to download the two pinned files into::

    uv run python docs/sources/HP/lost-xrefs/scripts/compare_umls_sources.py <MRCONSO.RRF> data/hp-lost-xrefs \\
        > docs/sources/HP/lost-xrefs/compare_umls_sources.txt
"""

import argparse
import csv
from collections import Counter, defaultdict
from pathlib import Path

from src.datahandlers.hp import read_obo_xrefs
from src.util import get_config
from src.utils.http_download import download_pinned_url

# Monarch's UMLS-HP mapping set, from the same dated snapshot as the curated SNOMED CT set config.yaml pins.
UMLS_HP_SSSOM = {
    "url": "https://data.monarchinitiative.org/mappings/2026-10-04/umls_hp.sssom.tsv",
    "sha256": "fd5c1c174ef04fd53a683873379ffadb8cd65a19892b8f26da0867d78729a288",
}

PT = "PT"
CLASSES = ["PT", "HPO atom of another type", "HP's PT is on another CUI", "HP term has no PT in UMLS"]
EXAMPLES = 5


def read_hpo_atoms(mrconso):
    """Return {(CUI, HP CURIE): term types} for MRCONSO's HPO atoms, and {HP CURIE: CUIs holding its PT}."""
    ttys = defaultdict(set)
    pt_cuis = defaultdict(set)
    with open(mrconso) as inf:
        for line in inf:
            fields = line.split("|")
            if fields[11] != "HPO":
                continue
            cui, tty, code = fields[0], fields[12], fields[13]
            ttys[(cui, code)].add(tty)
            if tty == PT:
                pt_cuis[code].add(cui)
    return ttys, pt_cuis


def read_umls_hp_sssom(path):
    """Return the (CUI, HP CURIE) pairs of umls_hp.sssom.tsv; every row's predicate is oboInOwl:hasDbXref."""
    with open(path, newline="") as inf:
        rows = csv.DictReader((line for line in inf if not line.startswith("#")), delimiter="\t")
        return [(row["subject_id"].removeprefix("umls:"), row["object_id"]) for row in rows]


def classify(pairs, ttys, pt_cuis):
    """Count pairs by class, keeping a few examples of each."""
    counts = Counter()
    examples = defaultdict(list)
    for cui, term in pairs:
        found = ttys.get((cui, term), set())
        if PT in found:
            cls = CLASSES[0]
        elif found:
            cls = CLASSES[1]
        elif pt_cuis.get(term):
            cls = CLASSES[2]
        else:
            cls = CLASSES[3]
        counts[cls] += 1
        if len(examples[cls]) < EXAMPLES:
            detail = ",".join(sorted(found)) if found else ",".join(sorted(pt_cuis.get(term, [])))
            examples[cls].append(f"{term} -> {cui} ({detail})" if detail else f"{term} -> {cui}")
    return counts, examples


def report(title, pairs, ttys, pt_cuis):
    counts, examples = classify(pairs, ttys, pt_cuis)
    print(f"## {title}: {len(pairs)} pairs, {len(set(term for _, term in pairs))} HP terms")
    for cls in CLASSES:
        print(f"  {counts[cls]:>6}  {cls}")
        for example in examples[cls]:
            print(f"            e.g. {example}")
    print()


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("mrconso", type=Path, help="UMLS's MRCONSO.RRF.")
    parser.add_argument("downloads", type=Path, help="Where to download the pinned files (kept if already there).")
    args = parser.parse_args(argv)

    sssom = args.downloads / "umls_hp.sssom.tsv"
    legacy = args.downloads / "hp-legacy.obo"
    download_pinned_url(UMLS_HP_SSSOM["url"], str(sssom), UMLS_HP_SSSOM["sha256"])
    pinned_hp = get_config()["disease_hp_snomedct"]["legacy_hp"]
    download_pinned_url(pinned_hp["url"], str(legacy), pinned_hp["sha256"])

    ttys, pt_cuis = read_hpo_atoms(args.mrconso)
    print(f"MRCONSO: {len(ttys)} (CUI, HP term) pairs among HPO atoms; {len(pt_cuis)} HP terms have a PT atom")
    print("Examples give the HPO term types on that CUI, or else the CUIs holding the HP term's PT.")
    print()
    report(UMLS_HP_SSSOM["url"], read_umls_hp_sssom(sssom), ttys, pt_cuis)
    legacy_pairs = [
        (cui, term)
        for term, xrefs in sorted(read_obo_xrefs(legacy, {"UMLS"}).items())
        for _prefix, cui in sorted(xrefs)
    ]
    report(f"UMLS xrefs of {pinned_hp['url']}", legacy_pairs, ttys, pt_cuis)


if __name__ == "__main__":
    main()
