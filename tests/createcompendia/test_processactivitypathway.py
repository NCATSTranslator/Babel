"""Unit tests for src/createcompendia/processactivitypathway.py."""

from unittest.mock import MagicMock, patch

import pytest

from src.babel_utils import remove_overused_xrefs
from src.categories import BIOLOGICAL_PROCESS, DISEASE, MOLECULAR_ACTIVITY, PATHWAY
from src.createcompendia import processactivitypathway
from src.createcompendia.processactivitypathway import (
    _process_concord_pair_drop_reason,
    classify_process_clique,
    compute_cliques_for_impact_report,
)
from src.model import compendia
from src.prefixes import UMLS
from src.util import get_config

# CONCORD PAIR FILTER

# GO:0034227/EC:2.8.1.4 is the pair BAD_CONCORDS guards against. No current concord holds it (see the comment on
# BAD_CONCORDS), so the rows below are reconstructions: the xref GO's concord wrote before GO moved it, in the shape of
# 2026jul22's real intermediate/process/concords/GO row "GO:0140741\txref\tEC:2.8.1.4" with the GO ID swapped.
# The UMLS rows are copied verbatim from 2026jul22's intermediate/process/concords/UMLS.


@pytest.mark.unit
@pytest.mark.parametrize("pair", [("GO:0034227", "EC:2.8.1.4"), ("EC:2.8.1.4", "GO:0034227")])
def test_concord_pair_filter_drops_bad_concords(pair):
    """A BAD_CONCORDS pair should be dropped whichever way round the concord writes it."""
    assert _process_concord_pair_drop_reason([pair[0], "xref", pair[1]], "concords/GO", {}) == "listed in BAD_CONCORDS"


@pytest.mark.unit
def test_concord_pair_filter_keeps_other_pairs():
    """Any other non-UMLS pair should be kept, even when neither CURIE is in the clique state yet. This is 2026jul22's
    real GO concord row for EC:2.8.1.4, which shares a CURIE with the BAD_CONCORDS pair."""
    assert _process_concord_pair_drop_reason(["GO:0140741", "xref", "EC:2.8.1.4"], "concords/GO", {}) is None


@pytest.mark.unit
def test_concord_pair_filter_requires_known_umls_pair():
    """A UMLS concord pair should be kept only when both CURIEs are already in the clique state."""
    parts = ["UMLS:C1158785", "eq", "GO:0045943"]
    assert _process_concord_pair_drop_reason(parts, "concords/UMLS", {"UMLS:C1158785": set()}) is not None
    assert (
        _process_concord_pair_drop_reason(parts, "concords/UMLS", {"UMLS:C1158785": set(), "GO:0045943": set()}) is None
    )


# CLIQUES


@pytest.mark.unit
def test_compute_cliques_logs_dropped_pairs_and_skips_them(tmp_path, caplog):
    """The UMLS gate and BAD_CONCORDS should drop their pairs, with one log line per file and reason.

    The ids and UMLS concord rows are copied verbatim from 2026jul22's intermediate/process/ids/{GO,UMLS} and
    concords/UMLS. The GO concord row cannot be: no current concord holds the BAD_CONCORDS pair (see the CONCORD PAIR
    FILTER note), and only a pair that reaches the filter through a file shows that its drop is logged per file."""
    ids = tmp_path / "ids"
    ids.mkdir()
    (ids / "GO").write_text("GO:0034227\tbiolink:BiologicalProcess\nGO:0045943\tbiolink:BiologicalProcess\n")
    (ids / "UMLS").write_text("UMLS:C1158785\tbiolink:BiologicalProcess\n")
    concords = tmp_path / "concords"
    concords.mkdir()
    (concords / "GO").write_text("GO:0034227\txref\tEC:2.8.1.4\n")  # reconstructed; see the docstring
    (concords / "UMLS").write_text("UMLS:C1158785\teq\tGO:0045943\nUMLS:C2249862\teq\tGO:0045943\n")

    with caplog.at_level("INFO", logger="src.createcompendia.processactivitypathway"):
        dicts, _ = compute_cliques_for_impact_report(
            [str(concords / "GO"), str(concords / "UMLS")],
            [str(ids / "GO"), str(ids / "UMLS")],
            mesh_ownership="ignored",
        )

    assert dicts["UMLS:C1158785"] == {"UMLS:C1158785", "GO:0045943"}
    assert "UMLS:C2249862" not in dicts
    assert "EC:2.8.1.4" not in dicts
    assert f"dropped 1 concord pairs from {concords / 'GO'}: listed in BAD_CONCORDS" in caplog.text
    assert f"dropped 1 concord pairs from {concords / 'UMLS'}: UMLS pair" in caplog.text


