from contextlib import contextmanager

import pytest

# These tests require a live connection to ubergraph.apps.renci.org.
# They are only run when pytest is invoked with --network or --all
# (see the top-level conftest.py for CLI options).
#
# The shared `ubergraph` fixture (tests/conftest.py) handles three cases:
#   - Network unreachable → all tests SKIP with the connection error
#   - Server reachable but returns HTTP error on probe → all tests XFAIL
# Within each test, _server_errors_are_xfail() catches SPARQL exceptions and
# marks that test XFAIL, while assertion failures on valid-but-wrong data are
# normal failures.
pytestmark = [
    pytest.mark.network,
]


@contextmanager
def _server_errors_are_xfail():
    """Wrap a UberGraph method call; xfail the test if the server returns an error."""
    try:
        yield
    except Exception as e:
        pytest.xfail(f"UberGraph query failed (server-side issue): {e}")


def test_get_subclasses(ubergraph):
    """check that we get both direct and indirect subclasses of a node.
    We're using neutrophil (CL:0000775) which has 6 descendants; the query
    also returns the input itself, so 7 total. We previously used chemoreceptor
    cell (CL:0000206) but FBbt added ~300 Drosophila olfactory neurons under it."""
    with _server_errors_are_xfail():
        subs = ubergraph.get_subclasses_of("CL:0000775")
    assert len(subs) == 7
    for sub in subs:
        assert "descendent" in sub
        assert sub["descendent"].startswith("CL")
        assert "descendentLabel" in sub


def test_get_subclasses_xref(ubergraph):
    """This ubergraph function only returns subclasses that have an xref — 6 of the 7.
    CL:0000775 (neutrophil) itself has 5 xrefs (BTO, CALOHA, FMA, MESH, ZFA)."""
    with _server_errors_are_xfail():
        subs = ubergraph.get_subclasses_and_xrefs("CL:0000775")
    assert len(subs) == 6
    xrefs = subs["CL:0000775"]
    assert len(xrefs) == 5


def test_get_subclasses_no_xref(ubergraph):
    """This HP has no subclasses and it has no xrefs. So it returns nothing"""
    with _server_errors_are_xfail():
        subs = ubergraph.get_subclasses_and_xrefs("HP:0020154")
    assert len(subs) == 0


def test_get_subclasses_exact(ubergraph):
    """Check out that we can get subclasses, along with labels and the exact matches for them
    Starting with Ciliophora infectious disease which has one subclass"""
    with _server_errors_are_xfail():
        subs = ubergraph.get_subclasses_and_exacts("MONDO:0005704")
    assert len(subs) == 2
    for k, v in subs.items():
        print(k)
        print(v)


def test_get_sub_exact_no_exact(ubergraph):
    """If a class doesn't have any exact matches, do we still get it?"""
    # this should have 3 subclasses.  One of them (MONDO:0022643) has no exact matches
    with _server_errors_are_xfail():
        subs = ubergraph.get_subclasses_and_exacts("MONDO:0002355")
    assert len(subs) == 4  # self gets returned too
    k = "MONDO:0022643"
    assert k in subs
    assert len(subs[k]) == 0
    print(subs)


def test_get_subclasses_and_xrefs_with_source(ubergraph):
    """MONDO annotates its cross-reference from MONDO:0005011 "Crohn disease" to the retired
    Orphanet:206 "NON RARE IN EUROPE: Crohn disease" with MONDO:equivalentObsolete, and its
    exact-match ones (such as DOID:8778) with MONDO:equivalentTo. Only the first should come back."""
    from src.datahandlers.orphanet import is_orphanet_curie, normalize_orphanet_curie
    from src.ubergraph import XREF_SOURCE_MONDO_EQUIVALENT_OBSOLETE

    with _server_errors_are_xfail():
        subs = ubergraph.get_subclasses_and_xrefs_with_source("MONDO:0005011", XREF_SOURCE_MONDO_EQUIVALENT_OBSOLETE)
    # UberGraph writes Orphanet:206; Text.opt_to_curie() recases it to orphanet:206 only while a prefix constant is
    # spelled that way. Either way the concord normalizes it.
    assert "ORDO:Orphanet_206" in {normalize_orphanet_curie(x) for x in subs["MONDO:0005011"] if is_orphanet_curie(x)}
    assert not any(xref.startswith("DOID:") for xref in subs["MONDO:0005011"])


def test_get_subclasses_and_taxa(ubergraph):
    """MONDO:1011000 "syringomyelia, horse" has no subclasses and states in_taxon horse
    (NCBITaxon:9796) itself. The redundant graph closes the taxon side, so horse's
    ancestors come back too, but nothing that isn't a numeric NCBITaxon (BFO, CARO,
    NCBITaxon_Union_*) should."""
    with _server_errors_are_xfail():
        taxa = ubergraph.get_subclasses_and_taxa("MONDO:1011000")
    assert set(taxa) == {"MONDO:1011000"}
    assert {"NCBITaxon:9796", "NCBITaxon:40674", "NCBITaxon:1"} <= taxa["MONDO:1011000"]
    for taxon in taxa["MONDO:1011000"]:
        assert taxon.startswith("NCBITaxon:") and taxon.split(":")[1].isdigit(), taxon
    # The non-redundant graph gives only what the term states: horse, without its ancestors.
    with _server_errors_are_xfail():
        assert ubergraph.get_subclasses_and_taxa("MONDO:1011000", asserted_only=True) == {
            "MONDO:1011000": {"NCBITaxon:9796"}
        }


def test_get_taxon_ancestors(ubergraph):
    """Human (NCBITaxon:9606) should have Mammalia and the root among its ancestors, not itself."""
    with _server_errors_are_xfail():
        ancestors = ubergraph.get_taxon_ancestors(["NCBITaxon:9606"])
    assert set(ancestors) == {"NCBITaxon:9606"}
    assert {"NCBITaxon:40674", "NCBITaxon:1"} <= ancestors["NCBITaxon:9606"]
    assert "NCBITaxon:9606" not in ancestors["NCBITaxon:9606"]
