#!/usr/bin/env python
"""Report, for a finished build, which bad-xref rows any concord row still matches.

Streams a build's concords through ``BadXrefRows``, the tracker the compendium rules use, for every
pipeline in ``OVERRIDE_REPORT_PIPELINES``, and writes the rows in the ``reports/manual_overrides.tsv``
format. Only the matching is replayed, not ``glom()``: a row's status depends only on whether some
concord writes its pair. This is how to get that report for a build made before the compendium
rules wrote it.

Each pipeline matches the way its build does:

* disease: each ``diseasephenotype.DEFAULT_BAD_XREFS`` file against the concord it is keyed to,
  directionally, and the HP and UMLS files against ``UMLS_followers`` too, in either direction;
* anatomy: ``anatomy.ANATOMY_BAD_XREFS`` against every ``config.yaml: anatomy_concords`` file;
* chemicals: ``chemicals.CHEMICAL_BAD_XREFS`` against every ``chemical_concords`` file;
* process: the in-code ``processactivitypathway.BAD_CONCORDS`` against every ``process_concords``
  file;

the last three in either direction. A concord the build lacks is named on stderr, and every row
matched against it is left out of the report: a disease file whose concord is missing, or a whole
anatomy, chemicals or process list if any of its pipeline's concords is. Reported anyway, such a row
would read ``unmatched`` -- removable -- when its match may be in the concord that wasn't read, which
is the likely case when replaying over a partial download or a single pipeline's ``intermediate/``.

``UMLS_followers`` is the exception. Builds up to 2026jul22 never wrote it, so without it the HP and
UMLS rows are still reported, with a note on stderr: for a later build, get the file and run this again
before removing any of them.

Usage::

    uv run python docs/manual-overrides/bad-xref-matches/scripts/replay_bad_xref_matches.py \\
        path/to/intermediate docs/manual-overrides/bad-xref-matches/2026jul22.tsv

Point it at a complete build's ``intermediate/``: over a partial copy it reports only the lists
whose concords are all there.
"""

import argparse
import sys
from pathlib import Path

# Allow running this script directly from a checkout without installing the package.
sys.path.insert(0, str(Path(__file__).resolve().parents[4]))

from src.createcompendia import anatomy, chemicals, diseasephenotype, processactivitypathway  # noqa: E402
from src.prefixes import HP, UMLS  # noqa: E402
from src.util import get_config  # noqa: E402
from src.utils.manual_overrides import OVERRIDE_REPORT_PIPELINES, BadXrefRows, write_override_report  # noqa: E402


def read_pairs(concord):
    """Yield each row's ``(subject, object)`` with every column stripped.

    Not ``read_concords()``, which rejects padded columns: builds up to 2026jul22 were written before that rule, and
    2026jul22's EFO concord has some (``EFO:0010695 oboInOwl:hasDbXref "PMID:25167691 "``).
    """
    with open(concord) as inf:
        for line in inf:
            subject, _predicate, obj = (column.strip() for column in line.split("\t"))
            yield subject, obj


def match(tracker, concords):
    """Feed every row of `concords` to `tracker`, if the build has them all.

    Returns the concords the build lacks, naming each on stderr; if there are any, none is read and
    `tracker`'s rows should be left out of the report, since any of them could match in a missing one.
    """
    missing = [concord for concord in concords if not concord.exists()]
    for concord in missing:
        print(f"{tracker.source}: no {concord} in this build, so its rows are left out", file=sys.stderr)
    if missing:
        return missing
    for concord in concords:
        for subject, obj in read_pairs(concord):
            tracker.drops(subject, obj)
    return []


def replay(intermediate, config):
    """Match every covered bad-xref list against the concords under `intermediate`; return its report rows.

    A list some of whose concords `intermediate` lacks contributes no rows (see the module docstring).
    """

    def concords(pipeline, names):
        return [intermediate / pipeline / "concords" / name for name in names]

    rows = []
    [followers] = concords("disease", [diseasephenotype.UMLS_FOLLOWERS_BASENAME])
    for key, path in diseasephenotype.DEFAULT_BAD_XREFS.items():
        tracker = BadXrefRows.from_file(path, directional=True)
        if match(tracker, concords("disease", [key])):
            continue
        if key in (HP, UMLS):
            if followers.exists():
                for subject, obj in read_pairs(followers):
                    tracker.drops(subject, obj)
                    tracker.drops(obj, subject)
            else:
                print(
                    f"{tracker.source}: no {followers} in this build, so a row only it matches reads unmatched. "
                    "Expected for 2026jul22 and earlier, which never wrote it.",
                    file=sys.stderr,
                )
        rows += tracker.report_rows("disease")

    undirected = {
        "anatomy": (BadXrefRows.from_file(anatomy.ANATOMY_BAD_XREFS, directional=False), "anatomy", "anatomy_concords"),
        "chemicals": (
            BadXrefRows.from_file(chemicals.CHEMICAL_BAD_XREFS, directional=False),
            "chemicals",
            "chemical_concords",
        ),
        "process": (
            BadXrefRows(
                processactivitypathway.BAD_CONCORDS,
                source=processactivitypathway.BAD_CONCORDS_SOURCE,
                directional=False,
            ),
            "process",
            "process_concords",
        ),
    }
    if set(undirected) | {"disease"} != set(OVERRIDE_REPORT_PIPELINES):
        raise RuntimeError(f"OVERRIDE_REPORT_PIPELINES is {OVERRIDE_REPORT_PIPELINES}; teach this script the new one")
    for pipeline, (tracker, directory, concords_key) in undirected.items():
        if not match(tracker, concords(directory, config[concords_key])):
            rows += tracker.report_rows(pipeline)
    return rows


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("intermediate", type=Path, help="a build's intermediate/ directory")
    parser.add_argument("output", type=Path, help="TSV to write, in the reports/manual_overrides.tsv format")
    args = parser.parse_args()
    rows = replay(args.intermediate, get_config())
    write_override_report(args.output, rows)
    unmatched = [row for row in rows if row.status == "unmatched"]
    print(f"{len(unmatched)} of {len(rows)} rows unmatched; written to {args.output}")


if __name__ == "__main__":
    main()