@pytest.mark.unit
def test_classify_process_clique():
    """GO's declared type should win; otherwise a majority vote, with ties broken Pathway first."""
    types = {"GO:1": MOLECULAR_ACTIVITY, "REACT:1": PATHWAY, "REACT:2": PATHWAY, "UMLS:1": BIOLOGICAL_PROCESS}
    assert classify_process_clique({"GO:1", "REACT:1", "REACT:2"}, types) == MOLECULAR_ACTIVITY
    assert classify_process_clique({"REACT:1", "REACT:2", "UMLS:1"}, types) == PATHWAY
    assert classify_process_clique({"REACT:1", "UMLS:1"}, types) == PATHWAY
    assert classify_process_clique({"UMLS:2"}, types) is None


@pytest.mark.unit
@pytest.mark.parametrize(
    "clique,types,message",
    [
        pytest.param(
            {"GO:1", "REACT:1"}, {"REACT:1": PATHWAY}, "GO term GO:1 .* has no declared type", id="untyped-go"
        ),
        pytest.param(
            {"REACT:1", "UMLS:1"},
            {"REACT:1": PATHWAY, "UMLS:1": DISEASE},
            rf"declared \['{DISEASE}'\]",
            id="vote-with-unexpected-type",
        ),
        pytest.param(
            {"UMLS:1", "UMLS:2"},
            {"UMLS:1": DISEASE, "UMLS:2": DISEASE},
            rf"declared \['{DISEASE}'\]",
            id="single-unexpected-type",
        ),
    ],
)
def test_classify_process_clique_raises_on_untypable_input(clique, types, message):
    """A clique the pipeline cannot type should raise a ValueError naming the problem, not a bare KeyError or the
    ValueError of a failed list.index()."""
    with pytest.raises(ValueError, match=message):
        classify_process_clique(clique, types)


# EXTRA PREFIXES

# A CUI that joins a GO term under GO:0007165 "signal transduction" is in a Pathway clique, and Biolink registers
# UMLS for BiologicalProcess and MolecularActivity but not for Pathway, so write_compendium() dropped it: 379 CUIs in
# 2026jul22 (#1285). config.yaml: process_extra_prefixes_by_biolink_class keeps them until Biolink registers the
# prefix (#1286). The pair used below is copied from 2026jul22's intermediate/process: ids/GO row
# "GO:0019722\tbiolink:Pathway", ids/UMLS row "UMLS:C0600431\tbiolink:BiologicalProcess" and concords/UMLS row
# "UMLS:C0600431\teq\tGO:0019722".


@pytest.mark.unit
def test_process_extra_prefixes_allow_umls_for_pathway_only():
    """config.yaml should allow UMLS for Pathway and nothing else: the other two process types already register
    UMLS, and any other entry overrides Biolink without a reason on record."""
    assert get_config()["process_extra_prefixes_by_biolink_class"] == {PATHWAY: [UMLS]}, (
        "adding a prefix here overrides Biolink; say why in config.yaml first, with the issue that removes it"
    )


@pytest.mark.unit
def test_build_compendia_passes_extra_prefixes_per_biolink_class():
    """build_compendia() should hand write_compendium() the Pathway exemption for Pathway.txt only."""
    typed = {
        PATHWAY: [["GO:0019722", "UMLS:C0600431"]],
        BIOLOGICAL_PROCESS: [["GO:1"]],
        MOLECULAR_ACTIVITY: [["GO:2"]],
    }
    with (
        patch.object(processactivitypathway, "compute_cliques_for_impact_report", return_value=({}, {})),
        patch.object(processactivitypathway, "create_typed_sets", return_value=typed),
        patch.object(compendia, "InformationContentFactory"),
        patch.object(compendia, "write_compendium") as mock_write,
    ):
        processactivitypathway.build_compendia([], {}, [], "icRDF.tsv")

    by_type = {call.args[3]: call.kwargs["extra_prefixes"] for call in mock_write.call_args_list}
    assert by_type == {PATHWAY: [UMLS], BIOLOGICAL_PROCESS: [], MOLECULAR_ACTIVITY: []}


@pytest.mark.unit
def test_pathway_clique_keeps_its_cui_only_with_the_extra_prefix(node_factory):
    """A Pathway clique of a GO term and a CUI should keep both, GO leading, when UMLS is passed as an extra
    prefix, and should lose the CUI without it."""
    clique = ["UMLS:C0600431", "GO:0019722"]

    node = node_factory.create_node(clique, PATHWAY, extra_prefixes=[UMLS])
    assert [i["identifier"] for i in node["identifiers"]] == ["GO:0019722", "UMLS:C0600431"]
    assert node["type"] == PATHWAY

    node = node_factory.create_node(clique, PATHWAY)
    assert [i["identifier"] for i in node["identifiers"]] == ["GO:0019722"]


