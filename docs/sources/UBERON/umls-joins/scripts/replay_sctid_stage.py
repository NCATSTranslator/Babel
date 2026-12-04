"""Replay the anatomy compendia from a finished build's intermediates with UBERON's FMA xrefs removed.

That is the "SNOMED rename only" stage of the UBERON/UMLS joins: keeping UBERON's FMA xrefs
(anatomy.UBERON_OBO_IGNORE_LIST) is the only other change to the UBERON concord, so dropping its FMA rows and
re-running anatomy.build_compendia() gives the compendia the SNOMED rename alone would produce. The clique
diffs clique-diff/main-vs-sctid and clique-diff/sctid-vs-branch compare against this output.

Usage (from the root of a checkout of this branch, after `uv run snakemake anatomy`):

    uv run python docs/sources/UBERON/umls-joins/scripts/replay_sctid_stage.py --out data/uberon-umls-joins/sctid

Writes <out>/concords/UBERON (the filtered concord) and <out>/compendia/, <out>/synonyms/ and <out>/metadata/.
"""

import argparse
from pathlib import Path

from src.createcompendia import anatomy
from src.model.intermediates import read_concords
from src.prefixes import FMA
from src.util import get_config


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--out", required=True, type=Path, help="Directory to write the replayed build into")
    args = parser.parse_args()

    cfg = get_config()
    anat = Path(cfg["intermediate_directory"]) / "anatomy"
    (args.out / "concords").mkdir(parents=True, exist_ok=True)
    concords = []
    for name in cfg["anatomy_concords"]:
        source = anat / "concords" / name
        if name == "UBERON":
            filtered = args.out / "concords" / "UBERON"
            with open(filtered, "w") as outf:
                for subject, predicate, target in read_concords(source):
                    if not target.startswith(f"{FMA}:"):
                        outf.write(f"{subject}\t{predicate}\t{target}\n")
            concords.append(str(filtered))
        else:
            concords.append(str(source))

    # write_compendium() reads the output directory from config.yaml; point it at --out for this replay.
    cfg["output_directory"] = str(args.out)
    anatomy.build_compendia(
        concords,
        [str(anat / "concords" / f"metadata-{name}.yaml") for name in cfg["anatomy_concords"]],
        [str(anat / "ids" / name) for name in cfg["anatomy_ids"]],
        cfg["download_directory"] + "/icRDF.tsv",
        mesh_ownership=cfg["intermediate_directory"] + "/umls/mesh_ownership.tsv",
    )


if __name__ == "__main__":
    main()
