# GO coverage

How many of GO's terms a build ingested, and why the rest were left out.
[`go_coverage.json`](go_coverage.json) is the output of
[`scripts/labels_minus_ids.py`](scripts/labels_minus_ids.py) for the 2026jul22 intermediates,
against `babel_downloads/GO/labels` downloaded on 2026-11-18. The command is in the script's
docstring.

The finding: of 48,340 GO terms that UberGraph labels, 38,263 are in an ids file (process 34,188,
anatomy 4,075, none in both) and the same number are in the compendia. Of the 10,077 left out,
10,058 have a label starting with "obsolete". The other 19 are probably newer than the build, since
the labels were downloaded four months after it.

[`docs/IngestCoverage.md`](../../../IngestCoverage.md) puts this in context. The script takes any
prefix whose labels file covers the whole vocabulary, so it works for the other ontologies Babel
reads from UberGraph.
