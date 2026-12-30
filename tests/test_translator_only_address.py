"""Check that no tracked file gives the address of the Translator-only copies of Babel's builds.

A public release goes to the public download directory (`docs/Downloads.md`). A Translator-only release
holds identifiers and cross-references that may not be shared outside Translator, and goes to Translator
teams alone, in another directory on the same server. #1540 took that directory's address out of the
repository. A branch written before then can bring it back when it merges, and nothing else would notice.

The pubmed2db exports are the one exception, because the publications pipeline has to download them from
there (`config.yaml: publications.pubmed2db_base_url` says why). #1610 moves Babel to a public export, and
should then remove the exception.

This file is scanned like any other, so it never writes the address out: the examples are built from
`TRANSLATOR_ONLY_DIR`, and name builds and files that don't exist. Links to the public directory can be real.
"""

import re

import pytest

from src.util import get_config
from tests.conftest import REPO_ROOT, tracked_files

pytestmark = pytest.mark.unit

# The directory's path on the server, in two pieces so that this file doesn't give it. The second piece alone is
# where a local build writes, so only the two together count.
TRANSLATOR_ONLY_DIR = "/".join(["var", "babel_outputs"])

# The directory, with whatever follows it up to the end of the path, unless that is the pubmed2db exports'
# own subdirectory.
TRANSLATOR_ONLY_ADDRESS_RE = re.compile(re.escape(TRANSLATOR_ONLY_DIR) + r"(?![\w-])(?!/pubmed2db(?![\w-]))[\w./-]*")


def test_translator_only_dir_is_the_real_one():
    """Should be the directory the pubmed2db exports are in: every other test here would pass with a typo in it.

    Remove this with the pubmed2db exception (#1610), when `config.yaml` stops giving the directory.
    """
    base_url = get_config()["publications"]["pubmed2db_base_url"]
    assert base_url == f"https://stars.renci.org/{TRANSLATOR_ONLY_DIR}/pubmed2db/"


@pytest.mark.parametrize(
    "text, expected",
    [
        (f"https://stars.renci.org/{TRANSLATOR_ONLY_DIR}/2099jan1/", [f"{TRANSLATOR_ONLY_DIR}/2099jan1/"]),
        (f"url_prefix='https://stars.renci.org/{TRANSLATOR_ONLY_DIR}/',", [f"{TRANSLATOR_ONLY_DIR}/"]),
        (f"under `{TRANSLATOR_ONLY_DIR}`", [TRANSLATOR_ONLY_DIR]),
        (f"https://stars.renci.org/{TRANSLATOR_ONLY_DIR}/a-b/c.csv", [f"{TRANSLATOR_ONLY_DIR}/a-b/c.csv"]),
        (f"https://stars.renci.org/{TRANSLATOR_ONLY_DIR}/pubmed2db-old/", [f"{TRANSLATOR_ONLY_DIR}/pubmed2db-old/"]),
        # The exception, the public directory, and a local build's output.
        (f"https://stars.renci.org/{TRANSLATOR_ONLY_DIR}/pubmed2db/2026dec16/", []),
        (f"https://stars.renci.org/{TRANSLATOR_ONLY_DIR}/pubmed2db", []),
        ("https://stars.renci.org/var/babel/", []),
        ("https://stars.renci.org/var/babel/2025dec11/", []),
        ("https://stars.renci.org/var/babel/pubmed2db/", []),
        ("babel_outputs/intermediate/disease/ids/UMLS", []),
    ],
)
def test_translator_only_address_re(text, expected):
    """Should match the Translator-only directory and anything in it but the pubmed2db exports."""
    assert TRANSLATOR_ONLY_ADDRESS_RE.findall(text) == expected


def test_no_file_gives_the_translator_only_address():
    """No tracked text file should give the Translator-only directory's address, except for the pubmed2db exports."""
    found = []
    for file in tracked_files():
        try:
            text = file.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            continue  # a binary file can't give an address anyone reads
        for line_number, line in enumerate(text.splitlines(), start=1):
            for address in TRANSLATOR_ONLY_ADDRESS_RE.findall(line):
                found.append(f"{file.relative_to(REPO_ROOT).as_posix()}:{line_number}: {address}")
    assert not found, (
        "These give the address of the Translator-only copies of Babel's builds, which are not shared outside "
        "Translator. For a public release, use its address in the public download directory (docs/Downloads.md). "
        "For a Translator-only one, name the build and say to ask the maintainer for a copy.\n" + "\n".join(found)
    )
