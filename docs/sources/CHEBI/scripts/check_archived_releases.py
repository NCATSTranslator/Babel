"""
Check that ChEBI's ontology lists the same entries and secondary IDs as its flat files, in releases ChEBI has archived.

chebi.check_chebi_release() fails a build whose ChEBI files disagree, on the assumption that files from one release
never do. This tests the assumption on past releases. It leaves out the SDF, which is about 200 MB a release.

Usage:
    uv run python docs/sources/CHEBI/scripts/check_archived_releases.py 254 255 256 257

Downloads about 15 MB for each release from https://ftp.ebi.ac.uk/pub/databases/chebi/archive/ into a temporary
directory, and writes a Markdown table to stdout. It takes seconds for four, and longer when the server refuses connections, which
http_download.py waits out.
"""

import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from src.datahandlers.chebi import (
    CHEBI_DOWNLOAD_URL,
    CHEBI_ONTOLOGY_FILENAME,
    read_chebi_compound_names,
    read_chebi_ontology,
    read_chebi_secondary_ids,
)
from src.utils.http_download import download_url


def compare(release, directory):
    """Return the table row for one release."""
    paths = {}
    for file in (
        f"ontology/{CHEBI_ONTOLOGY_FILENAME}",
        "flat_files/compounds.tsv.gz",
        "flat_files/secondary_ids.tsv.gz",
    ):
        paths[file] = str(Path(directory) / f"{release}-{Path(file).name}")
        download_url(f"{CHEBI_DOWNLOAD_URL}archive/rel{release}/{file}", paths[file])
    ontology_path, compounds_path, secondary_ids_path = paths.values()
    ontology = read_chebi_ontology(ontology_path)
    entries = set(read_chebi_compound_names(compounds_path))
    secondary_ids = set(read_chebi_secondary_ids(secondary_ids_path))
    return (
        f"| {ontology.version} | {len(ontology.names):,} | {len(ontology.names.keys() ^ entries):,} "
        f"| {len(ontology.secondary_ids):,} | {len(ontology.secondary_ids ^ secondary_ids):,} "
        f"| {len(ontology.names.keys() & {secondary for _, secondary in secondary_ids}):,} |"
    )


if __name__ == "__main__":
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    with tempfile.TemporaryDirectory() as tmp, ThreadPoolExecutor(4) as pool:
        rows = list(pool.map(lambda release: compare(release, tmp), sys.argv[1:]))
    print(
        "| Release | Entries | Differ from compounds.tsv | Secondary IDs | Differ from secondary_ids.tsv | Entries that are secondary IDs |"
    )
    print("| --- | ---: | ---: | ---: | ---: | ---: |")
    print("\n".join(rows))
