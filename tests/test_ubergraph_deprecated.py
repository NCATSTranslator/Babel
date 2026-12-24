"""Offline tests for ``UberGraph.get_deprecated_curies()``.

``tests/test_uber.py`` checks the query against the live endpoint; these stub the triplestore out
so they run in the default (offline) CI pass.
"""

import pytest

import src.ubergraph
from src.ubergraph import UberGraph

pytestmark = [pytest.mark.unit]


class _StubTripleStore:
    """Answers the count query with ``count`` (by default the number of IRIs), then returns the IRIs as one batch."""

    def __init__(self, iris, count=None):
        self._iris = iris
        self._count = len(iris) if count is None else count

    def query_template(self, inputs, outputs, template_text):
        if outputs == ["count"]:
            return [{"count": str(self._count)}]
        return [{"thing": iri} for iri in self._iris]


def test_get_deprecated_curies_keeps_unconvertible_iris(monkeypatch):
    """An IRI opt_to_curie() can't convert stays in the set as the IRI.

    get_all_labels() keeps such an IRI as-is as its label row's key, so dropping it here would let
    that deprecated term's label through the filter.
    """
    monkeypatch.setattr(src.ubergraph, "SLEEP_BETWEEN_UBERGRAPH_QUERIES", 0)
    ubergraph = UberGraph()
    unconvertible = "http://purl.obolibrary.org/obo/noprefix"
    ubergraph.triplestore = _StubTripleStore(["http://purl.obolibrary.org/obo/HP_0007757", unconvertible])
    assert ubergraph.get_deprecated_curies() == {"HP:0007757", unconvertible}


def test_get_deprecated_curies_raises_when_a_page_is_cut_short(monkeypatch):
    """Fewer rows than UberGraph counted should raise. The terms missing from the list would keep their "obsolete ..."
    labels, and MIN_DEPRECATED_CURIES only notices when most of the list is gone."""
    monkeypatch.setattr(src.ubergraph, "SLEEP_BETWEEN_UBERGRAPH_QUERIES", 0)
    ubergraph = UberGraph()
    ubergraph.triplestore = _StubTripleStore(["http://purl.obolibrary.org/obo/HP_0007757"], count=2)
    with pytest.raises(RuntimeError, match="cut short"):
        ubergraph.get_deprecated_curies()
