#!/usr/bin/env python
"""Sort EFO's ClinicalFinding classes into a few proposed groups of measurement branches, to decide their types.

Every EFO class under EFO:0001444 "measurement" is typed biolink:ClinicalFinding (``diseasephenotype.EFO_ID_ROOTS``).
Most are lab and biomarker assays, which Biolink's description of ClinicalFinding names; the rest (behavioural,
exposure, time, experimental design) may need another type or no place in Babel. Mapping each of the ~360 classes
directly under "measurement" (its *branches*) to a type is the wrong unit, and this script shows why, so it
proposes a handful of groups of branches instead. ``PROPOSED_GROUPS`` is that proposal, for discussion: a class
belongs to the first group with a branch above it.

It writes:

``branch_groups.csv``
    Each grouped branch: its group, label, how many ClinicalFinding classes are under it, and how many of those
    an earlier group already took.

``ungrouped_classes.csv``
    Every ClinicalFinding class in no group, with its label, definition and the branches it is under, to sort by
    hand.

and prints the per-group counts and the branch statistics (save it as ``branch_groups.txt``).

Usage:
    uv run python docs/sources/EFO/measurement/scripts/group_measurement_branches.py babel_downloads/EFO/efo.owl \\
        > docs/sources/EFO/measurement/branch_groups.txt
"""

import argparse
import csv
import sys
from collections import Counter, defaultdict
from pathlib import Path

# replay_clinical_finding.py sits beside this script, and puts the repository root on sys.path for both.
sys.path.insert(0, str(Path(__file__).resolve().parent))

from replay_clinical_finding import (  # noqa: E402
    MEASUREMENT_IRI,
    OUTPUT_DIR,
    curie_of,
    descendants,
    efo_types,
    read_owl,
)

from src.categories import CLINICAL_FINDING  # noqa: E402

EFO_IRI = "http://www.ebi.ac.uk/efo/EFO_"

# Groups of EFO branches (classes directly under EFO:0001444 "measurement"), in precedence order. A proposal to
# argue over, not a settled classification: see docs/sources/EFO/measurement/README.md.
PROPOSED_GROUPS = {
    "lab or biomarker assay": [
        "EFO:0004747",  # protein measurement
        "EFO:0004725",  # metabolite measurement
        "EFO:0005105",  # lipid or lipoprotein measurement
        "EFO:0010968",  # phosphate measurement
        "EFO:0007034",  # seropositivity measurement
        "EFO:0004503",  # hematological measurement
        "EFO:0005134",  # amino acid measurement
        "EFO:0004730",  # hormone measurement
        "EFO:0010514",  # organic anion measurement
        "EFO:0010468",  # carboxylic acid measurement
        "EFO:0004998",  # carbohydrate measurement
        "EFO:0004729",  # vitamin measurement
        "EFO:0004872",  # inflammatory biomarker measurement
        "EFO:0005127",  # cancer biomarker measurement
        "EFO:0006843",  # infectious disease biomarker
        "EFO:0006841",  # respiratory disease biomarker
        "EFO:0006842",  # diabetes mellitus biomarker
        "EFO:0004297",  # clinical laboratory measurement
    ],
    "physiological or anthropometric": [
        "EFO:0004298",  # cardiovascular measurement
        "EFO:0004302",  # anthropometric measurement
        "EFO:0004512",  # bone measurement
        "EFO:0004731",  # eye measurement
        "EFO:0003892",  # pulmonary function measurement
        "EFO:0004303",  # vital signs
        "EFO:0004346",  # neuroimaging measurement
    ],
    "behavioural or psychological": [
        "EFO:0006848",  # mental or behavioural disorder biomarker
        "EFO:0007911",  # personality trait measurement
        "EFO:0009095",  # psychological measurement
    ],
    "exposure or consumption": [
        "EFO:0007010",  # drug use measurement
        "EFO:0008111",  # diet measurement
        "EFO:0008360",  # environmental exposure measurement
        "EFO:0010088",  # beverage consumption measurement
    ],
    "temporal or population": [
        "EFO:0000719",  # temporal measurement
        "EFO:0004557",  # population measurement
    ],
}

