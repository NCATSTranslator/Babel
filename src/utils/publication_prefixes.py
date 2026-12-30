"""How to tell that an identifier names a publication, in one place for everything that keeps citations out of concords.

Nothing is equivalent to a publication except another publication, but ontologies cite the paper a term was curated
from as an ``oboInOwl:hasDbXref``, in the same shape as a mapping. The pipelines that write such a source's concord
exclude these prefixes, and the build fails on any concord row that pairs one with something else
(``src/reports/duckdb_checks/publication_xrefs.yaml``). Both read this module, so a spelling the check rejects is
always one the pipelines drop, and the analysis scripts in ``docs/sources/EFO/pmid-xrefs/`` and
``docs/sources/HP/pmid-xrefs/`` count as citations exactly what the build drops. See ``docs/publication-xrefs/README.md``.

It isn't in ``src/prefixes.py`` because ``Text.prefixmap`` takes every value in that module to be a prefix string.
"""

import re

from src.prefixes import DOI, PMC, PMID

# Every spelling of a publication identifier a source might use as an xref target, upper-cased as
# Text.get_prefix_or_none() returns them: Babel's PMID, PMC and doi, which its Publication compendium uses, plus
# "PMCID", PMC's other common spelling. An ignore_list fails open, so a spelling missing here would reach glom() as an
# equivalence.
PUBLICATION_XREF_PREFIXES = [PMID.upper(), PMC.upper(), DOI.upper(), "PMCID"]

# Web addresses that stand for one of those identifiers, by the prefix each stands for. A source can cite a paper by its
# address, whose CURIE prefix is only "https": EFO:0600081 "time spent outdoors measurement" has
# `hasDbXref https://doi.org/10.1101/2021.09.02.21262942`. These are the current and earlier addresses of the three
# sites; a paper cited by its publisher's own page can't be recognised this way. DuckDB runs these patterns too, so keep
# to syntax that RE2 and Python's `re` share (no lookarounds or backreferences). All are matched ignoring case.
PUBLICATION_URL_PATTERNS = {
    DOI.upper(): r"^https?://(dx\.|www\.)?doi\.org/",
    PMID.upper(): r"^https?://(pubmed\.ncbi\.nlm\.nih\.gov/|(www\.)?ncbi\.nlm\.nih\.gov/pubmed/)",
    PMC.upper(): r"^https?://(pmc\.ncbi\.nlm\.nih\.gov/|(www\.)?ncbi\.nlm\.nih\.gov/pmc/)",
}

_COMPILED_URL_PATTERNS = {
    prefix: re.compile(pattern, re.IGNORECASE) for prefix, pattern in PUBLICATION_URL_PATTERNS.items()
}


def publication_url_prefix(identifier):
    """The upper-case prefix (DOI, PMID or PMC) a publication's web address stands for, or None for anything else.

    A concord writer that excludes targets by prefix calls this before reading the CURIE prefix, so that a list naming
    DOI also drops ``https://doi.org/...``.
    """
    if identifier[:4].lower() != "http":  # nearly every identifier; skips three regex matches
        return None
    for prefix, pattern in _COMPILED_URL_PATTERNS.items():
        if pattern.match(identifier):
            return prefix
    return None


def is_publication(identifier):
    """True if ``identifier`` names a publication, as a CURIE (in any case) or as a web address."""
    prefix, colon, _ = identifier.partition(":")
    return bool(colon) and (
        prefix.upper() in PUBLICATION_XREF_PREFIXES or publication_url_prefix(identifier) is not None
    )


def is_publication_sql(column):
    """is_publication() as a DuckDB expression over ``column``. src/reports/duckdb_checks.py makes it the
    ``is_publication()`` macro that the build's checks call."""
    prefixes = ", ".join(f"'{prefix}'" for prefix in PUBLICATION_XREF_PREFIXES)
    urls = "|".join(f"({pattern})" for pattern in PUBLICATION_URL_PATTERNS.values())
    # split_part() returns a string with no colon whole, so a bare "PMID" needs the contains() to be left out.
    curie = f"(upper(split_part({column}, ':', 1)) IN ({prefixes}) AND contains({column}, ':'))"
    return f"({curie} OR regexp_matches({column}, '{urls}', 'i'))"
