"""Concords hand-curated in ArtisanalConcords (https://github.com/RobokopU24/ArtisanalConcords).

ArtisanalConcords holds mappings no upstream source publishes, curated pair by pair and released as SSSOM
files under a git tag (https://github.com/NCATSTranslator/Babel/issues/1302). Babel downloads a
release file from a pinned tag, so a build always reads the mappings a person reviewed, and keeps only its
``skos:exactMatch`` rows: those are the ones the curator decided name the same thing. A release's broad,
narrow and close matches are true statements, but merging on them would put a food and its parent in one
clique.

The SSSOM file's CURIEs are written as Babel writes them (``FOODON:``, ``UMLS:``, ``foodb.food:``), so the
concord copies them through; any other prefix, or a CURIE Babel would reject, fails the rule.
"""

import csv
import os

from src.babel_utils import pull_via_urllib
from src.metadata.provenance import write_concord_metadata, write_download_metadata
from src.util import curie_format_problem, get_logger

logger = get_logger(__name__)

# Where pull_via_urllib() puts every ArtisanalConcords release file, under the download directory.
DOWNLOAD_SUBPATH = "ArtisanalConcords"
EXACT_MATCH = "skos:exactMatch"
# The relation written into the concord: the SSSOM predicate itself.
CONCORD_RELATION = EXACT_MATCH


def pull_release(url, outfile, metadata_yaml):
    """Download one ArtisanalConcords release SSSOM file from ``url``, a raw.githubusercontent.com URL at a tag,
    to ``outfile``, which must be its file name in ``babel_downloads/ArtisanalConcords/``."""
    base, filename = url.rsplit("/", 1)
    downloaded = pull_via_urllib(base + "/", filename, decompress=False, subpath=DOWNLOAD_SUBPATH)
    if not os.path.samefile(downloaded, outfile):
        raise ValueError(f"pull_via_urllib wrote {downloaded}, but the rule expects {outfile}")
    write_download_metadata(
        metadata_yaml,
        name=f"ArtisanalConcords {filename}",
        url=url,
        description="Hand-curated SSSOM mappings released by https://github.com/RobokopU24/ArtisanalConcords.",
    )


def read_sssom_rows(sssom_file):
    """Yield each mapping row of an SSSOM TSV as a dict, skipping its ``#`` metadata header."""
    with open(sssom_file, encoding="utf-8", newline="") as inf:
        lines = (line for line in inf if not line.startswith("#"))
        yield from csv.DictReader(lines, delimiter="\t")


def write_exact_match_concord(sssom_file, allowed_prefixes, concord_file, metadata_yaml, url):
    """Write an SSSOM file's ``skos:exactMatch`` rows as a concord (``subject\\tskos:exactMatch\\tobject``).

    :param allowed_prefixes: the prefixes the concord may name; a row naming any other raises ValueError, since it
        means the release maps something this pipeline does not expect.
    :param url: the release's URL, recorded in the concord metadata.
    """
    allowed = frozenset(allowed_prefixes)
    pairs = set()
    skipped = 0
    for row in read_sssom_rows(sssom_file):
        if row["predicate_id"] != EXACT_MATCH:
            skipped += 1
            continue
        subject, obj = row["subject_id"], row["object_id"]
        for curie in (subject, obj):
            problem = curie_format_problem(curie)
            if problem:
                raise ValueError(f"{sssom_file}: malformed CURIE {curie!r} ({problem})")
            if curie.split(":", 1)[0] not in allowed:
                raise ValueError(f"{sssom_file}: {curie} is not one of the expected prefixes {sorted(allowed)}")
        pairs.add((subject, obj))
    if not pairs:
        raise ValueError(f"{sssom_file} has no {EXACT_MATCH} rows")
    with open(concord_file, "w") as outf:
        for subject, obj in sorted(pairs):
            outf.write(f"{subject}\t{CONCORD_RELATION}\t{obj}\n")
    logger.info("%s: %d exact matches written, %d other rows skipped", sssom_file, len(pairs), skipped)
    write_concord_metadata(
        metadata_yaml,
        name="write_exact_match_concord()",
        url=url,
        description=f"The {EXACT_MATCH} rows of an ArtisanalConcords release ({len(pairs)} pairs; {skipped} rows "
        "with other predicates left out).",
        concord_filename=concord_file,
    )
