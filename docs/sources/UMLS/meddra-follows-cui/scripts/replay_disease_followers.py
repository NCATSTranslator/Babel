"""Replay the disease cliques of a build's intermediate files with the UMLS_followers concord, and say what it adds.

Writes UMLS_followers from MRCONSO and MRSTY, as rule get_disease_umls_followers does, then runs
compute_cliques_for_impact_report() over the build's intermediate/disease/ concords and ids twice, without and with
it, and counts the CUIs that joined an HP term's clique (#1493) and the MedDRA codes that joined a CUI's (#1169).
Concords from an older build replay as that build had them, so this measures the followers, not other changes since.

    uv run python docs/sources/UMLS/meddra-follows-cui/scripts/replay_disease_followers.py \
        babel_downloads/UMLS/MRCONSO.RRF babel_downloads/UMLS/MRSTY.RRF babel_outputs/intermediate \
        data/meddra-follows-cui --show HP:0002527 HP:0000256
"""

import argparse
import os
from glob import glob

from src.createcompendia import diseasephenotype
from src.util import Text, get_repo_root


def compute(intermediate, followers):
    disease = os.path.join(intermediate, "disease")
    concords = sorted(
        c
        for c in glob(os.path.join(disease, "concords", "*"))
        if not os.path.basename(c).startswith("metadata-")
        and os.path.basename(c) != diseasephenotype.UMLS_FOLLOWERS_BASENAME
    )
    ids = sorted(glob(os.path.join(disease, "ids", "*")))
    mesh_ownership = os.path.join(intermediate, "umls", "mesh_ownership.tsv")
    dicts, _ = diseasephenotype.compute_cliques_for_impact_report(
        concords,
        ids,
        mesh_ownership=mesh_ownership if os.path.exists(mesh_ownership) else None,
        followers=followers,
    )
    return dicts


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("mrconso")
    parser.add_argument("mrsty")
    parser.add_argument("intermediate", help="a build's intermediate/ directory (disease/ and, if present, umls/)")
    parser.add_argument("outdir", help="where to write UMLS_followers")
    parser.add_argument("--show", nargs="*", default=[], help="CURIEs whose clique to print, before and after")
    args = parser.parse_args()

    os.makedirs(args.outdir, exist_ok=True)
    followers = os.path.join(args.outdir, diseasephenotype.UMLS_FOLLOWERS_BASENAME)
    diseasephenotype.build_disease_umls_followers(
        args.mrconso,
        args.mrsty,
        os.path.join(args.intermediate, "disease", "ids", "UMLS"),
        str(get_repo_root() / "input_data" / "badumls"),
        followers,
        os.path.join(args.outdir, f"metadata-{diseasephenotype.UMLS_FOLLOWERS_BASENAME}.yaml"),
    )
    before = compute(args.intermediate, None)
    after = compute(args.intermediate, followers)

    added = set(after) - set(before)
    by_prefix = {}
    for curie in added:
        by_prefix.setdefault(Text.get_prefix(curie), set()).add(curie)
    cuis = by_prefix.get("UMLS", set())
    hp_cliques = {id(after[cui]) for cui in cuis if any(m.startswith("HP:") for m in after[cui])}
    meddra = by_prefix.get("MEDDRA", set())
    meddra_with_new_cui = {code for code in meddra if after[code] & cuis}
    print(f"identifiers added to disease cliques: {len(added)}")
    print(f"  UMLS CUIs: {len(cuis)}, into {len(hp_cliques)} cliques holding an HP term")
    print(f"  MedDRA codes: {len(meddra)}, {len(meddra_with_new_cui)} of them following a CUI added here")
    print(f"  other prefixes: {sorted((p, len(c)) for p, c in by_prefix.items() if p not in ('UMLS', 'MEDDRA'))}")
    for curie in args.show:
        print(f"{curie}\tbefore: {sorted(before.get(curie, {curie}))}\n\tafter: {sorted(after.get(curie, {curie}))}")


if __name__ == "__main__":
    main()
