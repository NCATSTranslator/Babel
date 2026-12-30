"""Unit tests for src/datahandlers/efo.py (EFOgraph)."""

import io
from collections import Counter

import pyoxigraph
import pytest
import yaml

from src.categories import DISEASE, PHENOTYPIC_FEATURE
from src.datahandlers.efo import EFOgraph
from src.prefixes import EFO, MP
from tests.datahandlers.conftest import RDFS_NS, SKOS_NS, lit, make_graph_from_store, nn, quad

_EFO_NS = "http://www.ebi.ac.uk/efo/EFO_"
_MONDO_NS = "http://purl.obolibrary.org/obo/MONDO_"
_MONDOH_NS = "http://purl.obolibrary.org/obo/mondo#"
_MP_NS = "http://purl.obolibrary.org/obo/MP_"
_OBO_NS = "http://www.geneontology.org/formats/oboInOwl#"
_ORPHANET_IRI = "http://www.orpha.net/ORDO/Orphanet_123456"


def _make_efo_store() -> pyoxigraph.Store:
    """In-memory Store covering all EFOgraph methods.

    EFO:0000001  — root entity; prefLabel + altLabel + lang-tagged rdfs:label
                   + SKOS exactMatch to MONDO:0001234
                   + SKOS exactMatch to Orphanet (should be filtered)
                   + SKOS exactMatch to MP:0002975 (dropped only when MP prefix excluded)
                   + hasDbXref "MESH:D001234" (valid CURIE string xref)
                   + hasDbXref "MP:0001625" (dropped only when MP prefix excluded)
                   + hasDbXref "not-a-curie" (invalid, should be skipped)
    EFO:0011048  — hasDbXref " MedDRA:10059516", copied verbatim (leading space included) from
                   EFO_0011048 "dermatological toxicity" in EFO 3.95.0's efo.owl
    EFO:0803478  — hasDbXref "KEGG COMPOUND:C20409", and
    EFO:0004358  — hasDbXref "PERSON: Dani Welter", both copied verbatim from EFO 3.95.0's efo.owl:
                   free text that merely contains a colon (#1117), so skipped as malformed

    EFO:0001234  — subClassOf EFO:0000001
    EFO:NOTANEFO — non-EFO_ IRI; should be skipped by label/id methods
    """
    store = pyoxigraph.Store()
    root = nn(f"{_EFO_NS}0000001")
    child = nn(f"{_EFO_NS}0001234")
    not_efo = nn("http://example.org/NOTANEFO")

    store.add(quad(root, nn(f"{SKOS_NS}prefLabel"), lit("Liver disease")))
    store.add(quad(root, nn(f"{SKOS_NS}altLabel"), lit("hepatic disease")))
    store.add(quad(root, nn(f"{RDFS_NS}label"), lit("Liver disease", language="en")))

    store.add(quad(not_efo, nn(f"{SKOS_NS}prefLabel"), lit("Something else")))

    store.add(quad(child, nn(f"{RDFS_NS}subClassOf"), root))
    store.add(quad(child, nn(f"{SKOS_NS}prefLabel"), lit("Child term")))

    store.add(quad(root, nn(f"{SKOS_NS}exactMatch"), nn(f"{_MONDO_NS}0001234")))
    store.add(quad(root, nn(f"{SKOS_NS}exactMatch"), nn(_ORPHANET_IRI)))
    store.add(quad(root, nn(f"{SKOS_NS}exactMatch"), nn(f"{_MP_NS}0002975")))
    # mondo#exactMatch is normalised to skos:exactMatch in output
    store.add(quad(root, nn(f"{_MONDOH_NS}exactMatch"), nn(f"{_MONDO_NS}9999999")))

    store.add(quad(root, nn(f"{_OBO_NS}hasDbXref"), lit("MESH:D001234")))
    store.add(quad(root, nn(f"{_OBO_NS}hasDbXref"), lit("MP:0001625")))
    store.add(quad(root, nn(f"{_OBO_NS}hasDbXref"), lit("not-a-curie")))

    store.add(quad(nn(f"{_EFO_NS}0011048"), nn(f"{_OBO_NS}hasDbXref"), lit(" MedDRA:10059516")))
    store.add(quad(nn(f"{_EFO_NS}0803478"), nn(f"{_OBO_NS}hasDbXref"), lit("KEGG COMPOUND:C20409")))
    store.add(quad(nn(f"{_EFO_NS}0004358"), nn(f"{_OBO_NS}hasDbXref"), lit("PERSON: Dani Welter")))

    return store


