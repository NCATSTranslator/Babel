#!/usr/bin/env python
"""Replay the anatomy cliques over a build's intermediates and report what happens to PO in them.

Answers three questions the anatomy build's PO handling rests on, from the production code path
(``anatomy.compute_cliques_for_impact_report`` then ``anatomy.create_typed_sets``):

1. **What does putting PO in ``anatomy_unique_prefixes`` change?** The replay runs twice, with the
   ``config.yaml`` list as it is and with it minus PO. Every clique that holds two or more PO terms
   without the restriction is one that the restriction splits; ``multi_po_cliques.tsv`` lists them,
   and ``summary.tsv`` counts the CURIEs whose clique differs between the two runs.
2. **How many PO terms join a clique that already existed?** ``summary.tsv`` counts the PO CURIEs
   sharing a clique with another identifier, and those alone in one.
3. **Does any PO CURIE land in a clique whose type would drop it?** ``check_po_curies_are_kept()``
   fails the build for one; this lists every such CURIE (``po_curies_dropped.tsv``) instead of
   stopping at the first run's error.

Usage::

    uv run python docs/sources/PO/replay/scripts/replay_po_cliques.py \\
        path/to/intermediate docs/sources/PO/replay

The intermediate directory needs ``anatomy/ids/*`` and ``anatomy/concords/*`` for every entry of
``config.yaml``'s ``anatomy_ids`` and ``anatomy_concords``, ``anatomy/mesh_plant_structures.tsv``
(written by rule get_anatomy_po_label_relationships) and ``umls/mesh_ownership.tsv``. Files are read
in the order ``config.yaml`` lists them, as the build reads them.
"""

import argparse
import csv
import sys
from pathlib import Path

# Allow running this script directly from a checkout without installing the package.
sys.path.insert(0, str(Path(__file__).resolve().parents[5]))

from src.createcompendia import anatomy  # noqa: E402
from src.prefixes import PO  # noqa: E402
from src.util import get_config  # noqa: E402
from src.utils.curie_prefix import prefix_or_whole  # noqa: E402


def cliques(intermediate, unique_prefixes):
    """Return ``({curie: clique}, types)`` for the anatomy build over ``intermediate`` with ``unique_prefixes``."""
    config = get_config()
    anatomy_dir = intermediate / "anatomy"
    concords = [str(anatomy_dir / "concords" / name) for name in config["anatomy_concords"]]
    identifiers = [str(anatomy_dir / "ids" / name) for name in config["anatomy_ids"]]
    original = anatomy.unique_prefixes_from_config
    anatomy.unique_prefixes_from_config = lambda key: unique_prefixes
    try:
        dicts, types = anatomy.compute_cliques_for_impact_report(
            concords,
            identifiers,
            mesh_ownership=str(intermediate / "umls" / "mesh_ownership.tsv"),
            mesh_plant_structures=str(anatomy_dir / "mesh_plant_structures.tsv"),
        )
    finally:
        anatomy.unique_prefixes_from_config = original
    return {curie: frozenset(clique) for curie, clique in dicts.items()}, types


def po_members(clique):
    return sorted(curie for curie in clique if prefix_or_whole(curie) == PO)


def write_tsv(path, header, rows):
    with open(path, "w", newline="") as outf:
        writer = csv.writer(outf, delimiter="\t", lineterminator="\n")
        writer.writerow(header)
        writer.writerows(rows)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("intermediate", type=Path, help="a build's intermediate/ directory")
    parser.add_argument("outdir", type=Path)
    args = parser.parse_args()

    configured = list(get_config()["anatomy_unique_prefixes"])
    with_po = configured if PO in configured else [*configured, PO]
    without_po = [prefix for prefix in configured if prefix != PO]

    restricted, types = cliques(args.intermediate, with_po)
    unrestricted, _ = cliques(args.intermediate, without_po)

    multi_po = sorted({clique for clique in unrestricted.values() if len(po_members(clique)) > 1}, key=sorted)
    changed = sorted(curie for curie in unrestricted if unrestricted[curie] != restricted.get(curie))

    typed_sets = anatomy.create_typed_sets(set(restricted.values()), types)
    po_types = anatomy.biolink_types_registering(PO, typed_sets)
    dropped = sorted(
        (curie, biolink_type, " ".join(sorted(clique)))
        for biolink_type, typed in typed_sets.items()
        if biolink_type not in po_types
        for clique in typed
        for curie in po_members(clique)
    )
    po_cliques = {clique for clique in restricted.values() if po_members(clique)}
    joined = sum(len(po_members(clique)) for clique in po_cliques if len(clique) > 1)
    alone = sum(1 for clique in po_cliques if len(clique) == 1)
    po_by_type = {
        biolink_type: sum(len(po_members(clique)) for clique in typed) for biolink_type, typed in typed_sets.items()
    }

    args.outdir.mkdir(parents=True, exist_ok=True)
    write_tsv(
        args.outdir / "multi_po_cliques.tsv",
        ["po_curies", "clique"],
        [(" ".join(po_members(clique)), " ".join(sorted(clique))) for clique in multi_po],
    )
    write_tsv(args.outdir / "po_curies_dropped.tsv", ["po_curie", "clique_type", "clique"], dropped)
    summary = [
        ("unique prefixes, restricted run", " ".join(with_po)),
        ("unique prefixes, unrestricted run", " ".join(without_po)),
        ("cliques with two or more PO terms without the PO restriction", len(multi_po)),
        ("CURIEs whose clique differs between the two runs", len(changed)),
        ("PO CURIEs in a clique with another identifier", joined),
        ("PO CURIEs alone in their clique", alone),
        *((f"PO CURIEs in {biolink_type} cliques", n) for biolink_type, n in sorted(po_by_type.items()) if n),
        ("PO CURIEs whose clique type does not register PO", len(dropped)),
    ]
    write_tsv(args.outdir / "summary.tsv", ["measure", "value"], summary)
    for measure, value in summary:
        print(f"{measure}: {value}")  # noqa: T201


if __name__ == "__main__":
    main()
