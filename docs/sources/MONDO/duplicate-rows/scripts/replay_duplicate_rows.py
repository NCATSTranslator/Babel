#!/usr/bin/env python
"""Measure what writing each row of MONDO's exactMatch concord once does to the disease cliques (#1054).

Builds before ``diseasephenotype.write_mondo_concord()`` wrote a MONDO term under both ``MONDO_ROOTS`` twice, and
``remove_overused_xrefs()``, which counts rows, then dropped every mapping it had. This replays the production clique
building (``compute_cliques_for_impact_report()``) over such a build's disease intermediates twice, with
``concords/MONDO`` as built and with its repeated rows removed, and prints the counts. It raises if the concord has no
repeated rows, as a later build's won't.

``--output`` gets one row for each group of identifiers that moved together: the clique they were in, the one they are
in now, both cliques' Biolink types, and the identifiers with their labels. A clique is named by its MONDO identifier,
or else by the first of ``NAMING_PREFIXES`` it has. A MONDO term that was alone and joined an existing clique shows up
as that clique's members moving to it.

Usage, over the disease intermediates ``docs/sources/EFO/pmid-xrefs/scripts/assemble_current_inputs.py`` writes (so that
only this change differs from today's code) and the ``babel_downloads`` they came from, for labels::

    uv run python docs/sources/MONDO/duplicate-rows/scripts/replay_duplicate_rows.py <intermediate> <downloads> \\
        --output docs/sources/MONDO/duplicate-rows/moved.tsv > docs/sources/MONDO/duplicate-rows/summary.txt
"""

import argparse
import contextlib
import shutil
import sys
import tempfile
from collections import Counter, defaultdict
from pathlib import Path

from src.createcompendia import diseasephenotype
from src.prefixes import MONDO
from src.util import Text, get_config

# Which member names a clique in the output, in this order. MONDO leads nearly every disease clique.
NAMING_PREFIXES = ["MONDO", "HP", "DOID", "ORDO", "OMIM", "EFO", "UMLS", "NCIT", "MESH", "MEDDRA", "SNOMEDCT"]


def replay(intermediate, mondo_concord):
    """Return ``{CURIE: (clique, Biolink type)}`` for the build's files, reading MONDO's concord from `mondo_concord`."""
    config = get_config()
    disease = intermediate / "disease"
    names = [*config["disease_concords"], diseasephenotype.MONDO_CLOSE_BASENAME]
    ownership = intermediate / "umls" / "mesh_ownership.tsv"
    with contextlib.redirect_stdout(sys.stderr):  # glom() prints its progress, which would land in the summary.
        dicts, types = diseasephenotype.compute_cliques_for_impact_report(
            [str(mondo_concord if name == MONDO else disease / "concords" / name) for name in names],
            [str(disease / "ids" / name) for name in config["disease_ids"]],
            badxrefs=diseasephenotype.DEFAULT_BAD_XREFS,
            mesh_ownership=str(ownership) if ownership.exists() else None,
        )
    cliques = {}
    for members in {id(m): m for m in dicts.values()}.values():
        clique = frozenset(members)
        biolink_type = diseasephenotype.classify_disease_clique(
            clique, types, diseasephenotype.clinical_finding_prefixes()
        )
        cliques.update(dict.fromkeys(clique, (clique, biolink_type)))
    return cliques


def read_labels(downloads, curies):
    labels = {}
    for prefix in {curie.split(":", 1)[0] for curie in curies}:
        path = downloads / prefix / "labels"
        if path.exists():
            with path.open() as inf:
                for line in inf:
                    curie, _, label = line.rstrip("\n").partition("\t")
                    if curie in curies:
                        labels[curie] = label
    return labels


def name_of(clique):
    def rank(curie):
        prefix = Text.get_prefix_or_none(curie)
        return (NAMING_PREFIXES.index(prefix) if prefix in NAMING_PREFIXES else len(NAMING_PREFIXES), curie)

    return min(clique, key=rank)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("intermediate", type=Path)
    parser.add_argument("downloads", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()

    as_built = args.intermediate / "disease" / "concords" / MONDO
    rows = as_built.read_text().splitlines(keepends=True)
    repeated = {row for row, count in Counter(rows).items() if count > 1}
    if not repeated:
        raise ValueError(f"{as_built} has no repeated rows, so there is nothing to measure")
    terms = {row.split("\t")[0] for row in repeated}

    with tempfile.TemporaryDirectory() as tmp:
        # A copy, not the original: the bad-xrefs files are matched to concords by file name.
        before = replay(args.intermediate, shutil.copy(as_built, Path(tmp) / MONDO))
        (Path(tmp) / MONDO).write_text("".join(dict.fromkeys(rows)))
        after = replay(args.intermediate, Path(tmp) / MONDO)

    groups = defaultdict(list)
    for curie, (clique, biolink_type) in after.items():
        if curie in before and before[curie][0] != clique and name_of(before[curie][0]) != name_of(clique):
            groups[(name_of(before[curie][0]), before[curie][1], name_of(clique), biolink_type)].append(curie)
    labels = read_labels(args.downloads, {c for k, v in groups.items() for c in (k[0], k[2], *v)})
    with args.output.open("w") as outf:
        outf.write("from\tfrom_label\tfrom_type\tto\tto_label\tto_type\tmoved\tidentifiers\n")
        for (old, old_type, new, new_type), curies in sorted(groups.items(), key=lambda item: (item[0][2], item[0][0])):
            members = "; ".join(f"{c} {labels.get(c, '')}".strip() for c in sorted(curies))
            fields = [old, labels.get(old, ""), old_type, new, labels.get(new, ""), new_type, len(curies), members]
            outf.write("\t".join(str(field or "") for field in fields) + "\n")

    cliques_before, cliques_after = {c for c, _ in before.values()}, {c for c, _ in after.values()}
    retyped = [c for c in after if c in before and before[c][1] != after[c][1]]
    print("MONDO concord rows, and distinct rows", len(rows), len(set(rows)), sep="\t")
    print("MONDO terms with repeated rows", len(terms), sep="\t")
    print("  alone in their clique before", sum(len(before[t][0]) == 1 for t in terms), sep="\t")
    print("  alone in their clique after", sum(len(after[t][0]) == 1 for t in terms), sep="\t")
    print("  with members they did not have before", sum(not after[t][0] <= before[t][0] for t in terms), sep="\t")
    print("cliques before, and after", len(cliques_before), len(cliques_after), sep="\t")
    print("identifiers whose Biolink type changes", len(retyped), sep="\t")
    for (old, new), count in sorted(Counter((before[c][1], after[c][1]) for c in retyped).items(), key=str):
        print(f"  {old} to {new}", count, sep="\t")


if __name__ == "__main__":
    main()
