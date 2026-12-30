#!/usr/bin/env python
"""Measure what one row of a disease bad-xrefs file, or a few rows together, do to a finished build's disease cliques.

Replays the production disease clique building (``diseasephenotype.compute_cliques_for_impact_report``,
the function ``build_compendium`` calls) over a build's ``intermediate/disease/`` twice: once with
the shipped bad-xrefs files, and once with the given row taken out of one of them. It writes every
clique that differs between the two runs, so a row that only splits the clique it was added for
shows exactly two cliques on one side and one on the other.

``--also`` names another row to take out in the same run, from the same file or another, for rows that only work
together: when each of several links would join two cliques on its own, taking out any one of them changes nothing.

Each member of a differing clique is written on its own row with its label, looked up in Node
Normalization (``--nodenorm``, dev by default) with conflation off, so the label is the identifier's
own rather than its clique's. The labels therefore come from whatever release that NodeNorm serves,
which need not be the build replayed. Babel has no labels for some prefixes (MEDDRA, SNOMEDCT and
medgen among them), and an identifier NodeNorm doesn't know has none either; those rows leave the
label blank. ``--no-labels`` skips the lookup. If the lookup fails, the TSV is still written, with
every label blank, before the script raises.

Four things make the replay an approximation of the next build rather than of the old one:

* Concord rows are read with each column stripped, since builds before ``read_concords()``
  became strict (e.g. 2026jul22's EFO concord) carry rows it now rejects.
* Unless ``--as-built`` is given, a CURIE whose prefix carries a release stamp
  (``SNOMEDCT_US_2025_09_01:78714004``) is renamed with today's ``norm()`` and that concord's
  ``config.yaml: disease_xref_prefixes`` map, as the next build's handlers will write it. Builds
  up to 2026jul22 wrote DOID's SNOMED xrefs stamped, so they joined nothing.
* MONDO's three concords (``DEDUPLICATED_CONCORDS``) keep only the first copy of each row, as
  ``diseasephenotype.write_mondo_concord()`` writes them. Builds made before #1466 wrote each row
  of a term under both MONDO roots twice, and the overuse filter dropped every mapping such a term
  had (#1054), so without this a replay of one of them shows about 260 terms losing mappings the
  next build keeps.
* Concords that ``config.yaml: disease_concords`` lists but the build lacks (2026jul22 has no
  ``MONDO_GARD`` or ``GARD_label``, and 2025dec11 no ``MP`` either) are skipped and named on stderr, and so is a missing
  ``umls/mesh_ownership.tsv``.

Usage::

    uv run python docs/sources/MONDO/scripts/replay_bad_xref.py path/to/intermediate \\
        MONDO MONDO:0003280 SNOMEDCT:61960001 \\
        --output docs/sources/MONDO/bad-xref-replays/MONDO_0003280-SNOMEDCT_61960001.2026jul22.tsv

where ``MONDO`` names the ``diseasephenotype.DEFAULT_BAD_XREFS`` file the row is in. Rows that only work together
are replayed as one, each further row after ``--also``::

    uv run python docs/sources/MONDO/scripts/replay_bad_xref.py path/to/intermediate \\
        MONDO MONDO:0007681 UMLS:C0302859 \\
        --also UMLS UMLS:C0302859 OMIM:138800 --also UMLS UMLS:C0302859 MESH:C562732 \\
        --output docs/sources/MONDO/bad-xref-replays/MONDO_0007681-UMLS_C0302859.2026-12-02-local.tsv

A build's ``intermediate/disease/`` and ``intermediate/umls/`` can be downloaded from
``https://stars.renci.org/var/babel/<build>/intermediate/``.

A replay committed to ``bad-xref-replays/`` is evidence for the pull request that adds the row: the
release built from the first build with the row deletes it, and the row's BabelTests say what it
does from then on (``docs/sources/MONDO/README.md``, "How long a replay stays, and what lasts instead").
"""

import argparse
import json
import re
import sys
import tempfile
import urllib.request
from pathlib import Path

# Allow running this script directly from a checkout without installing the package.
sys.path.insert(0, str(Path(__file__).resolve().parents[4]))

from src.babel_utils import VERSION_STAMPED_PREFIX, norm  # noqa: E402
from src.createcompendia import diseasephenotype  # noqa: E402
from src.prefixes import GARD, MEDDRA, MONDO  # noqa: E402
from src.util import Text, get_config  # noqa: E402

# The concords diseasephenotype.write_mondo_concord() writes, each row once. An older build's copies can repeat rows
# (#1054), which copy_concords() drops. Every other concord is copied with its repeats, as the next build writes them.
DEDUPLICATED_CONCORDS = {MONDO, diseasephenotype.MONDO_CLOSE_BASENAME, f"{MONDO}_{GARD}", f"{MONDO}_{MEDDRA}"}