@pytest.fixture(scope="module")
def efograph():
    return make_graph_from_store(EFOgraph, _make_efo_store())


@pytest.fixture(scope="module")
def efo_output(efograph, tmp_path_factory):
    """Run label/synonym extraction once and return the file contents."""
    tmp = tmp_path_factory.mktemp("efo")
    lf = str(tmp / "labels.tsv")
    sf = str(tmp / "syns.tsv")
    efograph.pull_EFO_labels_and_synonyms(lf, sf)
    return {"labels": (tmp / "labels.tsv").read_text(), "syns": (tmp / "syns.tsv").read_text()}


# ---------------------------------------------------------------------------
# pull_EFO_labels_and_synonyms
# ---------------------------------------------------------------------------


@pytest.mark.unit
def test_pull_EFO_labels_writes_preflabel(efo_output):
    assert f"{EFO}:0000001\tLiver disease" in efo_output["labels"]
    assert f"{EFO}:0000001\tskos:prefLabel\tLiver disease" in efo_output["syns"]


@pytest.mark.unit
def test_pull_EFO_labels_altlabel_in_syn_only(efo_output):
    assert "hepatic disease" not in efo_output["labels"]
    assert f"{EFO}:0000001\tskos:altLabel\thepatic disease" in efo_output["syns"]


@pytest.mark.unit
def test_pull_EFO_labels_strips_language_tag(efo_output):
    assert "@en" not in efo_output["labels"]
    assert f"{EFO}:0000001\tLiver disease" in efo_output["labels"]


@pytest.mark.unit
def test_pull_EFO_labels_skips_non_efo_prefix(efo_output):
    assert "Something else" not in efo_output["labels"]


