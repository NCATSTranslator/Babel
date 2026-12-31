"""Unit tests for src/utils/publication_prefixes.py."""

import duckdb
import pytest

from src.utils.publication_prefixes import (
    PUBLICATION_URL_PATTERNS,
    PUBLICATION_XREF_PREFIXES,
    is_publication,
    is_publication_sql,
    publication_url_prefix,
)

_OTHER_IDENTIFIERS = [
    # Other URLs in 2026jul22's concords, which are not publications.
    "https://pubchem.ncbi.nlm.nih.gov/compound/122198213",
    "https://www.uniprot.org/uniprotkb/P02647/entry",
    "http://id.who.int/icd/entity/107388709",
    "https://orcid.org/0000-0003-0800-544X",
    # Synthetic: a publication address that is not the host, and strings that are not URLs.
    "https://example.org/?see=https://doi.org/10.1000/example",
    "https://notdoi.org/10.1000/example",
    "MONDO:0005301",
    "no colon",
]
_PUBLICATION_CURIES = ["PMID:1", "pmid:1", "PMC:PMC1", "PMCID:PMC1", "doi:10.1000/example"]
_PUBLICATION_URLS = {
    # The two publication URLs in EFO 3.95.0's xrefs, on EFO:0600081 (and two others) and EFO:0009961.
    "https://doi.org/10.1101/2021.09.02.21262942": "DOI",
    "https://www.ncbi.nlm.nih.gov/pmc/articles/PMC3083884/": "PMC",
    # Synthetic: the other addresses the same three sites use or have used.
    "http://dx.doi.org/10.1000/example": "DOI",
    "HTTPS://DOI.ORG/10.1000/example": "DOI",
    "https://pmc.ncbi.nlm.nih.gov/articles/PMC3083884/": "PMC",
    "http://www.ncbi.nlm.nih.gov/pubmed/23263489": "PMID",
    "https://pubmed.ncbi.nlm.nih.gov/23263489/": "PMID",
}


@pytest.mark.unit
@pytest.mark.parametrize("url,prefix", _PUBLICATION_URLS.items())
def test_publication_url_is_read_as_its_prefix(url, prefix):
    """A publication's web address should count as the prefix of the identifier it carries."""
    assert publication_url_prefix(url) == prefix
    assert is_publication(url)


@pytest.mark.unit
@pytest.mark.parametrize("identifier", _OTHER_IDENTIFIERS)
def test_other_identifiers_are_not_publications(identifier):
    """Only the publication sites themselves should match, not lookalikes or other NCBI hosts."""
    assert publication_url_prefix(identifier) is None
    assert not is_publication(identifier)


@pytest.mark.unit
@pytest.mark.parametrize("curie", _PUBLICATION_CURIES)
def test_publication_curies_are_publications(curie):
    """Every CURIE spelling should count, whatever its case."""
    assert is_publication(curie)


@pytest.mark.unit
def test_url_prefixes_are_ones_the_exclusion_lists_name():
    """Each URL must resolve to a prefix in the shared list, or an exclusion list would let it through."""
    assert set(PUBLICATION_URL_PATTERNS) <= set(PUBLICATION_XREF_PREFIXES)


@pytest.mark.unit
@pytest.mark.parametrize("identifier", [*_PUBLICATION_URLS, *_PUBLICATION_CURIES, *_OTHER_IDENTIFIERS, "PMID", "doi"])
def test_sql_agrees_with_python(identifier):
    """The build check runs the SQL and the concord writers run the Python, over DuckDB's regular expressions and
    Python's: a disagreement would fail a build over a row its writer means to keep, or let a citation through."""
    sql = f"SELECT {is_publication_sql('identifier')} FROM (SELECT $1 AS identifier)"
    assert duckdb.execute(sql, [identifier]).fetchone()[0] is is_publication(identifier)