def renormalize(curie, prefix_map):
    """Rename `curie` with `norm()` if its prefix carries a release stamp; leave every other CURIE alone."""
    prefix = Text.get_prefix_or_none(curie)
    if prefix_map is None or prefix is None or not VERSION_STAMPED_PREFIX.match(prefix):
        return curie
    return norm(curie, prefix_map)


def copy_concords(disease_dir, workdir, as_built):
    """Copy the build's disease concords into `workdir`, stripped and (unless `as_built`) renormalized.

    A concord in ``DEDUPLICATED_CONCORDS`` keeps only the first copy of each row, even with `as_built`: the repeats
    were a bug in writing the concord, not something a source changed.

    Returns ``(concord paths in disease_concords order, MONDO_close path, rows renamed, repeated rows dropped)``.
    """
    config = get_config()
    prefix_maps = config["disease_xref_prefixes"]
    paths, renamed, dropped = [], 0, 0
    for name in [*config["disease_concords"], diseasephenotype.MONDO_CLOSE_BASENAME]:
        source = disease_dir / "concords" / name
        if not source.exists():
            print(f"skipping {name}: not in this build", file=sys.stderr)
            continue
        prefix_map = None if as_built or name not in prefix_maps else diseasephenotype.get_xref_prefix_map(name)
        target = workdir / name
        seen = set() if name in DEDUPLICATED_CONCORDS else None
        with source.open() as inf, target.open("w") as outf:
            for line in inf:
                cols = [col.strip() for col in line.rstrip("\n").split("\t")]
                new = [renormalize(cols[0], prefix_map), cols[1], renormalize(cols[2], prefix_map)]
                renamed += new != cols
                if seen is not None:
                    if tuple(new) in seen:
                        dropped += 1
                        continue
                    seen.add(tuple(new))
                outf.write("\t".join(new) + "\n")
        paths.append(target)
    mondoclose = paths.pop() if paths[-1].name == diseasephenotype.MONDO_CLOSE_BASENAME else None
    return paths, mondoclose, renamed, dropped


DEV_NODENORM = "https://nodenormalization-sri.renci.org"

# CURIEs per get_normalized_nodes request. A row that restructures a hub clique can leave thousands
# of members differing, and one request carrying them all risks the 60-second timeout or the
# server's request-size limit; 500 keeps each request small without making many of them.
NODENORM_BATCH_SIZE = 500


def fetch_labels(curies, nodenorm, batch_size=NODENORM_BATCH_SIZE):
    """Map each of `curies` to its own label in `nodenorm`'s get_normalized_nodes, or "" if it has none.

    Sends the CURIEs in batches of `batch_size`, and sends nothing when `curies` is empty, because
    NodeNorm answers an empty ``curies`` list with HTTP 422 rather than an empty result.
    """
    curies = sorted(curies)
    results = {}
    for start in range(0, len(curies), batch_size):
        body = json.dumps(
            {"curies": curies[start : start + batch_size], "conflate": False, "drug_chemical_conflate": False}
        ).encode()
        request = urllib.request.Request(
            f"{nodenorm.rstrip('/')}/get_normalized_nodes", body, {"Content-Type": "application/json"}
        )
        with urllib.request.urlopen(request, timeout=60) as response:
            results.update(json.load(response))
    labels = {}
    for curie in curies:
        result = results.get(curie) or {}
        # NodeNorm may spell a prefix differently from the concords (medgen: for MEDGEN:).
        own = [e for e in result.get("equivalent_identifiers", []) if e["identifier"].lower() == curie.lower()]
        # A tab or line break in a label would shift the TSV's columns or split its row, so each run
        # of them becomes one space. Quoting the field (csv.writer) would keep the label whole, but
        # only for readers that unquote, and would wrap every label containing a double quote too.
        labels[curie] = re.sub(r"[\t\r\n]+", " ", own[0].get("label", "")) if own else ""
    return labels


def drop_rows(text, rows, path):
    """Return `text`, the contents of bad-xrefs file `path`, without each of `rows` (``[subject, object]`` lists).

    Raises if a row is not listed exactly once, since the replay would then measure some other set of rows.
    """
    lines = text.splitlines(keepends=True)
    for row in rows:
        if sum(line.split() == row for line in lines) != 1:
            raise ValueError(f"{path} does not list {' '.join(row)!r} exactly once")
    return "".join(line for line in lines if line.split() not in rows)


def cliques(concords, ids, mondoclose, badxrefs, mesh_ownership):
    dicts, _ = diseasephenotype.compute_cliques_for_impact_report(
        [str(p) for p in concords],
        [str(p) for p in ids],
        mondoclose=str(mondoclose) if mondoclose else None,
        badxrefs=badxrefs,
        mesh_ownership=mesh_ownership,
    )
    return {frozenset(c) for c in dicts.values()}