# Two classes copied verbatim from EFO 3.95.0's efo.owl: EFO_0003063 "obsolete_polymyositis", deprecated in
# EFO 3.88.0 and replaced by MONDO_0019127, and EFO_0000409 "disease free survival", a live term. The real file's
# owl:deprecated is an xsd:boolean literal, which the label query's `owl:deprecated true` has to match.
_DEPRECATED_AND_LIVE_RDF_XML = """<?xml version="1.0"?>
<rdf:RDF xmlns:efo="http://www.ebi.ac.uk/efo/"
     xmlns:obo="http://purl.obolibrary.org/obo/"
     xmlns:owl="http://www.w3.org/2002/07/owl#"
     xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#"
     xmlns:rdfs="http://www.w3.org/2000/01/rdf-schema#"
     xmlns:oboInOwl="http://www.geneontology.org/formats/oboInOwl#">
    <owl:Class rdf:about="http://www.ebi.ac.uk/efo/EFO_0003063">
        <rdfs:subClassOf rdf:resource="http://www.w3.org/2002/07/owl#Thing"/>
        <obo:IAO_0000115>Polymyositis (PM)(&quot;inflammation of many muscles&quot;) is a type of chronic inflammation of the muscles (inflammatory myopathy) related to dermatomyositis and inclusion body myositis.</obo:IAO_0000115>
        <obo:IAO_0000117>Gautier Koscielny</obo:IAO_0000117>
        <obo:IAO_0000117>Sirarat Sarntivijai</obo:IAO_0000117>
        <obo:IAO_0000117>Tomasz Adamusiak</obo:IAO_0000117>
        <obo:IAO_0100001>http://purl.obolibrary.org/obo/MONDO_0019127</obo:IAO_0100001>
        <efo:gwas_trait rdf:datatype="http://www.w3.org/2001/XMLSchema#boolean">true</efo:gwas_trait>
        <efo:obsoleted_in_version>3.88.0</efo:obsoleted_in_version>
        <efo:reason_for_obsolescence>Replaced by Mondo term MONDO_0019127, with which this term was previously merged. Use: http://purl.obolibrary.org/obo/MONDO_0019127</efo:reason_for_obsolescence>
        <oboInOwl:hasDbXref>ICD9:710.4</oboInOwl:hasDbXref>
        <oboInOwl:hasDbXref>MESH:D017285</oboInOwl:hasDbXref>
        <oboInOwl:hasDbXref>MedDRA:10036102</oboInOwl:hasDbXref>
        <oboInOwl:hasDbXref>NCIt:C26925</oboInOwl:hasDbXref>
        <oboInOwl:hasDbXref>SNOMEDCT:31384009</oboInOwl:hasDbXref>
        <oboInOwl:hasDbXref>UMLS:C0085655</oboInOwl:hasDbXref>
        <oboInOwl:hasDbXref>Wikipedia:Polymyositis</oboInOwl:hasDbXref>
        <oboInOwl:hasExactSynonym>Myositis, Multiple</oboInOwl:hasExactSynonym>
        <oboInOwl:hasExactSynonym>Polymyositis (disorder)</oboInOwl:hasExactSynonym>
        <oboInOwl:hasExactSynonym>Polymyositis Ossificans</oboInOwl:hasExactSynonym>
        <oboInOwl:hasExactSynonym>Polymyositis, Idiopathic</oboInOwl:hasExactSynonym>
        <oboInOwl:hasExactSynonym>multiple myositis</oboInOwl:hasExactSynonym>
        <rdfs:label>obsolete_polymyositis</rdfs:label>
        <owl:deprecated rdf:datatype="http://www.w3.org/2001/XMLSchema#boolean">true</owl:deprecated>
    </owl:Class>
    <owl:Class rdf:about="http://www.ebi.ac.uk/efo/EFO_0000409">
        <rdfs:subClassOf rdf:resource="http://www.ebi.ac.uk/efo/EFO_0000482"/>
        <obo:IAO_0000115>A temporal measurement of the period after successful treatment in which there is no appearance of the symptoms or effects of the disease.</obo:IAO_0000115>
        <obo:IAO_0000117>James Malone</obo:IAO_0000117>
        <efo:gwas_trait rdf:datatype="http://www.w3.org/2001/XMLSchema#boolean">true</efo:gwas_trait>
        <oboInOwl:hasDbXref>MESH:D018572</oboInOwl:hasDbXref>
        <oboInOwl:hasExactSynonym>Disease-Free Survival</oboInOwl:hasExactSynonym>
        <oboInOwl:hasExactSynonym>morbidity-free survival</oboInOwl:hasExactSynonym>
        <rdfs:label>disease free survival</rdfs:label>
    </owl:Class>
</rdf:RDF>
"""


@pytest.mark.unit
def test_pull_EFO_labels_skips_deprecated_terms(tmp_path):
    """A deprecated term supplies no label or synonym (#1039); a live one still does."""
    store = pyoxigraph.Store()
    store.load(input=io.BytesIO(_DEPRECATED_AND_LIVE_RDF_XML.encode()), format=pyoxigraph.RdfFormat.RDF_XML)
    labels, synonyms = tmp_path / "labels", tmp_path / "synonyms"
    make_graph_from_store(EFOgraph, store).pull_EFO_labels_and_synonyms(str(labels), str(synonyms))
    assert labels.read_text() == f"{EFO}:0000409\tdisease free survival\n"
    assert synonyms.read_text() == f"{EFO}:0000409\trdfs:label\tdisease free survival\n"


# ---------------------------------------------------------------------------
# pull_EFO_ids
# ---------------------------------------------------------------------------


@pytest.mark.unit
def test_pull_EFO_ids_writes_descendants(efograph, tmp_path):
    out = str(tmp_path / "ids.tsv")
    efograph.pull_EFO_ids([("EFO:0000001", DISEASE)], out)
    curies = [line.split("\t")[0] for line in (tmp_path / "ids.tsv").read_text().splitlines()]
    assert f"{EFO}:0000001" in curies
    assert f"{EFO}:0001234" in curies


