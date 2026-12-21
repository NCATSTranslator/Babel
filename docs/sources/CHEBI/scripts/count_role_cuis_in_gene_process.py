"""Count the UMLS CUIs chemical role owns outright that gene's or process's ids/UMLS also selects.

Gene and process write no ids/MESH and never apply MeSH ownership, so they keep every CUI their semantic types
select. A CUI chemical role owns outright (chemical_role.write_umls_ids()) that either of them also selects would be in
two compendia, and umls.write_mesh_ownership() raises if one does. This script says whether a UMLS release has any,
before a build finds out. It also lists the protein-typed CUIs chemical role takes because each is a descriptor's main
heading, so that a new release's can be read against chemical_role.PROTEIN_CLASS_CUIS.

It runs the pipelines' own writers rather than restating their rules (docs/sources/AGENTS.md):
chemical_role.write_mesh_ids() and write_umls_ids(), gene.write_umls_ids() and processactivitypathway.write_umls_ids().

Inputs are a UMLS download (MRCONSO.RRF, MRSTY.RRF and the labels file rule download_umls writes) and the MeSH
registry rule get_mesh_registry writes. chemical_role.write_mesh_ids() reads babel_downloads/MESH/mesh.nt, so run
it from a checkout whose babel_downloads/ has MeSH. About a minute:

    uv run python docs/sources/CHEBI/scripts/count_role_cuis_in_gene_process.py \\
        --umls-dir babel_downloads/UMLS --mesh-registry babel_downloads/MESH/registry.tsv \\
        --output-dir data/chebi-role-unownable

With UMLS 2026AA and MeSH 2026 (2026-12-21): chemical role 895 CUIs (8 protein-typed), gene 47,236, process
60,204, and none shared.
"""

import argparse
import os

from src.createcompendia import chemical_role, gene
from src.createcompendia import processactivitypathway as pap
from src.datahandlers import umls


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--umls-dir", required=True, help="Directory with MRCONSO.RRF, MRSTY.RRF and labels")
    parser.add_argument("--mesh-registry", required=True, help="rule get_mesh_registry's registry.tsv")
    parser.add_argument("--output-dir", required=True, help="Where to write the ids files the counts come from")
    args = parser.parse_args()

    os.makedirs(args.output_dir, exist_ok=True)
    mrconso = os.path.join(args.umls_dir, "MRCONSO.RRF")
    mrsty = os.path.join(args.umls_dir, "MRSTY.RRF")

    def out(name):
        return os.path.join(args.output_dir, name)

    chemical_role.write_mesh_ids(out("chemical_role_MESH"), args.mesh_registry)
    chemical_role.write_umls_ids(mrconso, mrsty, out("chemical_role_MESH"), out("chemical_role_UMLS"))
    gene.write_umls_ids(mrconso, mrsty, out("gene_UMLS"))
    pap.write_umls_ids(mrsty, out("process_UMLS"), umls_labels=os.path.join(args.umls_dir, "labels"))

    role = umls.read_umls_ids(out("chemical_role_UMLS"))
    print(f"chemical role: {len(role):,} CUIs owned outright")
    with open(mrsty) as inf:
        rows = (line.split("|") for line in inf)
        protein_typed = {x[0] for x in rows if x[2] in chemical_role.UMLS_PROTEIN_TREES and f"UMLS:{x[0]}" in role}
    print(f"  of which protein-typed main headings: {len(protein_typed)} {sorted(protein_typed)}")
    for name in ["gene", "process"]:
        selected = umls.read_umls_ids(out(f"{name}_UMLS"))
        shared = sorted(role & selected)
        print(f"{name}: {len(selected):,} CUIs, {len(shared):,} also owned by chemical role {shared[:20]}")


if __name__ == "__main__":
    main()
