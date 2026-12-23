#!/usr/bin/env python
"""Replay the disease cliques with the UMLS concord taking every HPO term type, and with HPO_CONCORD_TTYS; diff them.

umls.build_sets() concords a CUI to an HP term through MRCONSO's HPO atoms. HPO_CONCORD_TTYS restricts those atoms to
the preferred term (PT); before it, every term type counted, including the synonym (SY) and entry-term (ET) atoms UMLS
files under other CUIs. This script regenerates the disease UMLS concord both ways from ``--mrconso`` and
``<intermediate>/ids/UMLS``, gloms each with every other concord in ``<intermediate>/concords`` through the production
compute_cliques_for_impact_report(), and writes, beside the README:

- ``splits.csv``: each clique the restriction splits, one row per piece. The piece holding the most identifiers is
  ``kept``; the others are what the restriction separates from it.
- ``merges.csv``: each clique the restriction lets form that did not before, one row per former clique. Removing an
  HP term's extra CUIs can lift the HP unique-prefix conflict that had kept it out of its MONDO twin's clique.
- a summary on stdout, including how many HP codes MRCONSO places on more than one CUI, and by which term types.

Only the UMLS concord differs between the two runs, so every difference is the restriction's.

Two inputs are used if ``--intermediate`` has them, and named on stderr if not, because the build uses both:
``concords/UMLS_followers`` (the unclaimed CUIs and MedDRA codes attached after every other concord), and
``../umls/mesh_ownership.tsv`` (the CUIs another pipeline owns, whose pairs are skipped). A disease build has both; the
committed results come from inputs that had neither.

Usage, over a disease build made with the checkout's code and the UMLS release in config.yaml:
    uv run python docs/sources/HP/umls-term-types/scripts/replay_hpo_term_types.py \\
        --intermediate babel_outputs/intermediate/disease --mrconso babel_downloads/UMLS/MRCONSO.RRF \\
        --labels babel_downloads/MONDO/labels babel_downloads/HP/labels babel_downloads/UMLS/labels \\
        > docs/sources/HP/umls-term-types/replay_hpo_term_types.txt
"""

import argparse
import collections
import csv
import sys
import tempfile
from pathlib import Path

from src.createcompendia import diseasephenotype
from src.datahandlers import umls
from src.prefixes import HP, MEDDRA, MESH, NCIT, OMIM, SNOMEDCT
from src.util import get_config

OUTPUT_DIR = Path(__file__).resolve().parent.parent
# The SAB -> prefix map build_disease_umls_relationships() passes to build_sets().
DISEASE_UMLS_SOURCES = {"SNOMEDCT_US": SNOMEDCT, "MSH": MESH, "NCI": NCIT, "HPO": HP, "MDR": MEDDRA, "OMIM": OMIM}
# Prefixes whose labels make a clique readable in the output; other members are counted but not listed.
SHOWN_PREFIXES = ("MONDO", "HP", "MP", "DOID", "UMLS")


def hpo_atoms_by_code(mrconso):
    """Map each HPO code to {CUI: set of term types} over the English, unsuppressed atoms build_sets() reads."""
    atoms = collections.defaultdict(lambda: collections.defaultdict(set))
    with open(mrconso) as inf:
        for line in inf:
            if not umls.check_mrconso_line(line):
                continue
            x = line.split("|")
            if x[11] == "HPO":
                atoms[x[13]][x[0]].add(x[12])
    return atoms


def cliques(intermediate, umls_concord):
    """Glom the concords in ``intermediate``, with ``umls_concord`` in place of its own UMLS concord.

    Concords and ids files go in config.yaml's order, as the build passes them: concord order decides which HP term a
    clique keeps when two compete under disease_unique_prefixes. A concord the directory lacks is skipped, and named on
    stderr. MONDO_close and UMLS_followers are added so compute_cliques_for_impact_report() can pick them out by name.
    """
    config = get_config()
    concords = []
    for name in [
        *config["disease_concords"],
        diseasephenotype.MONDO_CLOSE_BASENAME,
        diseasephenotype.UMLS_FOLLOWERS_BASENAME,
    ]:
        if name == "UMLS":
            concords.append(str(umls_concord))
        elif (intermediate / "concords" / name).is_file():
            concords.append(str(intermediate / "concords" / name))
        else:
            print(f"skipping {name}: not in {intermediate}/concords", file=sys.stderr)
    mesh_ownership = intermediate.parent / "umls" / "mesh_ownership.tsv"
    if not mesh_ownership.is_file():
        print(f"replaying without MeSH ownership: no {mesh_ownership}", file=sys.stderr)
    # An older build's ids files may not match config's names (Orphanet before ORDO); keep them, after the rest.
    names = [n for n in config["disease_ids"] if (intermediate / "ids" / n).is_file()]
    names += sorted(p.name for p in (intermediate / "ids").iterdir() if p.is_file() and p.name not in names)
    ids = [str(intermediate / "ids" / n) for n in names]
    present = {Path(c).name for c in concords}
    badxrefs = {name: path for name, path in diseasephenotype.DEFAULT_BAD_XREFS.items() if name in present}
    dicts, _ = diseasephenotype.compute_cliques_for_impact_report(
        concords, ids, badxrefs=badxrefs, mesh_ownership=str(mesh_ownership) if mesh_ownership.is_file() else None
    )
    return {curie: frozenset(clique) for curie, clique in dicts.items()}


