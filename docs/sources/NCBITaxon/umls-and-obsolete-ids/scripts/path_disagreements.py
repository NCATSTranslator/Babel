"""List UMLS CUIs whose direct NCBITaxon link disagrees with the one reached through MeSH, and how each was settled.

A UMLS taxon CUI can reach NCBITaxon two ways: directly (an NCBI atom on the CUI, in the UMLS concord), or
through its MeSH heading (UMLS -> MESH in the UMLS concord, then MESH -> NCBITaxon from the MeSH registry
in the NCBI_MESH concord). When the two disagree, glom() can't keep both, because NCBITaxon, MESH and UMLS
are all unique prefixes, and would choose by concord row order. update_obsolete_ncbitaxon_ids() settles each
one instead (step 3 of resolve_obsolete_ncbitaxon_ids()). This script finds the disagreements in the raw
concords, between current NCBITaxon IDs, and looks up where the CUI and its MeSH heading ended up in the
final concords. It writes:

- path-disagreements.md: the count, how many were settled each way, and a sample.
- path-disagreements.csv: every disagreeing CUI.

Usage (from the repository root, after building the taxon concords):

    PYTHONPATH=. uv run python docs/sources/NCBITaxon/umls-and-obsolete-ids/scripts/path_disagreements.py \\
        INTERMEDIATE/taxon/raw_concords INTERMEDIATE/taxon/concords babel_downloads \\
        docs/sources/NCBITaxon/umls-and-obsolete-ids
"""

import csv
import random
import sys
import textwrap
from collections import Counter, defaultdict
from pathlib import Path

from src.datahandlers.ncbitaxon import read_obsolete_taxa, read_taxon_names
from src.prefixes import MESH, NCBITAXON, UMLS

SAMPLE_SIZE = 12


def read_concord(path):
    links = defaultdict(set)
    with open(path) as inf:
        for line in inf:
            subject, _, obj = line.rstrip("\n").split("\t")
            links[subject].add(obj)
    return links


def clique_taxa(concords_dir):
    """Map each CURIE in the concords to the NCBITaxon IDs that following every row would put with it."""
    parent = {}

    def find(curie):
        parent.setdefault(curie, curie)
        while parent[curie] != curie:
            parent[curie] = parent[parent[curie]]
            curie = parent[curie]
        return curie

    for name in ["UMLS", "NCBI_MESH"]:
        with open(Path(concords_dir) / name) as inf:
            for line in inf:
                subject, _, obj = line.rstrip("\n").split("\t")
                parent[find(subject)] = find(obj)
    taxa = defaultdict(set)
    for curie in list(parent):
        if curie.startswith(f"{NCBITAXON}:"):
            taxa[find(curie)].add(curie)
    return {curie: taxa[find(curie)] for curie in parent}


def outcome(cui_taxa, mesh_taxa, direct, via_mesh):
    """Describe how a disagreement was settled, from where the CUI and its MeSH heading(s) ended up."""
    if len(cui_taxa) > 1 or len(mesh_taxa) > 1:
        return "unsettled: left to glom()"
    if cui_taxa and cui_taxa == mesh_taxa:
        return "both with the CUI's taxon" if cui_taxa <= direct else "both with the MeSH heading's taxon"
    if cui_taxa <= direct and mesh_taxa <= via_mesh and cui_taxa and mesh_taxa:
        return "each with its own taxon; the row between them dropped"
    return (
        "other: "
        + ("CUI with a taxon" if cui_taxa else "CUI with none")
        + (", MeSH with a taxon" if mesh_taxa else ", MeSH with none")
    )