@pytest.mark.unit
def test_pull_EFO_ids_walks_mondo_roots_and_types_each_class_once(tmp_path):
    """EFO files its disease classes under its copy of MONDO:0000001, so that root has to be walkable, and a class
    under a phenotype and a disease root is written once, typed by the first root, as write_efo_ids() orders them.

    The subClassOf links of EFO_0009714 "chronic disease" and EFO_0003895 "epistaxis" are copied from EFO 3.95.0's
    efo.owl. EFO_0003895's parents are MONDO_0005385 and MP_0001914; their own chains up to MONDO_0000001 and
    EFO_0000651 are cut to one link each here.
    """
    mondo, efo = "http://purl.obolibrary.org/obo/MONDO_", _EFO_NS
    sub = nn(f"{RDFS_NS}subClassOf")
    store = pyoxigraph.Store()
    store.add(quad(nn(f"{efo}0009714"), sub, nn(f"{mondo}0000001")))
    store.add(quad(nn(f"{efo}0003895"), sub, nn(f"{mondo}0005385")))
    store.add(quad(nn(f"{efo}0003895"), sub, nn("http://purl.obolibrary.org/obo/MP_0001914")))
    store.add(quad(nn(f"{mondo}0005385"), sub, nn(f"{mondo}0000001")))
    store.add(quad(nn("http://purl.obolibrary.org/obo/MP_0001914"), sub, nn(f"{efo}0000651")))

    out = tmp_path / "ids.tsv"
    roots = [("EFO:0000651", PHENOTYPIC_FEATURE), ("MONDO:0000001", DISEASE)]
    make_graph_from_store(EFOgraph, store).pull_EFO_ids(roots, str(out))
    rows = sorted(line.split("\t") for line in out.read_text().splitlines())
    assert rows == [
        [f"{EFO}:0000651", PHENOTYPIC_FEATURE],
        [f"{EFO}:0003895", PHENOTYPIC_FEATURE],
        [f"{EFO}:0009714", DISEASE],
    ]


# ---------------------------------------------------------------------------
# get_exacts
# ---------------------------------------------------------------------------


@pytest.mark.unit
def test_get_exacts_skos_exactmatch(efograph):
    out = io.StringIO()
    efograph.get_exacts("EFO:0000001", out)
    assert "EFO:0000001\tskos:exactMatch\tMONDO:0001234" in out.getvalue()


@pytest.mark.unit
def test_get_exacts_mondo_exactmatch(efograph):
    # mondo#exactMatch is normalised to skos:exactMatch by EFOgraph.get_exacts
    out = io.StringIO()
    efograph.get_exacts("EFO:0000001", out)
    assert "EFO:0000001\tskos:exactMatch\tMONDO:9999999" in out.getvalue()


@pytest.mark.unit
def test_get_exacts_filters_orphanet(efograph):
    out = io.StringIO()
    efograph.get_exacts("EFO:0000001", out)
    for line in out.getvalue().splitlines():
        assert "orphanet" not in line.lower(), f"Unexpected Orphanet line: {line}"


@pytest.mark.unit
def test_get_exacts_excludes_mp_prefix(efograph):
    """With MP in excluded_target_prefixes, an EFO->MP exactMatch should be dropped while
    other exactMatch targets (MONDO) are still written."""
    out = io.StringIO()
    efograph.get_exacts("EFO:0000001", out, excluded_target_prefixes=[MP])
    written = out.getvalue()
    assert f"{MP}:0002975" not in written
    assert "EFO:0000001\tskos:exactMatch\tMONDO:0001234" in written


@pytest.mark.unit
def test_get_exacts_default_keeps_mp(efograph):
    """With no exclusion (the default), the EFO->MP exactMatch is emitted — the filter is opt-in
    and the handler's default behavior is unchanged."""
    out = io.StringIO()
    efograph.get_exacts("EFO:0000001", out)
    assert f"EFO:0000001\tskos:exactMatch\t{MP}:0002975" in out.getvalue()


# ---------------------------------------------------------------------------
# get_xrefs
# ---------------------------------------------------------------------------


@pytest.mark.unit
def test_get_xrefs_writes_valid_curie(efograph):
    out = io.StringIO()
    efograph.get_xrefs("EFO:0000001", out)
    assert "EFO:0000001\toboInOwl:hasDbXref\tMESH:D001234" in out.getvalue()