def write_tsv(output, runs, nodenorm):
    """Write each member of each differing clique in `runs` as one row, labelled from `nodenorm`.

    `nodenorm` of None leaves every label blank without a lookup. Returns the error a failed lookup
    raised, or None: the replays that produced `runs` take minutes, so a failed lookup still writes
    them, unlabelled, and leaves the caller to raise once the TSV is safe.
    """
    labels, lookup_error = {}, None
    if nodenorm is not None:
        members = {curie for _, differing in runs for clique in differing for curie in clique}
        try:
            labels = fetch_labels(members, nodenorm)
        # OSError covers URLError, HTTPError and timeouts; ValueError, a response that isn't JSON.
        except (OSError, ValueError) as error:
            lookup_error = error
    output.parent.mkdir(parents=True, exist_ok=True)
    with output.open("w") as outf:
        outf.write("run\tclique\tclique_size\tcurie\tlabel\n")
        for run, differing in runs:
            for number, clique in enumerate(differing, start=1):
                for curie in sorted(clique):
                    outf.write(f"{run}\t{number}\t{len(clique)}\t{curie}\t{labels.get(curie, '')}\n")
    return lookup_error


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("intermediate", type=Path, help="a build's intermediate/ directory")
    parser.add_argument("badxrefs_file", choices=sorted(diseasephenotype.DEFAULT_BAD_XREFS))
    parser.add_argument("subject")
    parser.add_argument("object")
    parser.add_argument(
        "--also",
        nargs=3,
        action="append",
        default=[],
        metavar=("BADXREFS_FILE", "SUBJECT", "OBJECT"),
        help="another row to take out in the same run (repeatable)",
    )
    parser.add_argument("--output", type=Path, required=True, help="TSV of the cliques that differ")
    parser.add_argument("--as-built", action="store_true", help="don't rename release-stamped prefixes")
    parser.add_argument(
        "--nodenorm", default=DEV_NODENORM, help=f"NodeNorm to label members from (default {DEV_NODENORM})"
    )
    parser.add_argument("--no-labels", action="store_true", help="leave the label column blank, without a lookup")
    args = parser.parse_args()

    disease_dir = args.intermediate / "disease"
    rows_by_file = {}
    for badxrefs_file, subject, obj in [(args.badxrefs_file, args.subject, args.object), *args.also]:
        if badxrefs_file not in diseasephenotype.DEFAULT_BAD_XREFS:
            parser.error(f"--also: {badxrefs_file!r} is not one of {sorted(diseasephenotype.DEFAULT_BAD_XREFS)}")
        rows_by_file.setdefault(badxrefs_file, []).append([subject, obj])
    shipped = {name: Path(diseasephenotype.DEFAULT_BAD_XREFS[name]) for name in rows_by_file}
    without_text = {
        name: drop_rows(shipped[name].read_text(), rows, shipped[name]) for name, rows in rows_by_file.items()
    }
    ids = [p for name in get_config()["disease_ids"] if (p := disease_dir / "ids" / name).exists()]
    mesh_ownership = args.intermediate / "umls" / "mesh_ownership.tsv"
    if not mesh_ownership.exists():
        print("no umls/mesh_ownership.tsv in this build: skipping nothing as owned elsewhere", file=sys.stderr)
        mesh_ownership = None

    with tempfile.TemporaryDirectory() as tmp:
        workdir = Path(tmp)
        concords, mondoclose, renamed, dropped = copy_concords(disease_dir, workdir, args.as_built)
        without_rows = {}
        for name, text in without_text.items():
            without_rows[name] = workdir / f"badxrefs_{name}_without_rows.txt"
            without_rows[name].write_text(text)
        # A concord the build lacks takes its bad-xrefs file with it: the production function raises on a file that
        # matches no concord, since in a build that means a misspelled key.
        in_build = {concord.name for concord in concords}
        badxrefs = {name: path for name, path in diseasephenotype.DEFAULT_BAD_XREFS.items() if name in in_build}
        before_badxrefs = {**badxrefs, **{name: str(path) for name, path in without_rows.items()}}
        before = cliques(concords, ids, mondoclose, before_badxrefs, mesh_ownership)
        after = cliques(concords, ids, mondoclose, badxrefs, mesh_ownership)

    runs = [("without_row", sorted(before - after, key=sorted)), ("with_row", sorted(after - before, key=sorted))]
    lookup_error = write_tsv(args.output, runs, None if args.no_labels else args.nodenorm)
    print(f"concord rows renamed: {renamed}")
    print(f"repeated MONDO concord rows dropped: {dropped}")
    print(f"cliques without the row: {len(before):,}")
    print(f"cliques with the row:    {len(after):,}")
    print(args.output.read_text(), end="")
    if lookup_error is not None:
        raise RuntimeError(
            f"label lookup in {args.nodenorm} failed, so every label in {args.output} is blank; the "
            "clique differences in it are complete"
        ) from lookup_error


if __name__ == "__main__":
    main()
