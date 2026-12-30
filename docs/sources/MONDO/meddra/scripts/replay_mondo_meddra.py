"""Measure what the MONDO_MEDDRA concord does to the disease cliques, by replaying a build with and without it.

Replays the production disease clique building (``diseasephenotype.compute_cliques_for_impact_report``, the function
``build_compendium`` calls) over a build's ``intermediate/`` twice: once with every concord in
``config.yaml: disease_concords`` but ``MONDO_MEDDRA``, and once with it too. The intermediates are copied and
renormalized as ``docs/sources/MONDO/scripts/replay_bad_xref.py`` does, and the shipped bad-xrefs files apply to both
runs. With ``--mrconso`` and ``--mrsty``, the ``UMLS_followers`` concord is rebuilt with the production
``build_disease_umls_followers()`` and attached in both runs, as the build does; without them, the MedDRA codes that
follow an unclaimed CUI (#1169) are missing from both.

``--before-umls`` measures the order #1045 first proposed and Babel rejected: ``MONDO_MEDDRA`` glommed straight
after ``MONDO_GARD``, ahead of ``UMLS``, rather than where ``config.yaml`` lists it.

Writes to ``--out``:

* ``summary.json``: clique counts, and what happened to each MONDO_MEDDRA row (``outcome`` below).
* ``codes.tsv``: one row per MONDO_MEDDRA row, with the MedDRA code's clique before and after, by its MONDO
  (else HP, else first) member. ``outcome`` is ``joined`` (the code was in no clique before and is now in its
  MONDO term's), ``moved`` (it left another clique for its MONDO term's), ``unchanged`` (it was already in its MONDO
  term's clique), ``filtered`` (bad-xrefs or overuse filter), ``elsewhere`` (it ended up in another clique: MONDO
  being a unique prefix, glom() refused the merge) or ``subject not in build``.
* ``merges.tsv``: every clique of the second run that holds members of two or more cliques of the first, other than
  the MedDRA codes themselves: the existing cliques MONDO_MEDDRA joined, which are the rows to read. Members are
  listed by their clique in the first run.

Labels come from ``<downloads>/<PREFIX>/labels`` for the prefixes Babel ingests, and from UMLS's MDR atoms in
``--mrconso`` for MEDDRA. Usage::

    uv run python docs/sources/MONDO/meddra/scripts/replay_mondo_meddra.py path/to/intermediate \\
        --downloads babel_downloads --mrconso babel_downloads/UMLS/MRCONSO.RRF --mrsty babel_downloads/UMLS/MRSTY.RRF \\
        --out docs/sources/MONDO/meddra/replay
"""

import argparse
import collections
import csv
import importlib.util
import json
import sys
import tempfile
from pathlib import Path

from src.babel_utils import read_badxrefs, remove_overused_xrefs
from src.createcompendia import diseasephenotype
from src.model.intermediates import read_concord_pairs
from src.prefixes import HP, MEDDRA, MONDO, UMLS
from src.util import Text, get_config, get_repo_root

CONCORD = f"{MONDO}_{MEDDRA}"
LABEL_PREFIXES = (MONDO, HP, UMLS, "DOID", "EFO", "MESH", "NCIT", "ORDO", "GARD", "MP", "SNOMEDCT", "OMIM")


def _load_script(name, path):
    """Import a script under docs/ by path: docs/ is deliberately not a package."""
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


replay_bad_xref = _load_script(
    "replay_bad_xref", get_repo_root() / "docs" / "sources" / "MONDO" / "scripts" / "replay_bad_xref.py"
)
analyze = _load_script("analyze_meddra_xrefs", Path(__file__).with_name("analyze_meddra_xrefs.py"))


def run(concords, ids, mondoclose, badxrefs, mesh_ownership, followers):
    """Return the replayed {member: clique} map."""
    in_run = {p.name for p in concords}
    dicts, _ = diseasephenotype.compute_cliques_for_impact_report(
        [str(p) for p in concords],
        [str(p) for p in ids],
        mondoclose=str(mondoclose) if mondoclose else None,
        badxrefs={k: v for k, v in badxrefs.items() if k in in_run},
        mesh_ownership=mesh_ownership,
        followers=str(followers) if followers else None,
    )
    return dicts


