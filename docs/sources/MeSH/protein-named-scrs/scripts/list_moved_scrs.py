#!/usr/bin/env python
"""List the SCR_Chemical records that the protein-name rule moves from chemicals to protein.

Protein takes every SCR_Chemical that MeSH names as a protein ("<gene> protein, <organism>",
mesh.MESH_PROTEIN_SCR_NAME), as well as those mapped to a descriptor in one of its trees. This
script lists the records the name rule moves: protein-named SCRs that the tree rule alone would
have left in chemicals, because none of their mapped descriptors is in a protein tree. It uses the
production predicates (Mesh.get_scr_terms_named_as_proteins(), get_scr_terms_mapped_to_trees() and
the registry's protein trees), so it can't drift from the pipeline. Records with an NCBI Taxon
registry number are left out, since they go to taxon whatever their name.

Usage::

    uv run python docs/sources/MeSH/protein-named-scrs/scripts/list_moved_scrs.py \\
        babel_downloads/MESH/mesh.nt babel_downloads/MESH/registry.tsv babel_downloads/MESH/labels \\
        docs/sources/MeSH/protein-named-scrs/moved_scrs.tsv

It loads mesh.nt (about 15 seconds and 2 GB of memory).
"""

import argparse
import collections
import csv
import sys
from pathlib import Path

# Allow running this script directly from a checkout without installing the package.
sys.path.insert(0, str(Path(__file__).resolve().parents[5]))

from src.datahandlers.mesh import Mesh, get_mesh_id_from_iri, read_mesh_ids_with_ncbitaxon  # noqa: E402
from src.datahandlers.mesh.tree_numbers import MESH_PARTITION  # noqa: E402


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("mesh_nt", type=Path)
    parser.add_argument("registry", type=Path)
    parser.add_argument("labels", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()

    mesh = Mesh(str(args.mesh_nt))
    protein_trees = [a.tree for a in MESH_PARTITION["protein"].trees]
    named = mesh.get_scr_terms_named_as_proteins(["SCR_Chemical"])
    by_tree = mesh.get_scr_terms_mapped_to_trees(protein_trees)
    taxon = read_mesh_ids_with_ncbitaxon(str(args.registry))
    moved = sorted(named - by_tree - taxon)

    mapped = collections.defaultdict(set)
    query = """PREFIX meshv: <http://id.nlm.nih.gov/mesh/vocab#>
        SELECT ?scr ?tn WHERE {
          ?scr a meshv:SCR_Chemical .
          VALUES ?p { meshv:mappedTo meshv:preferredMappedTo }
          ?scr ?p ?desc . ?desc meshv:treeNumber ?tnode .
          BIND(STRAFTER(STR(?tnode), "http://id.nlm.nih.gov/mesh/") AS ?tn)
        }"""
    for row in mesh.m.query(query):
        mapped[f"MESH:{get_mesh_id_from_iri(row['scr'])}"].add(row["tn"].value)
    with open(args.labels) as inf:
        labels = dict(line.rstrip("\n").split("\t", 1) for line in inf if "\t" in line)

    args.output.parent.mkdir(parents=True, exist_ok=True)
    with open(args.output, "w", newline="") as outf:
        writer = csv.writer(outf, delimiter="\t", lineterminator="\n")
        writer.writerow(["curie", "label", "mapped_top_trees", "mapped_trees"])
        for curie in moved:
            trees = sorted(mapped.get(curie, ()))
            writer.writerow([curie, labels.get(curie, ""), " ".join(sorted({t[:3] for t in trees})), " ".join(trees)])

    tops = collections.Counter(" ".join(sorted({t[:3] for t in mapped.get(c, ())})) or "(none)" for c in moved)
    print(f"protein-named SCR_Chemical records: {len(named)}")
    print(f"  of which already protein's by tree: {len(named & by_tree)}")
    print(f"  of which taxon's by registry number: {len(named & taxon)}")
    print(f"moved from chemicals to protein by the name rule: {len(moved)}")
    for top, n in tops.most_common(10):
        print(f"  {n:5d}  mapped to {top}")


if __name__ == "__main__":
    main()
