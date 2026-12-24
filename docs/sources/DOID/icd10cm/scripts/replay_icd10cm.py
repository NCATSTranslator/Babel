#!/usr/bin/env python
"""Measure what keeping DOID's ``ICD10CM:`` spelling, instead of renaming it to ``ICD10:``, does to the disease cliques.

DOID writes its ICD-10 cross-references as ``ICD10CM:G11.4``. ``config.yaml: disease_xref_prefixes[DOID]`` renamed
them to WHO ICD-10's ``ICD10:``, while MONDO's ``ICD10CM:`` xrefs kept their spelling. Since Biolink 4.6.0 registers
both prefixes for ``biolink:Disease`` as separate vocabularies, the rename has gone. This script replays the production
``compute_cliques_for_impact_report()`` over a build's disease intermediate files twice: once with ``concords/DOID``
as an older build wrote it (``ICD10:``), and once with those targets respelled ``ICD10CM:``, which is what the
handler writes now. The DOID xref file has no raw ``ICD10:`` targets, so the respelling is exact.

It reports:

  1. the ICD-10 targets DOID and MONDO write, and how many of DOID's have two or more characters after the dot, a
     shape only ICD-10-CM has (WHO ICD-10 stops at one);
  2. the codes DOID's one-claimant rows share with MONDO, whether their DOID and MONDO claimants already shared a
     clique before the change, and, for those that did not, which of the two cliques holds the code afterwards;
  3. every clique that only exists on one side of the change, ignoring the ICD-10 members themselves, whose
     spelling is the point of the change. Each merge is listed with its members' labels;
  4. the ICD-10 members of the cliques on both sides, by prefix.

Concords and ids go to glom() in ``config.yaml``'s order, as in a build, since the order decides which merges win.

Usage, against a directory holding a build's ``disease/concords/`` and ``disease/ids/`` written by current code
(``docs/sources/EFO/pmid-xrefs/scripts/assemble_current_inputs.py`` brings an older build up to date)::

    uv run python docs/sources/DOID/icd10cm/scripts/replay_icd10cm.py <intermediate> \
        [--labels babel_downloads] > docs/sources/DOID/icd10cm/replay.txt

``--labels`` names the ``babel_downloads`` directory, whose ``<PREFIX>/labels`` files label the merged members.
If ``concords/DOID`` already says ``ICD10CM:``, the "before" side is rebuilt by respelling it back to ``ICD10:``.
"""

import argparse
import shutil
import tempfile
from collections import defaultdict
from pathlib import Path

from src.createcompendia.diseasephenotype import DEFAULT_BAD_XREFS, compute_cliques_for_impact_report
from src.prefixes import DOID, ICD10, ICD10CM, MONDO
from src.util import get_config

ICD10_PREFIXES = {ICD10, ICD10CM}


def read_rows(path):
    with open(path) as inf:
        return [line.rstrip("\r\n").split("\t") for line in inf if line.strip()]


def write_rows(path, rows):
    with open(path, "w") as outf:
        for row in rows:
            outf.write("\t".join(row) + "\n")


def respell(rows, old, new):
    """The rows with every ``old:`` target written ``new:``."""
    return [[*row[:-1], f"{new}:{row[-1].split(':', 1)[1]}"] if row[-1].startswith(f"{old}:") else row for row in rows]


def code(curie):
    return curie.split(":", 1)[1]


def is_icd10(curie):
    return curie.split(":", 1)[0] in ICD10_PREFIXES


def cm_only_shape(local_id):
    """True for a code with two or more characters after the dot, which only ICD-10-CM has (``D47.01``)."""
    return "." in local_id and len(local_id.split(".", 1)[1]) >= 2


def replay(concords_dir, ids_dir, mesh_ownership):
    """The cliques the build would make of these files, read in config.yaml's order as the build reads them."""
    config = get_config()
    # MONDO_close is not in disease_concords: the build passes it to glom() separately, and it is found by name here.
    concords = [str(concords_dir / name) for name in [*config["disease_concords"], "MONDO_close"]]
    ids = [str(ids_dir / name) for name in config["disease_ids"]]
    dicts, _types = compute_cliques_for_impact_report(
        concords, ids, badxrefs=DEFAULT_BAD_XREFS, mesh_ownership=mesh_ownership
    )
    return dicts


def distinct_cliques(dicts):
    return {id(members): members for members in dicts.values()}.values()


def without_icd10(dicts):
    """Each distinct clique as a frozenset of its members other than ICD-10 codes; ICD-10-only cliques vanish."""
    return {frozenset(c for c in members if not is_icd10(c)) for members in distinct_cliques(dicts)} - {frozenset()}


def icd10_members(dicts):
    counts = defaultdict(int)
    for curie in dicts:
        if is_icd10(curie):
            counts[curie.split(":", 1)[0], cm_only_shape(code(curie))] += 1
    return counts