def name_of(clique):
    """A clique's name: its MONDO member, else its HP member, else its first member, sorted."""
    if not clique:
        return ""
    members = sorted(clique)
    for prefix in (MONDO, HP):
        named = [m for m in members if Text.get_prefix_or_none(m) == prefix]
        if named:
            return named[0]
    return members[0]


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument(
        "intermediate", type=Path, help="a build's intermediate/ directory, with disease/concords/MONDO_MEDDRA"
    )
    parser.add_argument("--downloads", type=Path, required=True, help="babel_downloads/, for <PREFIX>/labels")
    parser.add_argument(
        "--mrconso", type=Path, required=True, help="UMLS MRCONSO.RRF: MedDRA labels, and UMLS_followers"
    )
    parser.add_argument("--mrsty", type=Path, help="UMLS MRSTY.RRF; with it, UMLS_followers is rebuilt and attached")
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--before-umls", action="store_true", help="glom MONDO_MEDDRA before UMLS, not in config order")
    args = parser.parse_args()

    disease_dir = args.intermediate / "disease"
    if not (disease_dir / "concords" / CONCORD).exists():
        parser.error(f"{disease_dir / 'concords' / CONCORD} is missing")
    ids = [p for name in get_config()["disease_ids"] if (p := disease_dir / "ids" / name).exists()]
    mesh_ownership = args.intermediate / "umls" / "mesh_ownership.tsv"
    mesh_ownership = mesh_ownership if mesh_ownership.exists() else None

    with tempfile.TemporaryDirectory() as tmp:
        workdir = Path(tmp)
        concords, mondoclose, renamed, dropped = replay_bad_xref.copy_concords(disease_dir, workdir, as_built=False)
        if args.before_umls:
            meddra = next(p for p in concords if p.name == CONCORD)
            concords.remove(meddra)
            concords.insert(next(i for i, p in enumerate(concords) if p.name == UMLS), meddra)
        followers = None
        if args.mrsty:
            followers = workdir / diseasephenotype.UMLS_FOLLOWERS_BASENAME
            diseasephenotype.build_disease_umls_followers(
                str(args.mrconso),
                str(args.mrsty),
                str(disease_dir / "ids" / UMLS),
                str(get_repo_root() / "input_data" / "badumls"),
                str(followers),
                str(workdir / "metadata-UMLS_followers.yaml"),
            )
        badxrefs = diseasephenotype.DEFAULT_BAD_XREFS
        meddra_path = next(p for p in concords if p.name == CONCORD)
        before = run([p for p in concords if p.name != CONCORD], ids, mondoclose, badxrefs, mesh_ownership, followers)
        after = run(concords, ids, mondoclose, badxrefs, mesh_ownership, followers)
        rows = list(read_concord_pairs(meddra_path))

    bad = read_badxrefs(badxrefs[CONCORD])
    unfiltered = [pair for pair in rows if pair not in bad]
    kept = set(remove_overused_xrefs(unfiltered, target_prefixes=diseasephenotype.OVERUSE_FILTERED_CONCORDS[CONCORD]))

    labels = {}
    for prefix in LABEL_PREFIXES:
        path = args.downloads / prefix / "labels"
        if path.exists():
            labels.update(analyze.read_labels(path))
    labels.update({curie: atom["label"] for curie, atom in analyze.read_mdr_atoms(args.mrconso).items()})

    args.out.mkdir(parents=True, exist_ok=True)
    outcomes = collections.Counter()
    with (args.out / "codes.tsv").open("w", newline="") as outf:
        writer = csv.writer(outf, delimiter="\t", lineterminator="\n")
        writer.writerow(["mondo", "mondo_label", "meddra", "meddra_label", "outcome", "clique_before", "clique_after"])
        for subject, code in rows:
            was, now = before.get(code), after.get(code)
            if subject not in after:
                outcome = "subject not in build"
            elif (subject, code) not in kept:
                outcome = "filtered"
            elif now is not after[subject]:
                outcome = "elsewhere"
            elif was is None:
                outcome = "joined"
            elif subject in was:
                outcome = "unchanged"
            else:
                outcome = "moved"
            outcomes[outcome] += 1
            writer.writerow(
                [subject, labels.get(subject, ""), code, labels.get(code, ""), outcome, name_of(was), name_of(now)]
            )

    # A clique of the second run that holds members of 2+ cliques of the first, not counting the MedDRA codes the new
    # concord carries: two existing cliques MONDO_MEDDRA joined.
    codes = {code for _, code in rows}
    after_cliques = {id(c): c for c in after.values()}.values()
    merges = []
    for clique in after_cliques:
        parts = {id(before[m]): before[m] for m in clique if m in before and m not in codes}
        if len(parts) > 1:
            merges.append(sorted(parts.values(), key=lambda part: (-len(part), name_of(part))))
    merges.sort(key=lambda parts: name_of(parts[0]))
    with (args.out / "merges.tsv").open("w", newline="") as outf:
        writer = csv.writer(outf, delimiter="\t", lineterminator="\n")
        writer.writerow(["merge", "clique_before", "clique_before_size", "curie", "label"])
        for number, parts in enumerate(merges, start=1):
            for part in parts:
                for curie in sorted(part):
                    writer.writerow([number, name_of(part), len(part), curie, labels.get(curie, "")])

    summary = {
        "concord_rows": len(rows),
        "rows_after_bad_xrefs": len(unfiltered),
        "rows_after_overuse_filter": len(kept),
        "outcomes": dict(sorted(outcomes.items())),
        "cliques_without_MONDO_MEDDRA": len({id(c) for c in before.values()}),
        "cliques_with_MONDO_MEDDRA": len({id(c) for c in after.values()}),
        "existing_cliques_joined": len(merges),
        "concord_order": [p.name for p in concords],
        "followers_attached": bool(args.mrsty),
        "concord_rows_renamed": renamed,
        "repeated_MONDO_rows_dropped": dropped,
    }
    with (args.out / "summary.json").open("w") as outf:
        json.dump(summary, outf, indent=2)
        outf.write("\n")
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
