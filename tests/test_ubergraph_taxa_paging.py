"""Offline tests for how ``UberGraph.get_subclasses_and_taxa()`` pages its query, and for how it and
``get_taxon_ancestors()`` check what they fetched.

``tests/test_uber.py`` runs the real query against UberGraph; these stub the triple store so the paging and the
row-count check run in the default (offline) CI pass.
"""

import re

import pytest

from src import ubergraph
from src.ubergraph import UberGraph

pytestmark = [pytest.mark.unit]

_ROWS = [
    {
        "descendent": f"http://purl.obolibrary.org/obo/MONDO_000000{i}",
        "taxon": f"http://purl.obolibrary.org/obo/NCBITaxon_{t}",
    }
    for i, t in [(1, 9606), (1, 40674), (2, 9606), (3, 9615), (3, 40674)]
]


class _StubTripleStore:
    """Answers the count query with ``count`` and each page from ``rows`` by its OFFSET/LIMIT; ``short_page`` drops
    the last row of that page, as a truncated response would."""

    def __init__(self, rows, count=None, short_page=None):
        self.rows, self.count, self.short_page = rows, len(rows) if count is None else count, short_page
        self.pages = []

    def query_template(self, template_text, outputs, inputs=None, post=False):
        if "count(*)" in template_text:
            return [{"count": str(self.count)}]
        offset, limit = map(int, re.search(r"offset (\d+) limit (\d+)", template_text).groups())
        self.pages.append(offset)
        page = self.rows[offset : offset + limit]
        return page[:-1] if offset == self.short_page else page


@pytest.fixture
def uber(monkeypatch):
    monkeypatch.setattr(UberGraph, "QUERY_BATCH_SIZE", 2)
    monkeypatch.setattr(ubergraph, "SLEEP_BETWEEN_UBERGRAPH_QUERIES", 0)
    return UberGraph()


def test_pages_cover_every_row(uber):
    """Five rows at two per page take three pages, and every row reaches the result."""
    uber.triplestore = _StubTripleStore(_ROWS)
    taxa = uber.get_subclasses_and_taxa("MONDO:0000001")
    assert uber.triplestore.pages == [0, 2, 4]
    assert taxa == {
        "MONDO:0000001": {"NCBITaxon:9606", "NCBITaxon:40674"},
        "MONDO:0000002": {"NCBITaxon:9606"},
        "MONDO:0000003": {"NCBITaxon:9615", "NCBITaxon:40674"},
    }


def test_a_short_page_raises(uber):
    """A page UberGraph cuts short must raise, not leave the terms on it untaxed."""
    uber.triplestore = _StubTripleStore(_ROWS, short_page=2)
    with pytest.raises(RuntimeError, match="fetched 4 rows but UberGraph counted 5"):
        uber.get_subclasses_and_taxa("MONDO:0000001")


def test_no_rows_means_no_page_queries(uber):
    """A root with no taxed descendants returns an empty result without querying a page."""
    uber.triplestore = _StubTripleStore([])
    assert uber.get_subclasses_and_taxa("MONDO:0000001") == {}
    assert uber.triplestore.pages == []


class _StubAncestorStore:
    """Answers get_taxon_ancestors()'s count query with ``count`` and its data query with ``rows``."""

    def __init__(self, rows, count):
        self.rows, self.count = rows, count

    def query_template(self, template_text, outputs, inputs=None, post=False):
        return [{"count": str(self.count)}] if "count(*)" in template_text else self.rows


_ANCESTOR_ROWS = [
    {
        "taxon": "http://purl.obolibrary.org/obo/NCBITaxon_9606",
        "ancestor": f"http://purl.obolibrary.org/obo/NCBITaxon_{ancestor}",
    }
    for ancestor in (9606, 40674, 1)
]


def test_taxon_ancestors_exclude_the_taxon_itself(uber):
    """A complete answer gives each taxon its ancestors without itself, and a taxon with none an empty set."""
    uber.triplestore = _StubAncestorStore(_ANCESTOR_ROWS, count=3)
    assert uber.get_taxon_ancestors(["NCBITaxon:9606", "NCBITaxon:1167295"]) == {
        "NCBITaxon:9606": {"NCBITaxon:40674", "NCBITaxon:1"},
        "NCBITaxon:1167295": set(),
    }


@pytest.mark.parametrize("rows", [_ANCESTOR_ROWS[:2], []], ids=["short", "empty"])
def test_short_taxon_ancestors_raise(uber, rows):
    """A truncated ancestry must raise: a missing ancestor would be kept as if it were a specific taxon."""
    uber.triplestore = _StubAncestorStore(rows, count=3)
    with pytest.raises(RuntimeError, match=f"fetched {len(rows)} rows but UberGraph counted 3"):
        uber.get_taxon_ancestors(["NCBITaxon:9606"])