# GO XREF CONCORD
#
# The xrefs below are GO's own spellings, as UberGraph's oboInOwl:hasDbXref returned them on 2026-12-22 for
# GO:0006915 "apoptotic process" (Reactome:R-HSA-109581, Wikipedia:Apoptosis) and GO:0140358 "P-type transmembrane
# transporter activity" (TC:3.A.3, Wikipedia:P-type_ATPase). 2026jul22's concords/GO holds them renamed:
# "GO:0006915\txref\tREACT:R-HSA-109581" and "GO:0006915\txref\tWIKIPATHWAYS:Apoptosis".


@pytest.mark.unit
def test_go_xref_renames_never_rename_away_from_a_registered_prefix():
    """No GO_XREF_PREFIX_RENAMES key may be a prefix the Biolink Model registers for a process class, unless it
    renames to itself: the rename would turn identifiers the model ships into ones it doesn't."""
    from src.node import get_biolink_model_toolkit

    toolkit = get_biolink_model_toolkit(get_config()["biolink_version"])
    registered = {
        prefix.upper()
        for cls in (PATHWAY, BIOLOGICAL_PROCESS, MOLECULAR_ACTIVITY)
        for prefix in toolkit.get_element(cls).id_prefixes
    }
    renamed_away = {
        key: value
        for key, value in processactivitypathway.GO_XREF_PREFIX_RENAMES.items()
        if key.upper() in registered and value.upper() != key.upper()
    }
    assert renamed_away == {}, (
        f"GO_XREF_PREFIX_RENAMES renames {renamed_away}, but the Biolink Model registers the source prefix for a "
        "process class: keep GO's spelling, or say why the rename is still right"
    )


@pytest.mark.unit
def test_go_concord_drops_wikipedia_xrefs_and_renames_the_rest(tmp_path):
    """build_process_obo_relationships should write a GO term's Reactome and TCDB xrefs under Babel's prefixes, and
    drop its Wikipedia article rather than writing it as a WikiPathways identifier."""
    by_root = {
        "GO:0008150": {"GO:0006915": {"Reactome:R-HSA-109581", "Wikipedia:Apoptosis"}},
        "GO:0003674": {"GO:0140358": {"TC:3.A.3", "Wikipedia:P-type_ATPase"}},
    }
    fake_uber = MagicMock()
    fake_uber.get_subclasses_and_xrefs.side_effect = lambda iri, hierarchy_predicate=None: by_root.get(iri, {})

    with patch("src.ubergraph.UberGraph", return_value=fake_uber):
        processactivitypathway.build_process_obo_relationships(str(tmp_path), str(tmp_path / "metadata-GO.yaml"))

    assert (tmp_path / "GO").read_text().splitlines() == [
        "GO:0006915\txref\tREACT:R-HSA-109581",
        "GO:0140358\txref\tTCDB:3.A.3",
    ]


@pytest.mark.unit
def test_go_concord_writes_a_term_under_two_roots_once(tmp_path):
    """A GO term under both "signal transduction" and "biological_process" is returned by both walks, and its xref
    must be written once: remove_overused_xrefs() counts rows, so a doubled row would be dropped as a target two GO
    terms claim.

    GO:0002224 "toll-like receptor signaling pathway" has one xref, Reactome:R-HSA-168898, as UberGraph returned it on
    2026-12-22. 2026jul22's concords/GO holds "GO:0002224\txref\tREACT:R-HSA-168898" twice, and both CURIEs shipped as
    cliques of their own.
    """
    xrefs = {"GO:0002224": {"Reactome:R-HSA-168898"}}
    by_root = {"GO:0007165": xrefs, "GO:0008150": xrefs}
    fake_uber = MagicMock()
    fake_uber.get_subclasses_and_xrefs.side_effect = lambda iri, hierarchy_predicate=None: by_root.get(iri, {})

    with patch("src.ubergraph.UberGraph", return_value=fake_uber):
        processactivitypathway.build_process_obo_relationships(str(tmp_path), str(tmp_path / "metadata-GO.yaml"))

    rows = (tmp_path / "GO").read_text().splitlines()
    assert rows == ["GO:0002224\txref\tREACT:R-HSA-168898"]
    pairs = [tuple(row.split("\t")[0::2]) for row in rows]
    assert remove_overused_xrefs(pairs, bothways=True) == pairs
