#!/usr/bin/env python
"""Replay the disease cliques with the UMLS concord taking every SNOMED CT term type, and with SNOMEDCT_CONCORD_TTYS.

umls.build_sets() concords a CUI to a SNOMED CT concept through MRCONSO's SNOMEDCT_US atoms. SNOMEDCT_CONCORD_TTYS
restricts those atoms to the preferred term (PT) and fully specified name (FN); before it, every term type counted,
including the synonym (SY, SYGB) atoms UMLS files under other CUIs. This script regenerates the disease UMLS concord
both ways from ``--mrconso`` and ``<intermediate>/ids/UMLS``, gloms each with every other concord in
``<intermediate>/concords`` through the production compute_cliques_for_impact_report(), and writes, beside the README:

- ``splits.csv``: each clique the restriction splits, one row per piece. The piece holding the most identifiers is
  ``kept``; the others are what the restriction separates from it.
- ``merges.csv``: each clique the restriction lets form that did not before, one row per former clique.
- a summary on stdout: how many SNOMED CT codes MRCONSO places on more than one CUI and by which term types, whether
  {PT} alone gives a different concord from {PT, FN}, and how many codes lose their only link.

Every term type of every other source is as DEFAULT_ACCEPTABLE_TTYS has it in both runs, so every difference is the
SNOMED CT restriction's.

Usage:
    uv run python docs/sources/UMLS/snomed-term-types/scripts/replay_snomed_term_types.py \\
        --intermediate babel_outputs/intermediate/disease --mrconso babel_downloads/UMLS/MRCONSO.RRF \\
        --labels babel_downloads/{MONDO,HP,SNOMEDCT,UMLS}/labels \\
        > docs/sources/UMLS/snomed-term-types/replay_snomed_term_types.txt
"""

import argparse
import collections
import csv
import tempfile
from pathlib import Path

from src.createcompendia import diseasephenotype
from src.datahandlers import umls
from src.prefixes import HP, MEDDRA, MESH, NCIT, OMIM, SNOMEDCT

OUTPUT_DIR = Path(__file__).resolve().parent.parent
# The SAB -> prefix map build_disease_umls_relationships() passes to build_sets().
DISEASE_UMLS_SOURCES = {"SNOMEDCT_US": SNOMEDCT, "MSH": MESH, "NCI": NCIT, "HPO": HP, "MDR": MEDDRA, "OMIM": OMIM}
# Prefixes whose labels make a clique readable in the output; other members are counted but not listed.
SHOWN_PREFIXES = ("MONDO", "HP", "DOID", "UMLS", "SNOMEDCT")


def snomed_atoms_by_code(mrconso):
    """Map each SNOMED CT code to {CUI: set of term types} over the English, unsuppressed atoms build_sets() reads."""
    atoms = collections.defaultdict(lambda: collections.defaultdict(set))
    with open(mrconso) as inf:
        for line in inf:
            if "|SNOMEDCT_US|" not in line or not umls.check_mrconso_line(line):
                continue
            x = line.split("|")
            if x[11] == "SNOMEDCT_US":
                atoms[x[13]][x[0]].add(x[12])
    return atoms


