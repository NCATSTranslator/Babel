"""Compare the PMIDs, labels and malformed DOIs of a released build with a pubmed2db export.

A release note has to say what changes for someone moving from the last *release*, but a pull request that
moves ``pubmed2db_version`` naturally measures from the last *pin*, which may never have shipped. This
script measures from the release. It counts:

- ``pmids_added`` / ``pmids_removed`` -- PMIDs in only the export, or only the release
- ``labels_gained`` -- PMIDs in both that had no label in the release and have a title in the export
- ``labels_extended`` -- PMIDs in both whose released label is only the start of the exported title
- ``release_malformed_dois`` -- DOIs in the release that ``curie_format_problem()`` would now reject

Labels are compared without their surrounding whitespace, so a label that only gained or lost some is not
counted. The release is read from its DuckDB Parquet exports, where every clique in Publication is led by a
PMID.

Regenerate ``counts.json`` with (``--export-dir`` defaults to the download of the export pinned in
config.yaml, and ``--release-dir`` to the release's public download directory on stars.renci.org, which only
a public release has: for a Translator-only release such as 2026jul22, pass a copy of its output directory,
local or a URL):

    uv run python docs/sources/PubMed/release_comparison/compare_with_release.py [--release BUILD]
        [--release-dir DIR_OR_URL] [--export-dir DIR]

It takes a few minutes, and a few GB of temporary disk space. See "What a release changes" in
docs/sources/PubMed/README.md.
"""

import argparse
import json
import os
import tempfile
from pathlib import Path

import duckdb

from src.util import MALFORMED_CURIE_CHARS_RE, get_config

DEFAULT_OUTPUT = Path(__file__).with_name("counts.json")

# Where a public release's output directory is published (docs/Downloads.md). A Translator-only release is
# never published there, so its directory has to be given with --release-dir. #1609 tracks whether --release's
# default, 2026jul22, should become a public release.
RELEASES_URL = "https://stars.renci.org/var/babel"


def compare(db, clique_parquet, edge_parquet, export_glob):
    """Return the counts described in the module docstring, as a dict."""
    db.execute(
        "CREATE TABLE released AS SELECT clique_leader AS pmid, trim(coalesce(preferred_name, '')) AS label "
        "FROM read_parquet(?)",
        [clique_parquet],
    )
    db.execute(
        "CREATE TABLE exported AS SELECT id AS pmid, trim(coalesce(article_title, '')) AS label "
        "FROM read_json(?, format='newline_delimited', maximum_object_size=67108864, "
        "columns={id: 'VARCHAR', article_title: 'VARCHAR'})",
        [export_glob],
    )

    def count(sql, params=None):
        return db.execute(f"SELECT count(*) FROM {sql}", params or []).fetchone()[0]

    both = "released r JOIN exported e USING (pmid)"
    return {
        "release_pmids": count("released"),
        "export_pmids": count("exported"),
        "pmids_added": count("exported ANTI JOIN released USING (pmid)"),
        "pmids_removed": count("released ANTI JOIN exported USING (pmid)"),
        "labels_gained": count(f"{both} WHERE r.label = '' AND e.label <> ''"),
        "labels_extended": count(
            f"{both} WHERE r.label <> '' AND r.label <> e.label AND starts_with(e.label, r.label)"
        ),
        "release_malformed_dois": count(
            "read_parquet(?) WHERE lower(curie_prefix) = 'doi' AND regexp_matches(curie, ?)",
            [edge_parquet, MALFORMED_CURIE_CHARS_RE.pattern],
        ),
    }


def main():
    config = get_config()
    default_export_dir = os.path.join(config["download_directory"], "PubMed2DB", config["pubmed2db_version"])
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--release", default="2026jul22", help="The released build to compare with.")
    parser.add_argument("--release-dir", help="That build's output directory, as a path or a URL.")
    parser.add_argument("--export-dir", default=default_export_dir, help="A downloaded pubmed2db export.")
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    args = parser.parse_args()

    release_dir = args.release_dir or f"{RELEASES_URL}/{args.release}"
    publication = f"{release_dir}/duckdb/parquet/filename=Publication"
    with tempfile.TemporaryDirectory() as scratch, duckdb.connect(os.path.join(scratch, "compare.duckdb")) as db:
        counts = compare(
            db,
            f"{publication}/Clique.parquet",
            f"{publication}/Edge.parquet",
            os.path.join(args.export_dir, "pubmed_metadata_*.ndjson.gz"),
        )

    report = {"release": args.release, "export": os.path.basename(os.path.normpath(args.export_dir)), **counts}
    with open(args.output, "w") as f:
        json.dump(report, f, indent=2)
        f.write("\n")
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
