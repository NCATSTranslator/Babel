"""Track whether each row of a hand-maintained override file still does anything, and report it.

Babel carries several files that override what its sources say (``input_data/*badxrefs.txt``,
``badHPx.txt``, in-code pair lists such as ``processactivitypathway.BAD_CONCORDS``). Most rows are
stopgaps for an upstream error, meant to be removed once the source is fixed, and nothing used to
tell us when that had happened (#1210). This module records, per build, which rows matched the
incoming data, so a release can review the ones that no longer do and remove them, rather than
each row needing its own reminder issue.

Every pipeline writes the same TSV schema (``REPORT_COLUMNS``) to
``reports/manual_overrides/<pipeline>.tsv``, and the ``manual_overrides_report`` rule combines them
into ``reports/manual_overrides.tsv``, which is archived with each release. Only bad-xref pair
lists are tracked so far; #1210 lists the other override files still to be wired in, and the
``status`` column is meant to grow values for them (``applied``, ``redundant``) as they are.

An ``unmatched`` row never fails the build: it appears every time a source fixes an error
upstream, so failing on it would turn every upstream fix into a build break.
"""

import csv
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path

from src.babel_utils import read_badxrefs
from src.util import ensure_parent_dir, get_repo_root

# The columns of every manual-override report, in order. `override_file` is the file (or, for an
# in-code list, the constant) the row comes from, `row` the row as written there, `status` one of
# STATUS_MATCHED/STATUS_UNMATCHED, `matched` how many input rows it matched, and `pipeline` which
# pipeline applied it (one file can in principle be applied by several).
REPORT_COLUMNS = ("override_file", "row", "status", "matched", "pipeline")

# The pipelines that write reports/manual_overrides/<pipeline>.tsv, which rule manual_overrides_report combines. A
# pipeline's compendium rule must declare that file as an output before it is added here, or Snakemake will find no
# rule to make it.
OVERRIDE_REPORT_PIPELINES = ("anatomy", "chemicals", "disease", "process")

# The row matched at least one input row this build, so it is still doing its job.
STATUS_MATCHED = "matched"
# The row matched no input row this build. For a bad xref this usually means the source dropped
# the xref and the row can be removed; check that the source didn't rename an identifier instead,
# which would bring the xref back under the new name.
STATUS_UNMATCHED = "unmatched"


@dataclass(frozen=True, order=True)
class OverrideRow:
    """One row of a manual-override report (see ``REPORT_COLUMNS``)."""

    override_file: str
    row: str
    status: str
    matched: int
    pipeline: str


def display_path(path):
    """Return `path` relative to the repository root if it is inside it, else as given.

    Snakemake passes ``input_data/...`` paths and the source-impact report CLI passes absolute
    ones; the report names the file the same way either way, so two builds' reports diff cleanly.
    """
    try:
        return str(Path(path).resolve().relative_to(get_repo_root()))
    except ValueError:
        return str(path)


class BadXrefRows:
    """A bad-xref pair list that counts how many concord rows each listed pair matched.

    Replaces a bare ``set`` of pairs at the point a pipeline filters its concord rows: call
    :meth:`drops` once per concord row instead of a set-membership test. Directional matching
    (disease, whose files list a pair in the order the concord writes it) compares
    ``(subject, object)``; undirected matching (anatomy, chemicals, process) drops the pair either
    way round.

    Keep one instance per call of the function that filters, not a module-level one: the
    source-impact report calls the same functions twice per run, and tests and replay scripts call
    them too, so a shared instance would mix counts from unrelated runs.
    """

    def __init__(self, pairs, *, source, directional):
        """:param pairs: the listed ``(subject, object)`` pairs, in the order they are written
        :param source: what to call the list in the report: a file path, or a constant's name
        :param directional: match ``(subject, object)`` exactly, rather than either way round
        """
        self.source = source
        self.directional = directional
        # Several listed rows can share a key: a file listing a pair both ways round, matched
        # undirected. Each row is reported separately, with its key's count.
        self._rows_by_key = defaultdict(list)
        for subject, obj in pairs:
            self._rows_by_key[self._key(subject, obj)].append((subject, obj))
        self._hits = defaultdict(int)

    @classmethod
    def from_file(cls, path, *, directional):
        """Load an ``input_data/*badxrefs.txt`` file with :func:`read_badxrefs`."""
        return cls(read_badxrefs(path), source=display_path(path), directional=directional)

    def _key(self, subject, obj):
        return (subject, obj) if self.directional else frozenset((subject, obj))

    def __len__(self):
        """The number of distinct pairs the list drops."""
        return len(self._rows_by_key)

    def drops(self, subject, obj):
        """Return True if ``(subject, obj)`` is listed, and count the match."""
        key = self._key(subject, obj)
        if key not in self._rows_by_key:
            return False
        self._hits[key] += 1
        return True

    def unmatched(self):
        """The listed pairs no concord row has matched so far, sorted."""
        return sorted(pair for key, rows in self._rows_by_key.items() if not self._hits[key] for pair in rows)

    def report_rows(self, pipeline):
        """This list's rows as :class:`OverrideRow` objects, one per listed pair."""
        return [
            OverrideRow(
                override_file=self.source,
                row=f"{subject} {obj}",
                status=STATUS_MATCHED if self._hits[key] else STATUS_UNMATCHED,
                matched=self._hits[key],
                pipeline=pipeline,
            )
            for key, rows in self._rows_by_key.items()
            for subject, obj in rows
        ]


def write_override_report(path, rows):
    """Write `rows` (:class:`OverrideRow`) to `path` as a TSV with a ``REPORT_COLUMNS`` header.

    Rows are sorted, so a report's diff between two builds shows only real changes. A pipeline
    with nothing to report still writes the header, so the file exists for Snakemake.
    """
    ensure_parent_dir(path)
    with open(path, "w", newline="") as outf:
        writer = csv.writer(outf, delimiter="\t", lineterminator="\n")
        writer.writerow(REPORT_COLUMNS)
        for row in sorted(rows):
            writer.writerow([row.override_file, row.row, row.status, row.matched, row.pipeline])


def read_override_report(path):
    """Read a report written by :func:`write_override_report` back into :class:`OverrideRow` objects.

    Raises ``ValueError`` if the header is not ``REPORT_COLUMNS``, so a report from an older or
    newer schema is not silently misread.
    """
    with open(path, newline="") as inf:
        reader = csv.reader(inf, delimiter="\t")
        header = tuple(next(reader, ()))
        if header != REPORT_COLUMNS:
            raise ValueError(f"{path}: expected header {REPORT_COLUMNS}, found {header}")
        return [OverrideRow(override_file=f, row=r, status=s, matched=int(m), pipeline=p) for f, r, s, m, p in reader]


def combine_override_reports(inputs, output):
    """Combine several per-pipeline reports into one, sorted, under a single header."""
    rows = [row for path in inputs for row in read_override_report(path)]
    write_override_report(output, rows)