def build_umls_concord(intermediate, mrconso, acceptable_ttys, out):
    """Write the disease UMLS concord build_disease_umls_relationships() would, with these term types, to ``out``."""
    acceptable = {}
    for prefix, name in [(OMIM, "OMIM"), (NCIT, "NCIT")]:
        with open(intermediate / "ids" / name) as inf:
            acceptable[prefix] = {line.split()[0] for line in inf}
    umls.build_sets(
        mrconso,
        str(intermediate / "ids" / "UMLS"),
        str(out),
        DISEASE_UMLS_SOURCES,
        acceptable_identifiers=acceptable,
        acceptable_ttys=acceptable_ttys,
    )


def pieces_in(state, clique):
    """The parts ``state`` divides ``clique``'s members into."""
    return {state.get(curie, frozenset([curie])) & clique for curie in clique}


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--intermediate", required=True, type=Path, help="a build's intermediate/disease directory")
    parser.add_argument("--mrconso", required=True)
    parser.add_argument("--labels", nargs="*", default=[], help="CURIE<TAB>label files for readable output")
    args = parser.parse_args()

    labels = {}
    for path in args.labels:
        with open(path) as inf:
            for line in inf:
                curie, _, label = line.rstrip("\n").partition("\t")
                labels.setdefault(curie, label)

    def show(members):
        shown = sorted(
            (m for m in members if m.split(":")[0] in SHOWN_PREFIXES),
            key=lambda m: (SHOWN_PREFIXES.index(m.split(":")[0]), m),
        )
        return "; ".join(f"{m} {labels.get(m, '')}".strip() for m in shown)

    ids_umls = args.intermediate / "ids" / "UMLS"
    every_hpo_atom = {source: ttys for source, ttys in umls.DEFAULT_ACCEPTABLE_TTYS.items() if source != "HPO"}

    with tempfile.TemporaryDirectory() as tmp:
        states = {}
        for name, ttys in [("every term type", every_hpo_atom), ("HPO_CONCORD_TTYS", umls.DEFAULT_ACCEPTABLE_TTYS)]:
            concord = Path(tmp) / name.replace(" ", "_") / "UMLS"
            concord.parent.mkdir()
            build_umls_concord(args.intermediate, args.mrconso, ttys, concord)
            states[name] = cliques(args.intermediate, concord)
            print(
                f"{name}: {sum(1 for _ in open(concord))} UMLS concord rows, {len(set(states[name].values()))} cliques"
            )
    before, after = states["every term type"], states["HPO_CONCORD_TTYS"]

    split = {c: pieces_in(after, c) for c in set(before.values())}
    split = {c: p for c, p in split.items() if len(p) > 1}
    merged = {c: pieces_in(before, c) for c in set(after.values())}
    merged = {c: p for c, p in merged.items() if len(p) > 1}

    with open(OUTPUT_DIR / "splits.csv", "w", newline="") as outf:
        writer = csv.writer(outf)
        writer.writerow(["clique", "clique_size", "piece", "piece_size", "members"])
        for n, (clique, parts) in enumerate(sorted(split.items(), key=lambda kv: (-len(kv[0]), min(kv[0]))), start=1):
            for i, part in enumerate(sorted(parts, key=lambda p: (-len(p), min(p)))):
                writer.writerow([n, len(clique), "kept" if i == 0 else "separated", len(part), show(part)])
    with open(OUTPUT_DIR / "merges.csv", "w", newline="") as outf:
        writer = csv.writer(outf)
        writer.writerow(["clique", "clique_size", "former_clique_size", "members"])
        for n, (clique, parts) in enumerate(sorted(merged.items(), key=lambda kv: (-len(kv[0]), min(kv[0]))), start=1):
            for part in sorted(parts, key=lambda p: (-len(p), min(p))):
                writer.writerow([n, len(clique), len(part), show(part)])

    separated = [p for parts in split.values() for p in sorted(parts, key=lambda p: (-len(p), min(p)))[1:]]
    kinds = collections.Counter(
        "a lone UMLS CUI"
        if {m.split(":")[0] for m in p} == {"UMLS"} and len(p) == 1
        else "holds an HP term"
        if any(m.startswith("HP:") for m in p)
        else "holds a MONDO term"
        if any(m.startswith("MONDO:") for m in p)
        else "UMLS CUIs with their codes"
        for p in separated
    )
    print(f"Cliques split: {len(split)}, into {sum(len(p) for p in split.values())} pieces")
    print("Separated pieces: " + ", ".join(f"{v} {k}" for k, v in kinds.most_common()))
    print(f"Cliques formed that did not exist before: {len(merged)}")

    atoms = hpo_atoms_by_code(args.mrconso)
    multi = {code: cuis for code, cuis in atoms.items() if len(cuis) > 1}
    extra_ttys = collections.Counter(t for cuis in multi.values() for ts in cuis.values() if "PT" not in ts for t in ts)
    with open(ids_umls) as inf:
        claimed = {line.split("\t")[0].split(":")[1] for line in inf}
    lose = sum(
        1
        for cuis in atoms.values()
        if not any("PT" in ts and cui in claimed for cui, ts in cuis.items()) and any(cui in claimed for cui in cuis)
    )
    print(
        f"HP codes in MRCONSO: {len(atoms)}; on more than one CUI: {len(multi)} "
        f"(term types on the extra CUIs: {dict(extra_ttys.most_common())})"
    )
    print(
        f"HP codes whose PT CUI the pipeline doesn't claim but another of whose CUIs it does (they lose their link): {lose}"
    )


if __name__ == "__main__":
    main()