def cliques(intermediate, umls_concord):
    """Glom every concord in ``intermediate`` except its own UMLS concord, with ``umls_concord`` in its place."""
    concords = [
        str(p)
        for p in sorted((intermediate / "concords").iterdir())
        if p.is_file() and not p.name.startswith("metadata") and p.name != "UMLS"
    ]
    concords.append(str(umls_concord))
    ids = [str(p) for p in sorted((intermediate / "ids").iterdir()) if p.is_file()]
    present = {Path(c).name for c in concords}
    badxrefs = {name: path for name, path in diseasephenotype.DEFAULT_BAD_XREFS.items() if name in present}
    dicts, _ = diseasephenotype.compute_cliques_for_impact_report(concords, ids, badxrefs=badxrefs)
    return {curie: frozenset(clique) for curie, clique in dicts.items()}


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
    acceptable = {}
    for prefix, name in [(OMIM, "OMIM"), (NCIT, "NCIT")]:
        with open(args.intermediate / "ids" / name) as inf:
            acceptable[prefix] = {line.split()[0] for line in inf}
    every_snomed_atom = {s: t for s, t in umls.DEFAULT_ACCEPTABLE_TTYS.items() if s != "SNOMEDCT_US"}
    pt_only = {**umls.DEFAULT_ACCEPTABLE_TTYS, "SNOMEDCT_US": frozenset({"PT"})}

    with tempfile.TemporaryDirectory() as tmp:
        concords = {}
        for name, ttys in [
            ("every term type", every_snomed_atom),
            ("SNOMEDCT_CONCORD_TTYS", umls.DEFAULT_ACCEPTABLE_TTYS),
            ("PT only", pt_only),
        ]:
            concord = Path(tmp) / name.replace(" ", "_") / "UMLS"
            concord.parent.mkdir()
            umls.build_sets(
                args.mrconso,
                str(ids_umls),
                str(concord),
                DISEASE_UMLS_SOURCES,
                acceptable_identifiers=acceptable,
                acceptable_ttys=ttys,
            )
            concords[name] = concord
        # build_sets() writes rows in MRCONSO order, so compare the rows, not the files.
        same = set(open(concords["SNOMEDCT_CONCORD_TTYS"])) == set(open(concords["PT only"]))
        states = {}
        for name in ("every term type", "SNOMEDCT_CONCORD_TTYS"):
            states[name] = cliques(args.intermediate, concords[name])
            rows = sum(1 for _ in open(concords[name]))
            print(f"{name}: {rows} UMLS concord rows, {len(set(states[name].values()))} cliques")
        print(f"PT only gives the same UMLS concord as SNOMEDCT_CONCORD_TTYS: {same}")
    before, after = states["every term type"], states["SNOMEDCT_CONCORD_TTYS"]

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

    def kind(piece):
        prefixes = {m.split(":")[0] for m in piece}
        for prefix in ("MONDO", "HP", "DOID"):
            if prefix in prefixes:
                return f"holds a {prefix} term"
        return "a lone UMLS CUI" if prefixes == {"UMLS"} else "UMLS CUIs with their codes"

    kinds = collections.Counter(kind(p) for p in separated)
    print(f"Cliques split: {len(split)}, into {sum(len(p) for p in split.values())} pieces")
    print("Separated pieces: " + ", ".join(f"{v} {k}" for k, v in kinds.most_common()))
    print(f"Cliques formed that did not exist before: {len(merged)}")

    atoms = snomed_atoms_by_code(args.mrconso)
    multi = {code: cuis for code, cuis in atoms.items() if len(cuis) > 1}
    pt_cuis = collections.Counter(sum("PT" in ts for ts in cuis.values()) for cuis in atoms.values())
    pt_fn_apart = sum(
        1
        for cuis in atoms.values()
        if {c for c, ts in cuis.items() if "PT" in ts} != {c for c, ts in cuis.items() if "FN" in ts}
    )
    extra_ttys = collections.Counter(t for cuis in multi.values() for ts in cuis.values() if "PT" not in ts for t in ts)
    with open(ids_umls) as inf:
        claimed = {line.split("\t")[0].split(":")[1] for line in inf}
    in_scope = {code: cuis for code, cuis in multi.items() if sum(cui in claimed for cui in cuis) > 1}
    lose = sum(
        1
        for cuis in atoms.values()
        if not any("PT" in ts and cui in claimed for cui, ts in cuis.items()) and any(cui in claimed for cui in cuis)
    )
    print(
        f"SNOMED CT codes in MRCONSO: {len(atoms)}; by number of CUIs carrying their PT: {dict(sorted(pt_cuis.items()))}; "
        f"codes whose PT and FN are on different CUIs: {pt_fn_apart}"
    )
    print(
        f"SNOMED CT codes on more than one CUI: {len(multi)} "
        f"(term types on the extra CUIs: {dict(extra_ttys.most_common())}); "
        f"on more than one CUI the disease pipeline claims: {len(in_scope)}"
    )
    print(
        "SNOMED CT codes whose PT CUI the pipeline doesn't claim but another of whose CUIs it does "
        f"(they lose their link): {lose}"
    )


if __name__ == "__main__":
    main()
