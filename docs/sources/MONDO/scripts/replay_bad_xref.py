#!/usr/bin/env python
"""Measure what one row of a disease bad-xrefs file does to a finished build's disease cliques.

Replays the production disease clique building (``diseasephenotype.compute_cliques_for_impact_report``,
the function ``build_compendium`` calls) over a build's ``intermediate/disease/`` twice: once with
the shipped bad-xrefs files, and once with the given row taken out of one of them. It writes every
clique that differs between the two runs, so a row that only splits the clique it was added for
shows exactly two cliques on one side and one on the other.

Three things make the replay an approximation of the next build rather than of the old one:

* Concord rows are read with each column stripped, since builds before ``read_concords()``
  became strict (e.g. 2026jul22's EFO concord) carry rows it now rejects.
* Unless ``--as-built`` is given, a CURIE whose prefix carries a release stamp
  (``SNOMEDCT_US_2025_09_01:78714004``) is renamed with today's ``norm()`` and that concord's
  ``config.yaml: disease_xref_prefixes`` map, as the next build's handlers will write it. Builds
  up to 2026jul22 wrote DOID's SNOMED xrefs stamped, so they joined nothing.
* Concords that ``config.yaml: disease_concords`` lists but the build lacks (2026jul22 has no
  ``MONDO_GARD`` or ``GARD_label``) are skipped and named on stderr, and so is a missing
  ``umls/mesh_ownership.tsv``.

Usage::

    uv run python docs/sources/MONDO/scripts/replay_bad_xref.py path/to/intermediate \\
        MONDO MONDO:0003280 SNOMEDCT:61960001 \\
        --output docs/sources/MONDO/bad-xref-replays/MONDO_0003280-SNOMEDCT_61960001.2026jul22.tsv

where ``MONDO`` names the ``diseasephenotype.DEFAULT_BAD_XREFS`` file the row is in. A build's
``intermediate/disease/`` and ``intermediate/umls/`` can be downloaded from
``https://stars.renci.org/var/babel_outputs/<build>/intermediate/``.
"""

import argparse
import sys
import tempfile
from pathlib import Path

# Allow running this script directly from a checkout without installing the package.
sys.path.insert(0, str(Path(__file__).resolve().parents[4]))

from src.babel_utils import VERSION_STAMPED_PREFIX, norm  # noqa: E402
from src.createcompendia import diseasephenotype  # noqa: E402
from src.util import Text, get_config  # noqa: E402


def renormalize(curie, prefix_map):
    """Rename `curie` with `norm()` if its prefix carries a release stamp; leave every other CURIE alone."""
    prefix = Text.get_prefix_or_none(curie)
    if prefix_map is None or prefix is None or not VERSION_STAMPED_PREFIX.match(prefix):
        return curie
    return norm(curie, prefix_map)


def copy_concords(disease_dir, workdir, as_built):
    """Copy the build's disease concords into `workdir`, stripped and (unless `as_built`) renormalized.

    Returns ``(concord paths in disease_concords order, MONDO_close path, rows renamed)``.
    """
    config = get_config()
    prefix_maps = config["disease_xref_prefixes"]
    paths, renamed = [], 0
    for name in [*config["disease_concords"], diseasephenotype.MONDO_CLOSE_BASENAME]:
        source = disease_dir / "concords" / name
        if not source.exists():
            print(f"skipping {name}: not in this build", file=sys.stderr)
            continue
        prefix_map = None if as_built or name not in prefix_maps else diseasephenotype.get_xref_prefix_map(name)
        target = workdir / name
        with source.open() as inf, target.open("w") as outf:
            for line in inf:
                cols = [col.strip() for col in line.rstrip("\n").split("\t")]
                new = [renormalize(cols[0], prefix_map), cols[1], renormalize(cols[2], prefix_map)]
                renamed += new != cols
                outf.write("\t".join(new) + "\n")
        paths.append(target)
    mondoclose = paths.pop() if paths[-1].name == diseasephenotype.MONDO_CLOSE_BASENAME else None
    return paths, mondoclose, renamed


def cliques(concords, ids, mondoclose, badxrefs, mesh_ownership):
    dicts, _ = diseasephenotype.compute_cliques_for_impact_report(
        [str(p) for p in concords],
        [str(p) for p in ids],
        mondoclose=str(mondoclose) if mondoclose else None,
        badxrefs=badxrefs,
        mesh_ownership=mesh_ownership,
    )
    return {frozenset(c) for c in dicts.values()}


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("intermediate", type=Path, help="a build's intermediate/ directory")
    parser.add_argument("badxrefs_file", choices=sorted(diseasephenotype.DEFAULT_BAD_XREFS))
    parser.add_argument("subject")
    parser.add_argument("object")
    parser.add_argument("--output", type=Path, required=True, help="TSV of the cliques that differ")
    parser.add_argument("--as-built", action="store_true", help="don't rename release-stamped prefixes")
    args = parser.parse_args()

    disease_dir = args.intermediate / "disease"
    shipped = Path(diseasephenotype.DEFAULT_BAD_XREFS[args.badxrefs_file])
    row = [args.subject, args.object]
    lines = shipped.read_text().splitlines(keepends=True)
    if sum(line.split() == row for line in lines) != 1:
        raise ValueError(f"{shipped} does not list {' '.join(row)!r} exactly once")
    ids = [p for name in get_config()["disease_ids"] if (p := disease_dir / "ids" / name).exists()]
    mesh_ownership = args.intermediate / "umls" / "mesh_ownership.tsv"
    if not mesh_ownership.exists():
        print("no umls/mesh_ownership.tsv in this build: skipping nothing as owned elsewhere", file=sys.stderr)
        mesh_ownership = None

    with tempfile.TemporaryDirectory() as tmp:
        workdir = Path(tmp)
        concords, mondoclose, renamed = copy_concords(disease_dir, workdir, args.as_built)
        without_row = workdir / "badxrefs_without_row.txt"
        without_row.write_text("".join(line for line in lines if line.split() != row))
        badxrefs = dict(diseasephenotype.DEFAULT_BAD_XREFS)
        before = cliques(concords, ids, mondoclose, {**badxrefs, args.badxrefs_file: str(without_row)}, mesh_ownership)
        after = cliques(concords, ids, mondoclose, badxrefs, mesh_ownership)

    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open("w") as outf:
        outf.write("run\tclique_size\tmembers\n")
        for label, differing in (("without_row", before - after), ("with_row", after - before)):
            for clique in sorted(differing, key=sorted):
                outf.write(f"{label}\t{len(clique)}\t{' '.join(sorted(clique))}\n")
    print(f"concord rows renamed: {renamed}")
    print(f"cliques without the row: {len(before):,}")
    print(f"cliques with the row:    {len(after):,}")
    print(args.output.read_text(), end="")


if __name__ == "__main__":
    main()