def read_labels(labels_dir, prefixes):
    labels = {}
    if labels_dir is None:
        return labels
    for prefix in prefixes:
        path = labels_dir / prefix / "labels"
        if path.exists():
            for row in read_rows(path):
                if len(row) >= 2:
                    labels.setdefault(row[0], row[1])
    return labels


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("intermediate", type=Path, help="A build's intermediate/ directory (needs disease/).")
    parser.add_argument("--labels", type=Path, help="A babel_downloads/ directory, to label merged members.")
    args = parser.parse_args(argv)
    concords_dir = args.intermediate / "disease" / "concords"
    ids_dir = args.intermediate / "disease" / "ids"
    # The build skips concord pairs naming a CUI another pipeline owns; older builds have no ownership file.
    ownership_file = args.intermediate / "umls" / "mesh_ownership.tsv"
    mesh_ownership = str(ownership_file) if ownership_file.exists() else None

    doid_rows = read_rows(concords_dir / DOID)
    renamed = respell(doid_rows, ICD10CM, ICD10)
    kept = respell(renamed, ICD10, ICD10CM)
    mondo_rows = read_rows(concords_dir / MONDO) + read_rows(concords_dir / f"{MONDO}_close")

    doid_claimants = defaultdict(set)
    for subject, _pred, obj in kept:
        if obj.startswith(f"{ICD10CM}:"):
            doid_claimants[code(obj)].add(subject)
    mondo_claimants = defaultdict(set)
    for subject, _pred, obj in mondo_rows:
        if obj.startswith(f"{ICD10CM}:"):
            mondo_claimants[code(obj)].add(subject)

    print("# 1. ICD-10 targets")
    print("source\trows\tcodes\tcodes with 2+ characters after the dot (ICD-10-CM only)")
    for name, claimants in (("DOID", doid_claimants), ("MONDO + MONDO_close", mondo_claimants)):
        rows = sum(len(s) for s in claimants.values())
        print(f"{name}\t{rows}\t{len(claimants)}\t{sum(1 for c in claimants if cm_only_shape(c))}")
    raw_icd10 = sum(1 for row in doid_rows if row[-1].startswith(f"{ICD10}:"))
    print(f"DOID rows already spelled {ICD10}: in the input\t{raw_icd10}")

    print("\n# 2. Codes DOID's one-claimant rows share with MONDO")
    one_claimant = {c for c, s in doid_claimants.items() if len(s) == 1}
    shared = sorted(one_claimant & mondo_claimants.keys())
    print(f"DOID codes with one claimant (the rest are dropped by DOID's scoped overuse filter)\t{len(one_claimant)}")
    print(f"of which MONDO also cites\t{len(shared)}")
    print(f"of which MONDO does not\t{len(one_claimant - mondo_claimants.keys())}")
    print(f"codes MONDO cites and DOID does not\t{len(mondo_claimants.keys() - doid_claimants.keys())}")

    with tempfile.TemporaryDirectory() as tmp:
        sides = {}
        for side, rows in (("before", renamed), ("after", kept)):
            side_concords = Path(tmp) / side
            shutil.copytree(concords_dir, side_concords)
            write_rows(side_concords / DOID, rows)
            sides[side] = replay(side_concords, ids_dir, mesh_ownership)
    before, after = sides["before"], sides["after"]

    def clique_of(dicts, curie):
        return dicts.get(curie, frozenset())

    apart = [
        c
        for c in shared
        if clique_of(before, next(iter(doid_claimants[c]))) is not clique_of(before, next(iter(mondo_claimants[c])))
    ]
    print(f"shared codes whose DOID and MONDO claimants were in different cliques before\t{len(apart)}")
    # glom() won't put two MONDO (or two DOID) ids in one clique, so these codes can't merge the two cliques: the code
    # joins whichever clique glom() reaches first, and the other clique no longer has it.
    print("code\tDOID claimant\tMONDO claimant\tclique holding the code after")
    for c in apart:
        (doid,), (mondo,) = doid_claimants[c], mondo_claimants[c]
        holder = clique_of(after, f"{ICD10CM}:{c}")
        where = (
            "both" if {doid, mondo} <= holder else DOID if doid in holder else MONDO if mondo in holder else "neither"
        )
        print(f"{ICD10CM}:{c}\t{doid}\t{mondo}\t{where}")

    print("\n# 3. Cliques that only exist on one side (ICD-10 members ignored)")
    before_cliques, after_cliques = without_icd10(before), without_icd10(after)
    only_before, only_after = before_cliques - after_cliques, after_cliques - before_cliques
    print(f"cliques before\t{len(before_cliques)}")
    print(f"cliques after\t{len(after_cliques)}")
    print(f"only before\t{len(only_before)}")
    print(f"only after\t{len(only_after)}")
    labels = read_labels(args.labels, ("DOID", "MONDO", "HP", "EFO", "MESH", "NCIT", "UMLS", "OMIM", "ORDO"))
    for members in sorted(sorted(c) for c in only_after):
        print(f"\nafter: {len(members)} members, from {sum(1 for c in only_before if c <= set(members))} cliques")
        for curie in members:
            if curie.split(":", 1)[0] in (DOID, MONDO, "HP", "EFO"):
                print(f"\t{curie}\t{labels.get(curie, '')}")
        icd = sorted(c for c in after[members[0]] if is_icd10(c))
        print(f"\tICD-10 members: {' '.join(icd)}")

    print("\n# 4. ICD-10 members of the cliques")
    print("side\tprefix\tone character or fewer after the dot\ttwo or more (ICD-10-CM only)")
    for side, dicts in (("before", before), ("after", after)):
        counts = icd10_members(dicts)
        for prefix in (ICD10, ICD10CM):
            print(f"{side}\t{prefix}\t{counts[prefix, False]}\t{counts[prefix, True]}")


if __name__ == "__main__":
    main()