def main(raw_dir, final_dir, downloads_dir, outdir):
    outdir = Path(outdir)
    downloads_dir = Path(downloads_dir)
    taxdump = downloads_dir / "NCBITaxon" / "taxdump.tar"
    merged, deleted = read_obsolete_taxa(taxdump)
    mesh_to_ncbi = read_concord(Path(raw_dir) / "NCBI_MESH")
    umls_links = read_concord(Path(raw_dir) / "UMLS")

    def current(taxa):
        return {t for t in taxa if t.startswith(f"{NCBITAXON}:") and t not in merged and t not in deleted}

    rows = []
    with_both = 0
    for cui, targets in sorted(umls_links.items()):
        direct = current(targets)
        meshes = sorted(t for t in targets if t.startswith(f"{MESH}:"))
        via_mesh = current(n for m in meshes for n in mesh_to_ncbi.get(m, ()))
        if not direct or not via_mesh:
            continue
        with_both += 1
        if not direct & via_mesh:
            rows.append({"cui": cui, "direct": direct, "mesh": meshes, "via_mesh": via_mesh})

    final = clique_taxa(final_dir)
    for r in rows:
        r["cui_after"] = final.get(r["cui"], set())
        r["mesh_after"] = set().union(*(final.get(m, set()) for m in r["mesh"]))
        r["outcome"] = outcome(r["cui_after"], r["mesh_after"], r["direct"], r["via_mesh"])

    taxa = {t for r in rows for key in ["direct", "via_mesh", "cui_after", "mesh_after"] for t in r[key]}
    taxon_names = read_taxon_names(taxdump, taxa)
    labels = {
        t: next((n for n, classes in names.items() if "scientific name" in classes), "")
        for t, names in taxon_names.items()
    }
    needed = {c for r in rows for c in [r["cui"], *r["mesh"]]}
    for prefix in [MESH, UMLS]:
        with open(downloads_dir / prefix / "labels") as inf:
            for line in inf:
                curie, label = line.rstrip("\n").split("\t")[:2]
                if curie in needed:
                    labels[curie] = label

    def show(curies):
        return "; ".join(f"{c} {labels.get(c, '')}" for c in sorted(curies)) or "(none)"

    columns = ["cui", "direct", "mesh", "via_mesh", "cui_after", "mesh_after"]
    with open(outdir / "path-disagreements.csv", "w", newline="") as outf:
        writer = csv.writer(outf)
        writer.writerow(
            ["cui", "direct_ncbitaxon", "mesh", "ncbitaxon_via_mesh", "cui_ncbitaxon_after", "mesh_ncbitaxon_after"]
            + ["outcome"]
        )
        for r in rows:
            writer.writerow([show([r[c]]) if c == "cui" else show(r[c]) for c in columns] + [r["outcome"]])

    outcomes = Counter(r["outcome"] for r in rows)
    lines = [
        "# UMLS CUIs whose direct and MeSH paths to NCBITaxon disagree",
        "",
        textwrap.fill(
            f"{len(rows):,} of the {with_both:,} UMLS CUIs that reach a current NCBITaxon both directly and "
            "through MeSH in the raw taxon concords reach a different one each way (all of them are in "
            "`path-disagreements.csv`). Where the CUI and its MeSH heading ended up in the final concords:",
            width=100,
        ),
        "",
        "| outcome | CUIs |",
        "|---|---|",
    ]
    lines += [f"| {o} | {n:,} |" for o, n in sorted(outcomes.items(), key=lambda x: (-x[1], x[0]))]
    lines += [
        "",
        f"A random sample of {min(SAMPLE_SIZE, len(rows))}:",
        "",
        "| CUI | direct NCBITaxon | MeSH | NCBITaxon via MeSH | CUI's NCBITaxon after | MeSH's NCBITaxon after |",
        "|---|---|---|---|---|---|",
    ]
    random.seed(0)
    for r in sorted(random.sample(rows, min(SAMPLE_SIZE, len(rows))), key=lambda r: r["cui"]):
        lines.append(
            f"| {r['cui']} {labels.get(r['cui'], '')} | "
            + " | ".join(show(r[c]) for c in ["direct", "mesh", "via_mesh", "cui_after", "mesh_after"])
            + " |"
        )
    (outdir / "path-disagreements.md").write_text("\n".join(lines) + "\n")


if __name__ == "__main__":
    main(*sys.argv[1:5])