@pytest.mark.unit
def test_get_xrefs_strips_whitespace_from_xref(efograph):
    """Should write a whitespace-padded xref literal as a clean CURIE, since the shared concord
    parser rejects a padded column (and every concord reader now uses it). Once unpadded, the
    prefix is normalized like any other MedDRA xref; with the space, opt_to_curie() left it alone
    and the 2025dec11 concord carried " MedDRA:10059516"."""
    out = io.StringIO()
    efograph.get_xrefs("EFO:0011048", out)
    assert out.getvalue() == "EFO:0011048\toboInOwl:hasDbXref\tMEDDRA:10059516\n"


@pytest.mark.unit
def test_get_xrefs_unquotes_language_tagged_xref():
    """Should write a language-tagged xref literal as its bare value, as parse_rdf_literal() does.

    Hypothetical: EFO 3.95.0 has no language-tagged hasDbXref, so this row is not copied from it.
    Slicing off the first and last characters, as get_xrefs() used to, gave `MESH:D001234"@e`.
    """
    store = pyoxigraph.Store()
    store.add(quad(nn(f"{_EFO_NS}0000002"), nn(f"{_OBO_NS}hasDbXref"), lit("MESH:D001234", language="en")))
    out = io.StringIO()
    make_graph_from_store(EFOgraph, store).get_xrefs("EFO:0000002", out)
    assert out.getvalue() == "EFO:0000002\toboInOwl:hasDbXref\tMESH:D001234\n"


@pytest.mark.unit
@pytest.mark.parametrize("efo_id", ["EFO:0803478", "EFO:0004358"])
def test_get_xrefs_skips_and_counts_malformed_curies(efograph, efo_id):
    """Should skip a free-text xref that only looks like a CURIE ("KEGG COMPOUND:C20409",
    "PERSON: Dani Welter"), since write_compendium() rejects it as malformed, and return the count
    so make_concords() can record it in the concord metadata (#1117)."""
    out = io.StringIO()
    assert efograph.get_xrefs(efo_id, out) == 1
    assert out.getvalue() == ""


@pytest.mark.unit
def test_get_xrefs_counts_nothing_for_well_formed_xrefs(efograph):
    """Should return 0 when every xref is written or skipped for another reason (an excluded
    prefix, or not a CURIE at all), so the metadata count means "malformed" and nothing else."""
    out = io.StringIO()
    # "not-a-curie" is rejected earlier, by opt_to_curie(), and MP:0001625 by the exclusion.
    assert efograph.get_xrefs("EFO:0000001", out, excluded_target_prefixes=[MP]) == 0
    assert "MESH:D001234" in out.getvalue()


@pytest.mark.unit
def test_get_xrefs_skips_non_curie(efograph):
    out = io.StringIO()
    efograph.get_xrefs("EFO:0000001", out)
    assert "not-a-curie" not in out.getvalue()


@pytest.mark.unit
def test_get_xrefs_excludes_mp_prefix(efograph):
    """With MP in excluded_target_prefixes, an EFO->MP hasDbXref should be dropped while other
    xref targets (MESH) are still written. This is how EFO->MP links are kept out of
    concords/EFO so MP stays disjoint from EFO (see docs/sources/MP/disjointness.md)."""
    out = io.StringIO()
    efograph.get_xrefs("EFO:0000001", out, excluded_target_prefixes=[MP])
    written = out.getvalue()
    assert f"{MP}:0001625" not in written
    assert "EFO:0000001\toboInOwl:hasDbXref\tMESH:D001234" in written


@pytest.mark.unit
def test_get_xrefs_default_keeps_mp(efograph):
    """With no exclusion (the default), the EFO->MP hasDbXref is emitted — the filter is opt-in
    and the handler's default behavior is unchanged."""
    out = io.StringIO()
    efograph.get_xrefs("EFO:0000001", out)
    assert f"EFO:0000001\toboInOwl:hasDbXref\t{MP}:0001625" in out.getvalue()


def _graph_with_xrefs(efo_number, *xrefs):
    store = pyoxigraph.Store()
    for xref in xrefs:
        store.add(quad(nn(f"{_EFO_NS}{efo_number}"), nn(f"{_OBO_NS}hasDbXref"), lit(xref)))
    return make_graph_from_store(EFOgraph, store)


