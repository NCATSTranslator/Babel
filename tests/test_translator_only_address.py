"""Check that no tracked file gives the address of the Translator-only copies of Babel's builds.

A public release goes to the public download directory (`docs/Downloads.md`). A Translator-only release
holds identifiers and cross-references that may not be shared outside Translator, and goes to Translator
teams alone, in another directory on the same server. #1540 took that directory's address out of the
repository. A branch written before then can bring it back when it merges, and nothing else would notice.

The pubmed2db exports are the one exception, because the publications pipeline has to download them from
there (`config.yaml: publications.pubmed2db_base_url` says why).
"""

import re
from pathlib import Path

import pytest

from tests.conftest import REPO_ROOT, tracked_files

pytestmark = pytest.mark.unit

# The directory, with whatever follows it up to the end of the path, unless that is the pubmed2db exports'
# own subdirectory. `babel_outputs/` alone is where a local build writes, so only `var/babel_outputs` counts.
# #1610 moves Babel to a public pubmed2db export, and should then remove the exception.
TRANSLATOR_ONLY_ADDRESS_RE = re.compile(r"var/babel_outputs(?![\w-])(?!/pubmed2db(?![\w-]))[\w./-]*")


@pytest.mark.parametrize(
    "text, expected",
    [
        ("https://stars.renci.org/var/babel_outputs/2026jul22/", ["var/babel_outputs/2026jul22/"]),
        ("url_prefix='https://stars.renci.org/var/babel_outputs/',", ["var/babel_outputs/"]),
        ("under `var/babel_outputs`", ["var/babel_outputs"]),
        ("https://stars.renci.org/var/babel_outputs/foodb/Food.csv", ["var/babel_outputs/foodb/Food.csv"]),
        ("https://stars.renci.org/var/babel_outputs/pubmed2db-old/", ["var/babel_outputs/pubmed2db-old/"]),
        # The exception, the public directory, and a local build's output.
        ("https://stars.renci.org/var/babel_outputs/pubmed2db/2026dec16/", []),
        ("https://stars.renci.org/var/babel_outputs/pubmed2db", []),
        ("https://stars.renci.org/var/babel/2025dec11/", []),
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
        if file == Path(__file__).resolve():
            continue  # the examples above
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
