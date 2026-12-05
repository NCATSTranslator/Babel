#!/usr/bin/env python
"""Report, for a finished build, which bad-xref rows any concord row still matches.

Streams a build's concords through ``BadXrefRows``, the tracker the compendium rules use, for every
pipeline in ``OVERRIDE_REPORT_PIPELINES``, and writes the rows in the ``reports/manual_overrides.tsv``
format. Only the matching is replayed, not ``glom()``: a row's status depends only on whether some
concord writes its pair. This is how to get that report for a build made before the compendium
rules wrote it.

Each pipeline matches the way its build does:

* disease: each ``diseasephenotype.DEFAULT_BAD_XREFS`` file against the concord it is keyed to,
  directionally;
* anatomy: ``anatomy.ANATOMY_BAD_XREFS`` against every ``config.yaml: anatomy_concords`` file;
* chemicals: ``chemicals.CHEMICAL_BAD_XREFS`` against every ``chemical_concords`` file;
* process: the in-code ``processactivitypathway.BAD_CONCORDS`` against every ``process_concords``
  file;

the last three in either direction. A concord the build lacks is named on stderr and skipped; a
disease file whose concord is missing is left out of the report, since none of its rows could match.

Usage::

    uv run python docs/sources/bad-xref-matches/scripts/replay_bad_xref_matches.py \\
        path/to/intermediate docs/sources/bad-xref-matches/2026jul22.tsv

A build's concords can be downloaded from
``https://stars.renci.org/var/babel_outputs/<build>/intermediate/<pipeline>/concords/``.
"""

import argparse
import sys
from pathlib import Path

# Allow running this script directly from a checkout without installing the package.
sys.path.insert(0, str(Path(__file__).resolve().parents[4]))

from src.createcompendia import anatomy, chemicals, diseasephenotype, processactivitypathway  # noqa: E402
from src.model.intermediates import read_concords  # noqa: E402
from src.util import get_config  # noqa: E402
from src.utils.manual_overrides import OVERRIDE_REPORT_PIPELINES, BadXrefRows, write_override_report  # noqa: E402


def match(tracker, concords):
    """Feed every row of the `concords` that exist to `tracker`; return how many were missing."""
    missing = 0
    for concord in concords:
        if not concord.exists():
            print(f"{tracker.source}: no {concord} in this build, not read", file=sys.stderr)
            missing += 1
            continue
        for subject, _predicate, obj in read_concords(str(concord)):
            tracker.drops(subject, obj)
    return missing


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("intermediate", type=Path, help="a build's intermediate/ directory")
    parser.add_argument("output", type=Path, help="TSV to write, in the reports/manual_overrides.tsv format")
    args = parser.parse_args()
    config = get_config()

    def concords(pipeline, names):
        return [args.intermediate / pipeline / "concords" / name for name in names]

    rows = []
    for key, path in diseasephenotype.DEFAULT_BAD_XREFS.items():
        tracker = BadXrefRows.from_file(path, directional=True)
        if not match(tracker, concords("disease", [key])):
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
        match(tracker, concords(directory, config[concords_key]))
        rows += tracker.report_rows(pipeline)

    write_override_report(args.output, rows)
    unmatched = [row for row in rows if row.status == "unmatched"]
    print(f"{len(unmatched)} of {len(rows)} rows unmatched; written to {args.output}")


if __name__ == "__main__":
    main()
