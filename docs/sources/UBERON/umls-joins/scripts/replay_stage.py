"""Replay the anatomy compendia from a finished build's intermediates at one stage of the UBERON/UMLS joins.

The joins change the UBERON concord in two ways, keeping its SNOMED CT xrefs under a prefix the UMLS concord shares
(config.yaml: anatomy_xref_prefixes) and keeping its FMA xrefs (anatomy.UBERON_OBO_IGNORE_LIST). Removing those rows
from a finished build's concord and re-running anatomy.build_compendia() therefore gives the compendia the build
would have without them, from the same downloads and code, in minutes:

- ``--stage unjoined``: neither, which is the pipeline before the joins;
- ``--stage sctid``: the SNOMED rename alone;
- ``--stage joined``: both, i.e. the build itself.

Pass the bad-xrefs file the pipeline had before the joins as ``--badxrefs`` for ``unjoined``, since a few of the pairs
the joins added to it (the MeSH ones) change cliques without them too.

Usage (from the root of a checkout, after `uv run snakemake anatomy`):

    uv run python docs/sources/UBERON/umls-joins/scripts/replay_stage.py --stage sctid --out data/uberon-umls-joins/sctid

Writes <out>/concords/UBERON (the filtered concord) and <out>/compendia/, <out>/synonyms/ and <out>/metadata/.
"""

import argparse
from pathlib import Path

from src.createcompendia import anatomy
from src.model.intermediates import read_concords
from src.prefixes import FMA, SNOMEDCT, UBERON
from src.util import get_config

# The UBERON xref prefixes each stage leaves out.
STAGES = {"unjoined": (SNOMEDCT, FMA), "sctid": (FMA,), "joined": ()}


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--stage", required=True, choices=STAGES)
    parser.add_argument("--out", required=True, type=Path, help="Directory to write the replayed build into")
    parser.add_argument("--badxrefs", default=anatomy.ANATOMY_BAD_XREFS, help="Default: the current file")
    args = parser.parse_args()

    cfg = get_config()
    anat = Path(cfg["intermediate_directory"]) / "anatomy"
    left_out = tuple(f"{prefix}:" for prefix in STAGES[args.stage])
    filtered = args.out / "concords" / UBERON
    filtered.parent.mkdir(parents=True, exist_ok=True)
    with open(filtered, "w") as outf:
        for subject, predicate, target in read_concords(anat / "concords" / UBERON):
            if not target.startswith(left_out):
                outf.write(f"{subject}\t{predicate}\t{target}\n")

    # write_compendium() reads the output directory from config.yaml; point it at --out for this replay.
    cfg["output_directory"] = str(args.out)
    anatomy.build_compendia(
        [str(filtered if name == UBERON else anat / "concords" / name) for name in cfg["anatomy_concords"]],
        [str(anat / "concords" / f"metadata-{name}.yaml") for name in cfg["anatomy_concords"]],
        [str(anat / "ids" / name) for name in cfg["anatomy_ids"]],
        cfg["download_directory"] + "/icRDF.tsv",
        badxrefs=args.badxrefs,
        mesh_ownership=cfg["intermediate_directory"] + "/umls/mesh_ownership.tsv",
    )


if __name__ == "__main__":
    main()