@pytest.mark.unit
def test_get_xrefs_keeps_only_allowed_prefixes():
    """With an allowlist, any other target is skipped and counted under its upper-cased prefix, whichever case the
    source or the caller writes. The xrefs are EFO 3.95.0's for EFO_0009172 "thyroxine-binding globulin measurement",
    plus a namespace it doesn't use."""
    graph = _graph_with_xrefs("0009172", "uniprot:P05543", "OMIM:300932", "NEWDB:1")
    out, not_allowed = io.StringIO(), Counter()
    assert graph.get_xrefs("EFO:0009172", out, allowed_target_prefixes=["omim"], not_allowed=not_allowed) == 0
    assert out.getvalue() == "EFO:0009172\toboInOwl:hasDbXref\tOMIM:300932\n"
    assert not_allowed == {"UNIPROT": 1, "NEWDB": 1}


@pytest.mark.unit
def test_get_xrefs_exclusion_applies_to_allowed_prefixes(efograph):
    """An excluded prefix stays out even if it is allowed, and isn't counted as one that wasn't."""
    out, not_allowed = io.StringIO(), Counter()
    efograph.get_xrefs(
        "EFO:0000001",
        out,
        excluded_target_prefixes=[MP],
        allowed_target_prefixes=[MP, "MESH"],
        not_allowed=not_allowed,
    )
    assert out.getvalue() == "EFO:0000001\toboInOwl:hasDbXref\tMESH:D001234\n"
    assert not not_allowed


# ---------------------------------------------------------------------------
# make_concords
# ---------------------------------------------------------------------------


@pytest.mark.unit
def test_make_concords_allowlist_applies_to_xrefs_only_and_is_recorded(efograph, tmp_path, monkeypatch):
    """exactMatches are EFO's own statement of equivalence, so the allowlist doesn't touch them. The metadata counts
    the xrefs it dropped by prefix, so that a namespace EFO starts using can be seen."""
    from src.datahandlers import efo as efo_module

    monkeypatch.setattr(efo_module, "EFOgraph", lambda owlfile: efograph)
    ids = tmp_path / "ids"
    ids.write_text(f"{EFO}:0000001\t{PHENOTYPIC_FEATURE}\n{EFO}:0011048\t{PHENOTYPIC_FEATURE}\n")
    out, metadata = tmp_path / "concord", tmp_path / "metadata.yaml"
    efo_module.make_concords("unused.owl", str(ids), str(out), str(metadata), allowed_xref_prefixes=["NCIT"])
    rows = [line.split("\t") for line in out.read_text().splitlines()]
    assert {row[0] for row in rows} == {f"{EFO}:0000001"}
    assert {row[1] for row in rows} == {"skos:exactMatch"}
    recorded = yaml.safe_load(metadata.read_text())
    assert recorded["counts"]["xrefs_not_allowed_by_prefix"] == {"MEDDRA": 1}
    assert "['NCIT']" in recorded["description"]


@pytest.mark.unit
def test_make_concords_exact_match_only_types_skip_the_xref_fallback(efograph, tmp_path, monkeypatch):
    """An id whose type is in exact_match_only_types is concorded through exactMatches only. EFO:0011048 has no
    exactMatch, only an xref, so typed Disease it gets no rows, and typed PhenotypicFeature it gets its xref; EFO:0000001
    has exactMatches, so it gets them either way."""
    from src.datahandlers import efo as efo_module

    monkeypatch.setattr(efo_module, "EFOgraph", lambda owlfile: efograph)
    ids = tmp_path / "ids"
    ids.write_text(
        f"{EFO}:0011048\t{DISEASE}\n{EFO}:0000001\t{DISEASE}\n"
        f"{EFO}:0011048\t{PHENOTYPIC_FEATURE}\n"  # the same id again, as a phenotype
    )
    out = tmp_path / "concord"
    efo_module.make_concords("unused.owl", str(ids), str(out), exact_match_only_types=[DISEASE])
    rows = [line.split("\t") for line in out.read_text().splitlines()]
    assert [row for row in rows if row[0] == f"{EFO}:0011048"] == [
        [f"{EFO}:0011048", "oboInOwl:hasDbXref", "MEDDRA:10059516"]
    ]
    assert {row[1] for row in rows if row[0] == f"{EFO}:0000001"} == {"skos:exactMatch"}
