#!/usr/bin/env python
"""Replay the disease cliques with the UMLS concord taking every OMIM term type, and with OMIM_CONCORD_TTYS; diff them.

umls.build_sets() concords a CUI to an OMIM code through MRCONSO's OMIM atoms. OMIM_CONCORD_TTYS restricts those
atoms to the preferred term (PT); before it, every term type counted, including the entry terms (ET, ETAL), acronyms
(ACR) and phenotype names (PHENO, PHENO_ET) UMLS files under other CUIs. This script regenerates the disease UMLS
concord both ways, with every other source on its default term types, gloms each with the other concords in
``<intermediate>/concords`` through the HP replay's cliques() (production compute_cliques_for_impact_report(), in
config.yaml's order), and writes, beside the README:

- ``splits.csv``: each clique the restriction splits, one row per piece, the largest ``kept``;
- ``merges.csv``: each clique the restriction lets form that did not before, one row per former clique;
- a summary on stdout: how many OMIM codes MRCONSO places on more than one CUI and by which term types, how many lose
  their UMLS link, and whether each join in JOINS_TO_CHECK survives.

The inputs are the HP replay's (docs/sources/HP/umls-term-types/scripts/assemble_inputs.py), so the "every term type"
side is that replay's HPO_CONCORD_TTYS side.

Usage:
    uv run python docs/sources/UMLS/omim-term-types/scripts/replay_omim_term_types.py \\
        --intermediate data/hp-replay/intermediate/disease --mrconso babel_downloads/UMLS/MRCONSO.RRF \\
        --labels babel_downloads/MONDO/labels babel_downloads/HP/labels babel_downloads/UMLS/labels \\
        > docs/sources/UMLS/omim-term-types/replay_omim_term_types.txt
"""

import argparse
import collections
import csv
import importlib.util
import tempfile
from pathlib import Path

from src.datahandlers import umls

OUTPUT_DIR = Path(__file__).resolve().parent.parent
HP_REPLAY = OUTPUT_DIR.parent.parent / "HP" / "umls-term-types" / "scripts" / "replay_hpo_term_types.py"
# Prefixes whose labels make a clique readable in the output; other members are counted but not listed.
SHOWN_PREFIXES = ("MONDO", "HP", "OMIM", "DOID", "UMLS")
# The joins #1446's README lists as coming through OMIM entry-term atoms: (CURIE, the clique's MONDO term).
JOINS_TO_CHECK = [
    ("HP:0011743", "MONDO:0015129"),  # "Adrenal gland agenesis" / "chronic primary adrenal insufficiency"
    ("HP:0010445", "MONDO:0007172"),  # "Primum atrial septal defect" / "atrial septal defect 1"
    ("UMLS:C3489396", "MONDO:0007794"),  # "Hypogonadism, Isolated Hypogonadotropic" / "hypogonadotropic hypogonadism 7"
]


def load_hp_replay():
    """Import the HP replay script, whose cliques(), pieces_in() and build_umls_concord() this replay shares."""
    spec = importlib.util.spec_from_file_location("replay_hpo_term_types", HP_REPLAY)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def omim_atoms_by_code(mrconso):
    """Map each OMIM code to {CUI: set of term types} over the English, unsuppressed atoms build_sets() reads."""
    atoms = collections.defaultdict(lambda: collections.defaultdict(set))
    with open(mrconso) as inf:
        for line in inf:
            if "|OMIM|" not in line or not umls.check_mrconso_line(line):
                continue
            x = line.split("|")
            if x[11] == "OMIM":
                atoms[x[13]][x[0]].add(x[12])
    return atoms


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument(
        "--intermediate", required=True, type=Path, help="the HP replay's intermediate/disease directory"
    )
    parser.add_argument("--mrconso", required=True)
    parser.add_argument("--labels", nargs="*", default=[], help="CURIE<TAB>label files for readable output")
    args = parser.parse_args()
    hp_replay = load_hp_replay()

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

    every_omim_atom = {source: ttys for source, ttys in umls.DEFAULT_ACCEPTABLE_TTYS.items() if source != "OMIM"}
    with tempfile.TemporaryDirectory() as tmp:
        states = {}
        for name, ttys in [("every term type", every_omim_atom), ("OMIM_CONCORD_TTYS", umls.DEFAULT_ACCEPTABLE_TTYS)]:
            concord = Path(tmp) / name.replace(" ", "_") / "UMLS"
            concord.parent.mkdir()
            hp_replay.build_umls_concord(args.intermediate, args.mrconso, ttys, concord)
            states[name] = hp_replay.cliques(args.intermediate, concord)
            print(
                f"{name}: {sum(1 for _ in open(concord))} UMLS concord rows, {len(set(states[name].values()))} cliques"
            )
    before, after = states["every term type"], states["OMIM_CONCORD_TTYS"]

    split = {c: hp_replay.pieces_in(after, c) for c in set(before.values())}
    split = {c: p for c, p in split.items() if len(p) > 1}
    merged = {c: hp_replay.pieces_in(before, c) for c in set(after.values())}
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
        else "holds a MONDO term"
        if any(m.startswith("MONDO:") for m in p)
        else "holds an HP term"
        if any(m.startswith("HP:") for m in p)
        else "holds an OMIM code"
        if any(m.startswith("OMIM:") for m in p)
        else "UMLS CUIs with other codes"
        for p in separated
    )
    print(f"Cliques split: {len(split)}, into {sum(len(p) for p in split.values())} pieces")
    print("Separated pieces: " + ", ".join(f"{v} {k}" for k, v in kinds.most_common()))
    print(f"Cliques formed that did not exist before: {len(merged)}")

    with open(args.intermediate / "ids" / "OMIM") as inf:
        disease_omim = {line.split("\t")[0].split(":")[1] for line in inf}
    with open(args.intermediate / "ids" / "UMLS") as inf:
        claimed = {line.split("\t")[0].split(":")[1] for line in inf}
    atoms = {code: cuis for code, cuis in omim_atoms_by_code(args.mrconso).items() if code in disease_omim}
    multi = {code: cuis for code, cuis in atoms.items() if len(cuis) > 1}
    extra_ttys = collections.Counter(t for cuis in multi.values() for ts in cuis.values() if "PT" not in ts for t in ts)
    lose = sum(
        1
        for cuis in atoms.values()
        if not any("PT" in ts and cui in claimed for cui, ts in cuis.items()) and any(cui in claimed for cui in cuis)
    )
    print(
        f"Disease OMIM codes in MRCONSO: {len(atoms)}; on more than one CUI: {len(multi)} "
        f"(term types on the extra CUIs: {dict(extra_ttys.most_common())})"
    )
    print(f"Disease OMIM codes whose PT CUI the pipeline doesn't claim but another of whose CUIs it does: {lose}")
    for curie, mondo in JOINS_TO_CHECK:
        shares = {name: state.get(curie, {curie}) == state.get(mondo, {mondo}) for name, state in states.items()}
        print(
            f"{curie} with {mondo}: " + ", ".join(f"{name}: {'joined' if j else 'apart'}" for name, j in shares.items())
        )


if __name__ == "__main__":
    main()
