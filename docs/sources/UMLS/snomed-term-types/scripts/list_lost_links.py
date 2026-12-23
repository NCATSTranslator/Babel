#!/usr/bin/env python
"""List the HP terms or SNOMED CT codes whose every link to a claimed CUI the term-type restrictions cut.

umls.build_sets() pairs a code only with CUIs its pipeline claims (``ids/UMLS``). Before HPO_CONCORD_TTYS and
SNOMEDCT_CONCORD_TTYS a code could be paired through any atom; now only through its preferred term (and, for SNOMED CT,
its fully specified name). A code whose preferred term is on a CUI no pipeline claims, but which has a synonym on one
that is claimed, had a row in the UMLS concord and now has none. This lists those codes, one row each:

- ``code``, ``label``: the code and its preferred term in MRCONSO;
- ``pt_cui``: the CUI holding that preferred term;
- ``claimed_cuis``: the claimed CUIs it used to be paired with, with the term types of its atoms there;
- ``followed``: for HP, whether the disease pipeline's UMLS_followers concord names the term with ``pt_cui``, which
  puts the CUI in the term's clique all the same (#1493);
- ``other_concords``: the files given with ``--concords`` that name the code. A SNOMED CT code in none of them reaches
  Babel no other way, since SNOMED CT has no ids file, so it stops normalizing (#1500 would bring it back).

This needs only ids files and concords, so unlike the replays it doesn't build cliques. ``--ids-umls`` decides the
answer: take it from a build whose code matches the checkout's. A summary goes to stdout.

Usage, over a build that has both pipelines' intermediates (I = babel_outputs/intermediate, U = babel_downloads/UMLS,
D = docs/sources)::

    uv run python $D/UMLS/snomed-term-types/scripts/list_lost_links.py SNOMEDCT_US \\
        --mrconso $U/MRCONSO.RRF --ids-umls $I/disease/ids/UMLS $I/anatomy/ids/UMLS \\
        --concords $I/disease/concords/{HP,MONDO,DOID,EFO,Manual} $I/anatomy/concords/UBERON \\
        --output $D/UMLS/snomed-term-types/lost_links.tsv
    uv run python $D/UMLS/snomed-term-types/scripts/list_lost_links.py HPO \\
        --mrconso $U/MRCONSO.RRF --ids-umls $I/disease/ids/UMLS --mrsty $U/MRSTY.RRF \\
        --output $D/HP/umls-term-types/lost_links.tsv
"""

import argparse
import collections
import csv
import tempfile
from pathlib import Path

from src.createcompendia import diseasephenotype
from src.datahandlers import umls
from src.model.intermediates import read_concords
from src.prefixes import HP, SNOMEDCT, UMLS
from src.util import get_repo_root

PREFIXES = {"HPO": HP, "SNOMEDCT_US": SNOMEDCT}


def atoms_by_code(mrconso, sab):
    """Map each code CURIE of ``sab`` to {CUI CURIE: set of term types}, and to its PT string, over the atoms build_sets() reads."""
    atoms = collections.defaultdict(lambda: collections.defaultdict(set))
    labels = {}
    with open(mrconso) as inf:
        for line in inf:
            if f"|{sab}|" not in line or not umls.check_mrconso_line(line):
                continue
            x = line.split("|")
            if x[11] != sab:
                continue
            # MRCONSO writes HP's codes as CURIEs already, and SNOMED CT's bare.
            code = x[13] if x[13].startswith(PREFIXES[sab] + ":") else f"{PREFIXES[sab]}:{x[13]}"
            atoms[code][f"{UMLS}:{x[0]}"].add(x[12])
            if x[12] == "PT":
                labels[code] = x[14]
    return atoms, labels


def lost_links(atoms, kept_ttys, claimed):
    """The codes with an atom on a CUI in ``claimed``, but none of ``kept_ttys`` on one."""
    return sorted(
        code
        for code, cuis in atoms.items()
        if any(cui in claimed for cui in cuis)
        and not any(cui in claimed and ttys & kept_ttys for cui, ttys in cuis.items())
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("sab", choices=sorted(PREFIXES), help="the MRCONSO source to list")
    parser.add_argument("--mrconso", required=True)
    parser.add_argument(
        "--ids-umls", nargs="+", required=True, help="ids/UMLS of each pipeline that concords the source"
    )
    parser.add_argument("--concords", nargs="*", default=[], help="other concord files to look the lost codes up in")
    parser.add_argument("--mrsty", help="needed for HPO, to work out what UMLS_followers attaches")
    parser.add_argument("--output", required=True)
    args = parser.parse_args()
    if args.sab == "HPO" and (not args.mrsty or len(args.ids_umls) != 1):
        parser.error("HPO needs --mrsty, and the disease pipeline's ids/UMLS alone")

    claimed = set().union(*(umls.read_umls_ids(path) for path in args.ids_umls))
    atoms, labels = atoms_by_code(args.mrconso, args.sab)
    lost = lost_links(atoms, umls.DEFAULT_ACCEPTABLE_TTYS[args.sab], claimed)

    followed = set()
    if args.sab == "HPO":
        with tempfile.TemporaryDirectory() as tmp:
            followers = str(Path(tmp) / diseasephenotype.UMLS_FOLLOWERS_BASENAME)
            diseasephenotype.build_disease_umls_followers(
                args.mrconso,
                args.mrsty,
                args.ids_umls[0],
                str(get_repo_root() / "input_data" / "badumls"),
                followers,
                str(Path(tmp) / "metadata.yaml"),
            )
            followed = {(subject, obj) for subject, _predicate, obj in read_concords(followers)}

    elsewhere = collections.defaultdict(set)
    for path in args.concords:
        # Name a concord by its pipeline too: both have a UMLS. <pipeline>/concords/<name>
        name = f"{Path(path).parent.parent.name}/{Path(path).name}"
        for subject, _predicate, obj in read_concords(path):
            for curie in (subject, obj):
                if curie in atoms:
                    elsewhere[curie].add(name)

    kept_followed = in_other = 0
    with open(args.output, "w", newline="") as outf:
        writer = csv.writer(outf, delimiter="\t", lineterminator="\n")
        writer.writerow(["code", "label", "pt_cui", "claimed_cuis", "followed", "other_concords"])
        for code in lost:
            cuis = atoms[code]
            pt_cuis = sorted(cui for cui, ttys in cuis.items() if "PT" in ttys)
            is_followed = any((code, cui) in followed for cui in pt_cuis)
            kept_followed += is_followed
            in_other += bool(elsewhere[code])
            writer.writerow(
                [
                    code,
                    labels.get(code, ""),
                    "; ".join(pt_cuis),
                    "; ".join(
                        f"{cui} ({','.join(sorted(ttys))})" for cui, ttys in sorted(cuis.items()) if cui in claimed
                    ),
                    ("yes" if is_followed else "no") if args.sab == "HPO" else "",
                    "; ".join(sorted(elsewhere[code])),
                ]
            )
    print(f"{args.sab} codes in MRCONSO: {len(atoms)}; CUIs claimed: {len(claimed)}")
    unclaimed = sum(1 for cuis in atoms.values() if not any(cui in claimed and "PT" in t for cui, t in cuis.items()))
    print(f"Codes whose preferred term is on a CUI not claimed: {unclaimed}")
    print(f"Codes that lose every link to a claimed CUI: {len(lost)}")
    if args.sab == "HPO":
        print(f"  of which UMLS_followers links to their preferred term's CUI: {kept_followed}")
    if args.concords:
        print(f"  of which another concord names: {in_other}")


if __name__ == "__main__":
    main()