# Imported classes EFO also files measurement classes under: attributes from OBA and qualities from PATO. They are
# a second axis across EFO's own branches, not a kind of measurement of their own.
CROSS_AXES = ["OBA:0100003", "PATO:0000070"]  # anatomical entity attribute, amount


def iri_of(curie):
    prefix, local = curie.split(":")
    return f"{EFO_IRI}{local}" if prefix == "EFO" else f"http://purl.obolibrary.org/obo/{prefix}_{local}"


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("owl", type=Path, help="efo.owl")
    parser.add_argument("--output-dir", type=Path, default=OUTPUT_DIR, help=f"default {OUTPUT_DIR}")
    args = parser.parse_args()

    clinical_findings = {c for c, t in efo_types(args.owl).items() if t == CLINICAL_FINDING}
    parents, labels, definitions = read_owl(args.owl)
    children = defaultdict(set)
    for child, supers in parents.items():
        for superclass in supers:
            children[superclass].add(child)

    def under(iri):
        return {curie_of(i) for i in descendants(iri, children)} & clinical_findings

    branches = {curie_of(b): under(b) for b in children[MEASUREMENT_IRI]}
    branches = {b: members for b, members in branches.items() if members}
    efo_branches = {b for b in branches if b.startswith("EFO:")}
    branches_of = defaultdict(set)
    for branch, members in branches.items():
        for member in members:
            branches_of[member].add(branch)

    group_of, rows = {}, []
    for group, group_branches in PROPOSED_GROUPS.items():
        for branch in group_branches:
            members = branches.get(branch, set())
            taken = {m for m in members if m in group_of and group_of[m] != group}
            rows.append([group, branch, labels.get(iri_of(branch), ""), len(members), len(taken)])
            for member in members - taken:
                group_of[member] = group
    with open(args.output_dir / "branch_groups.csv", "w", newline="") as out:
        writer = csv.writer(out, lineterminator="\n")
        writer.writerow(["group", "branch", "branch_label", "classes", "classes_in_an_earlier_group"])
        writer.writerows(rows)

    ungrouped = sorted(clinical_findings - set(group_of), key=lambda c: (len(c), c))
    with open(args.output_dir / "ungrouped_classes.csv", "w", newline="") as out:
        writer = csv.writer(out, lineterminator="\n")
        writer.writerow(["class", "label", "definition", "branches"])
        for curie in ungrouped:
            iri = iri_of(curie)
            writer.writerow(
                [curie, labels.get(iri, ""), definitions.get(iri, ""),
                 "; ".join(f"{b} {labels.get(iri_of(b), '')}" for b in sorted(branches_of[curie]))]
            )  # fmt: skip

    print(f"EFO classes typed ClinicalFinding: {len(clinical_findings):,}")
    print(f"Branches with a ClinicalFinding class under them: {len(branches):,} ({len(efo_branches):,} of them EFO's)")
    sizes = Counter(min(len(m), 10) for m in branches.values())
    print(
        f"  holding one class: {sizes[1]:,}; 2 to 9: {sum(sizes[n] for n in range(2, 10)):,}; 10 or more: {sizes[10]:,}"
    )
    per_class = Counter(len(branches_of[c] & efo_branches) for c in clinical_findings)
    print(f"Classes by how many EFO branches they are under: {dict(sorted(per_class.items()))}")
    efo_members = set().union(*(branches[b] for b in efo_branches))
    for axis in CROSS_AXES:
        members = branches.get(axis, set())
        also = len(members & efo_members)
        print(f"{axis} {labels.get(iri_of(axis), '')!r}: {len(members):,} classes, {also:,} also under an EFO branch")
    print("Classes by proposed group (a class goes to the first group with a branch above it):")
    for group, count in Counter(group_of.values()).items():
        print(f"  {group}: {count:,}")
    print(f"  in no group: {len(ungrouped):,}, listed in ungrouped_classes.csv")


if __name__ == "__main__":
    main()
