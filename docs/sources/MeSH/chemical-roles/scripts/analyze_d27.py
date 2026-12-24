#!/usr/bin/env python
"""Characterize how MeSH D27 (Chemical Actions and Uses) splits between chemical role and the other pipelines.

Chemical role owns D27 but yields every descriptor that is also in a tree another pipeline owns
(src/datahandlers/mesh/tree_numbers.py, ``yield_shared``). This script recomputes that split independently,
straight from the tree numbers in mesh.nt and the other pipelines' trees in the registry, checks that it matches
the chemical role ids/MESH the pipeline wrote, and reports:

  1. how many D27 descriptors are roles versus also in another pipeline's tree, with samples of each, and
     which pipelines' trees the yielded ones are in;
  2. the SCRs mapped to D27 descriptors, which stay in chemicals because an SCR is a substance.

The UMLS side (which CUIs follow these descriptors) is decided by rule umls_mesh_ownership and logged there; it
needs a licensed UMLS download, so it is not repeated here.

Usage (from the repository root, after writing the ids file, e.g. with
``uv run snakemake --cores 1 babel_outputs/intermediate/chemical_role/ids/MESH``)::

    uv run python docs/sources/MeSH/chemical-roles/scripts/analyze_d27.py
    uv run rumdl fmt docs/sources/MeSH/chemical-roles

Writes README-generated.md and mesh_d27_descriptors.csv in this script's parent directory.
"""

import csv
import random
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

# Allow running this script directly from a checkout without installing the package.
sys.path.insert(0, str(Path(__file__).resolve().parents[5]))

from src.datahandlers.mesh.tree_numbers import MESH_PARTITION  # noqa: E402
from src.prefixes import MESH  # noqa: E402

OUT_DIR = Path(__file__).resolve().parents[1]
MESH_NT = Path("babel_downloads/MESH/mesh.nt")
ROLE_IDS = Path("babel_outputs/intermediate/chemical_role/ids/MESH")
ROLE_PIPELINE = "chemical_role"
SAMPLE_SIZE = 10

TRIPLE = re.compile(r"^<http://id\.nlm\.nih\.gov/mesh/([^>]+)> <([^>]+)> (.*) \.$")


def read_mesh_nt():
    """Stream mesh.nt for descriptor tree numbers, English labels and SCR mappings."""
    trees = defaultdict(set)
    labels = {}
    scr_mapped_to = defaultdict(set)
    with open(MESH_NT) as inf:
        for line in inf:
            m = TRIPLE.match(line.rstrip("\n"))
            if not m:
                continue
            subject, predicate, obj = m.groups()
            if predicate.endswith("vocab#treeNumber"):
                trees[f"{MESH}:{subject}"].add(obj.strip("<>").rsplit("/", 1)[1])
            elif predicate.endswith("rdf-schema#label") and obj.endswith("@en"):
                labels[f"{MESH}:{subject}"] = obj[1:-4]
            elif predicate.endswith("vocab#preferredMappedTo") or predicate.endswith("vocab#mappedTo"):
                # Qualified mappings look like D000117Q000031; the descriptor is the part before the Q.
                descriptor = obj.strip("<>").rsplit("/", 1)[1].split("Q")[0]
                scr_mapped_to[f"{MESH}:{subject}"].add(f"{MESH}:{descriptor}")
    return trees, labels, scr_mapped_to


def within(tree_number, tree):
    return tree_number == tree or tree_number.startswith(tree + ".")


def other_pipelines(tree_numbers):
    """The pipelines other than chemical role that own a tree any of ``tree_numbers`` lies in."""
    return sorted(
        {
            pipeline
            for pipeline, section in MESH_PARTITION.items()
            if pipeline != ROLE_PIPELINE
            for assignment in section.trees
            if any(within(t, assignment.tree) for t in tree_numbers)
        }
    )


def sample(rows):
    """A deterministic spread across the list rather than its head."""
    rows = sorted(rows)
    return sorted(random.Random(0).sample(rows, min(SAMPLE_SIZE, len(rows))))


def main():
    trees, labels, scr_mapped_to = read_mesh_nt()
    d27 = {d for d, ts in trees.items() if any(within(t, "D27") for t in ts)}
    yielded_to = {d: other_pipelines(trees[d]) for d in d27}
    # Descriptors chemical role is given by name: a role even if another pipeline's tree has it, or if it isn't in D27.
    named = {a.descriptor for a in MESH_PARTITION[ROLE_PIPELINE].descriptors}
    roles = {d for d in d27 if not yielded_to[d] or d in named}
    mixed = d27 - roles
    written = {line.split("\t")[0] for line in ROLE_IDS.read_text().splitlines() if line}
    if written != roles | named:
        raise RuntimeError(
            f"{ROLE_IDS} disagrees with the split recomputed from mesh.nt: "
            f"{len(written - roles - named)} only in the ids file, {len((roles | named) - written)} only recomputed"
        )

    with open(OUT_DIR / "mesh_d27_descriptors.csv", "w", newline="") as outf:
        writer = csv.writer(outf)
        writer.writerow(["mesh_id", "label", "role", "yielded_to", "tree_numbers"])
        for d in sorted(d27):
            writer.writerow([d, labels.get(d, ""), d in roles, " ".join(yielded_to[d]), " ".join(sorted(trees[d]))])

    d27_scrs = {c for c, ds in scr_mapped_to.items() if ds & d27}
    role_only_scrs = {c for c, ds in scr_mapped_to.items() if ds and ds <= roles}

    def fmt_descriptor(d):
        return f"- `{d}` {labels.get(d, '')} ({', '.join(sorted(trees[d]))})"

    lines = [
        "# MeSH D27 split (generated)",
        "",
        "Generated by `scripts/analyze_d27.py`; do not edit by hand. Samples are a seeded spread across each list.",
        "",
        "## Descriptors",
        "",
        f"- D27 descriptors: {len(d27)}",
        f"- Roles (in no other pipeline's tree), in ChemicalRole: {len(roles)}",
        f"- Also in another pipeline's tree, left to that pipeline: {len(mixed)}",
        "",
        "Pipelines the yielded descriptors stay with (a descriptor can be in several):",
        "",
        *[f"- {p}: {n}" for p, n in sorted(Counter(p for d in mixed for p in yielded_to[d]).items())],
        "",
        "Full list: `mesh_d27_descriptors.csv`.",
        "",
        "### Sample roles",
        "",
        *[fmt_descriptor(d) for d in sample(roles)],
        "",
        "### Sample descriptors also in another pipeline's tree",
        "",
        *[fmt_descriptor(d) for d in sample(mixed)],
        "",
        "## SCRs mapped to D27 descriptors",
        "",
        f"{len(d27_scrs)} SCRs map to a D27 descriptor; {len(role_only_scrs)} map only to role descriptors. "
        "They stay in chemicals: an SCR is a substance filed under its class, not the class itself.",
        "",
        *[f"- `{c}` {labels.get(c, '')} -> {', '.join(sorted(scr_mapped_to[c]))}" for c in sample(d27_scrs)],
        "",
    ]
    (OUT_DIR / "README-generated.md").write_text("\n".join(lines))


if __name__ == "__main__":
    main()
