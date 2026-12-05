#!/usr/bin/env python
"""Report, for a finished build, which disease and anatomy bad-xref rows any concord row still matches.

Streams a build's ``intermediate/disease/concords/`` and ``intermediate/anatomy/concords/`` through
``BadXrefRows``, the tracker the compendium rules use, and writes the rows in the
``reports/manual_overrides.tsv`` format. Only the matching is replayed, not ``glom()``: a row's
status depends only on whether some concord writes its pair. This is how to get that report for a
build made before the compendium rules wrote it.

Disease rows match directionally, against the concord their file is keyed to in
``diseasephenotype.DEFAULT_BAD_XREFS``; anatomy rows match either way round, against every anatomy
concord. A disease concord the build lacks is reported on stderr and its rows left out.

Usage::

    uv run python docs/sources/bad-xref-matches/scripts/replay_bad_xref_matches.py \\
        path/to/intermediate docs/sources/bad-xref-matches/2026jul22.tsv

A build's concords can be downloaded from ``https://stars.renci.org/var/babel_outputs/<build>/intermediate/``.
"""

import argparse
import sys
from pathlib import Path

# Allow running this script directly from a checkout without installing the package.
sys.path.insert(0, str(Path(__file__).resolve().parents[4]))

from src.createcompendia import anatomy, diseasephenotype  # noqa: E402
from src.model.intermediates import read_concords  # noqa: E402
from src.utils.manual_overrides import BadXrefRows, write_override_report  # noqa: E402


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("intermediate", type=Path, help="a build's intermediate/ directory")
    parser.add_argument("output", type=Path, help="TSV to write, in the reports/manual_overrides.tsv format")
    args = parser.parse_args()

    rows = []
    for key, path in diseasephenotype.DEFAULT_BAD_XREFS.items():
        concord = args.intermediate / "disease" / "concords" / key
        tracker = BadXrefRows.from_file(path, directional=True)
        if not concord.exists():
            print(f"{tracker.source}: no {concord} in this build, not measured", file=sys.stderr)
            continue
        for subject, _predicate, obj in read_concords(str(concord)):
            tracker.drops(subject, obj)
        rows += tracker.report_rows("disease")

    tracker = BadXrefRows.from_file(anatomy.ANATOMY_BAD_XREFS, directional=False)
    for concord in sorted((args.intermediate / "anatomy" / "concords").iterdir()):
        if concord.name.startswith("metadata-"):
            continue
        for subject, _predicate, obj in read_concords(str(concord)):
            tracker.drops(subject, obj)
    rows += tracker.report_rows("anatomy")

    write_override_report(args.output, rows)
    unmatched = [row for row in rows if row.status == "unmatched"]
    print(f"{len(unmatched)} of {len(rows)} rows unmatched; written to {args.output}")


if __name__ == "__main__":
    main()
