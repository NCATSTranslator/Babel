"""Tests for src/createcompendia/anatomy.py."""

import pytest

from src.babel_utils import read_badxrefs
from src.categories import GROSS_ANATOMICAL_STRUCTURE
from src.createcompendia.anatomy import (
    ANATOMY_BAD_XREFS,
    ANATOMY_OBO_IGNORE_LIST,
    ANATOMY_OBO_SOURCES,
    BETTER_NAMED_TERM_REASON,
    COMPETING_TERM_REASON,
    UBERON_OBO_IGNORE_LIST,
    JoinToReview,
    build_wikidata_cell_relationships,
    find_uberon_snomed_xrefs_to_review,
    find_uberon_umls_joins_to_review,
    find_unreviewed_joins,
    get_anatomy_xref_prefix_map,
    normalize_anatomy_name,
    read_exact_names,
    read_reviewed_joins,
    review_uberon_umls_joins,
)
from src.prefixes import CL, EMAPA, FMA, GO, SNOMEDCT, UBERON, UMLS, WIKIDATA
from src.util import get_biolink_model_toolkit, get_config, get_repo_root

# XREF PREFIX RENAMES AND IGNORE LISTS


@pytest.mark.unit
def test_uberon_sctid_xrefs_are_renamed_to_snomedct():
    """UBERON's SCTID xrefs should be renamed to SNOMEDCT, the spelling the UMLS concord uses.

    Without the rename no UBERON SNOMED xref can join a UMLS concept (docs/sources/UBERON/umls-joins/README.md).
    """
    assert get_anatomy_xref_prefix_map(UBERON) == {"SCTID": SNOMEDCT}


@pytest.mark.unit
def test_every_anatomy_obo_xref_source_has_a_rename_entry():
    """Every source whose xrefs build_anatomy_obo_relationships() writes should have an
    anatomy_xref_prefixes entry, so a missing one fails here rather than at build time."""
    for source in (UBERON, GO, EMAPA):
        assert source in ANATOMY_OBO_SOURCES
        assert isinstance(get_anatomy_xref_prefix_map(source), dict)


@pytest.mark.unit
def test_fma_xrefs_are_allowed_for_uberon_only():
    """UBERON's FMA xrefs should be kept while GO and EMAPA still ignore FMA, and the UBERON list
    should otherwise match the shared one."""
    assert FMA in ANATOMY_OBO_IGNORE_LIST
    assert FMA not in UBERON_OBO_IGNORE_LIST
    assert set(UBERON_OBO_IGNORE_LIST) == set(ANATOMY_OBO_IGNORE_LIST) - {FMA}


# BIOLINK REGISTRATION


@pytest.mark.network
def test_biolink_registers_fma_for_gross_anatomical_structure():
    """Biolink should register FMA for GrossAnatomicalStructure, or write_compendium() drops every FMA CURIE there.

    The UBERON/UMLS joins put ~5,000 FMA CURIEs into GrossAnatomicalStructure cliques, and nothing else would
    notice them go. Biolink added FMA in v4.4.6 (biolink/biolink-model#1827); a biolink_version without it needs
    FMA back as a per-class extra prefix (docs/sources/UBERON/umls-joins/README.md).
    """
    toolkit = get_biolink_model_toolkit(get_config()["biolink_version"])
    assert FMA in toolkit.get_element(GROSS_ANATOMICAL_STRUCTURE).id_prefixes


# UBERON SNOMED XREFS TO REVIEW

# Rows copied verbatim from the anatomy UBERON and UMLS concords (UMLS 2026AA, UberGraph of 2026-11-18).
_UBERON_CONCORD = """\
UBERON:0000082\txref\tSNOMEDCT:181414000
UBERON:0003672\txref\tSNOMEDCT:245543004
UBERON:0011877\txref\tSNOMEDCT:368572007
UBERON:0011877\txref\tSNOMEDCT:368594004
"""
_UMLS_CONCORD = """\
UMLS:C1278978\teq\tSNOMEDCT:181414000
UMLS:C0011443\teq\tSNOMEDCT:245543004
UMLS:C0040426\teq\tSNOMEDCT:38199008
UMLS:C0040426\teq\tSNOMEDCT:245543004
UMLS:C1289035\teq\tSNOMEDCT:368572007
UMLS:C1289057\teq\tSNOMEDCT:368594004
"""


@pytest.fixture
def snomed_concords(tmp_path):
    """The UBERON and UMLS concord excerpts above, written to files."""
    uberon, umls = tmp_path / UBERON, tmp_path / UMLS
    uberon.write_text(_UBERON_CONCORD)
    umls.write_text(_UMLS_CONCORD)
    return uberon, umls


@pytest.mark.unit
def test_snomed_xrefs_into_lumped_or_several_umls_concepts_are_flagged(snomed_concords):
    """An xref whose UMLS concept holds other SNOMED codes, or whose UBERON term reaches several UMLS concepts,
    should be flagged; an xref to a concept holding only that code should not be.

    UMLS files "Structure of dentition" (SNOMEDCT:245543004) under both "Dentition" and "Tooth"
    (UMLS:C0040426, which also holds SNOMEDCT:38199008 "Tooth structure"), and UBERON:0011877 "margin of
    tongue" xrefs both the left and the right margin."""
    flagged = find_uberon_snomed_xrefs_to_review(*snomed_concords, bad_pairs=set())
    assert flagged == {
        ("UBERON:0003672", "SNOMEDCT:245543004"): {
            "UMLS concept holds other SNOMED codes",
            "UBERON term reaches several UMLS concepts",
        },
        ("UBERON:0011877", "SNOMEDCT:368572007"): {"UBERON term reaches several UMLS concepts"},
        ("UBERON:0011877", "SNOMEDCT:368594004"): {"UBERON term reaches several UMLS concepts"},
    }


@pytest.mark.unit
def test_bad_pairs_are_removed_before_flagging(snomed_concords):
    """A pair listed in anatomy_badxrefs.txt should neither be flagged nor make another xref look lumped.

    Dropping the lumped UMLS-side pair leaves "Structure of dentition" in one concept, and dropping one side
    of margin of tongue leaves it reaching one concept, so nothing is flagged."""
    bad_pairs = {
        frozenset(("UMLS:C0040426", "SNOMEDCT:245543004")),
        frozenset(("UBERON:0011877", "SNOMEDCT:368572007")),
    }
    assert find_uberon_snomed_xrefs_to_review(*snomed_concords, bad_pairs=bad_pairs) == {}


# UBERON/UMLS JOINS WHOSE NAMES DIFFER

# Rows copied verbatim from the anatomy UBERON and UMLS concords (UMLS 2026AA, UberGraph of 2026-11-18), and the
# names UBERON and UMLS give each side.
_NAMED_UBERON_CONCORD = """\
UBERON:0003864\txref\tUMLS:C0223828
UBERON:0003864\txref\tSNOMEDCT:113223004
UBERON:0004177\txref\tFMA:7143
UBERON:0000948\txref\tUMLS:C0018787
UBERON:0000948\txref\tSNOMEDCT:302509004
"""
_NAMED_UMLS_CONCORD = """\
UMLS:C0223830\teq\tSNOMEDCT:113223004
UMLS:C0502330\teq\tFMA:7143
UMLS:C1281570\teq\tSNOMEDCT:302509004
"""
_UBERON_NAMES = {
    "UBERON:0003864": {"middle phalanx of manus", "middle phalanx of finger"},
    "UBERON:0004177": {"hemopoietic organ"},
    "UBERON:0000948": {"heart"},
}
_UMLS_NAMES = {
    "UMLS:C0223830": {"Middle phalanx of middle finger", "Structure of middle phalanx of middle finger"},
    "UMLS:C0502330": {"Lymphoid organ", "Lymphoid organ structure (body structure)"},
    "UMLS:C1281570": {"Entire heart", "Entire heart (body structure)"},
}
_OTHER_NAME = "UMLS concept has no name matching the UBERON term"


@pytest.fixture
def named_concords(tmp_path):
    """The named UBERON and UMLS concord excerpts above, written to files."""
    uberon, umls = tmp_path / UBERON, tmp_path / UMLS
    uberon.write_text(_NAMED_UBERON_CONCORD)
    umls.write_text(_NAMED_UMLS_CONCORD)
    return uberon, umls


@pytest.mark.unit
@pytest.mark.parametrize(
    "uberon_name, umls_name, same",
    [
        ("brain", "Entire brain (body structure)", True),
        ("phalanx of manus", "Structure of phalanx of manus", True),
        ("synovial bursa", "Bursae, synovial", False),
        ("chorda tendinea", "Chordae tendineae", False),
        ("foramen cecum", "Foramen caecum", True),
        ("middle phalanx of finger", "Middle phalanx of middle finger", False),
        ("subdivision of conjunctiva", "Conjunctiva", False),
    ],
)
def test_anatomy_names_are_compared_without_snomed_wording(uberon_name, umls_name, same):
    """Word order, case, spelling variants and SNOMED's structure/entire wording should not matter; a repeated or
    extra word should, since "middle phalanx of middle finger" is only one of the middle phalanges of the fingers.
    Latin plurals are not folded, so they are flagged for a person rather than matched."""
    assert (normalize_anatomy_name(uberon_name) == normalize_anatomy_name(umls_name)) is same


@pytest.mark.unit
def test_xref_to_a_differently_named_umls_concept_is_flagged(named_concords):
    """A SNOMED or FMA xref should be flagged when the UMLS concept it reaches shares no name with the UBERON term.

    UBERON:0003864 also xrefs its own UMLS concept directly, so its SNOMED xref adds a second, narrower one; that
    reaches only one concept through SNOMED, which is why the shape checks alone miss it. The heart's SNOMED xref
    also reaches a concept other than its direct one, but SNOMED's "Entire heart" is the heart, so it passes."""
    flagged = find_uberon_umls_joins_to_review(
        *named_concords, bad_pairs=set(), uberon_names=_UBERON_NAMES, umls_names=_UMLS_NAMES
    )
    assert flagged == {
        ("UBERON:0003864", "SNOMEDCT:113223004"): JoinToReview({"UMLS:C0223830"}, {_OTHER_NAME}, set()),
        ("UBERON:0004177", "FMA:7143"): JoinToReview({"UMLS:C0502330"}, {_OTHER_NAME}, set()),
    }
    assert find_uberon_snomed_xrefs_to_review(*named_concords, bad_pairs=set()) == {}


@pytest.mark.unit
def test_shape_reasons_are_kept_beside_the_name_reason(snomed_concords):
    """The combined check should report the SNOMED shapes too, with every UMLS concept the xref reaches."""
    flagged = find_uberon_umls_joins_to_review(
        *snomed_concords,
        bad_pairs=set(),
        uberon_names={"UBERON:0003672": {"dentition"}},
        umls_names={"UMLS:C0011443": {"Dentition"}, "UMLS:C0040426": {"Tooth"}},
    )
    umls_ids, reasons, _ = flagged[("UBERON:0003672", "SNOMEDCT:245543004")]
    assert umls_ids == {"UMLS:C0011443", "UMLS:C0040426"}
    assert reasons == {
        "UMLS concept holds other SNOMED codes",
        "UBERON term reaches several UMLS concepts",
        _OTHER_NAME,
    }


# UBERON/UMLS JOINS ANOTHER UBERON TERM HAS A BETTER CLAIM TO

# Rows copied verbatim from the anatomy UBERON and UMLS concords (UMLS 2026AA, UberGraph of 2026-11-18), and the
# names UBERON and UMLS give each side. UBERON:0000435 and UBERON:0001937 both xref UMLS:C0086527 directly.
_CONTESTED_UBERON_CONCORD = """\
UBERON:0002113\txref\tUMLS:C0022646
UBERON:0000082\txref\tFMA:7203
UBERON:0001883\txref\tMESH:D066208
UBERON:0018141\txref\tFMA:61891
UBERON:0008930\txref\tFMA:242642
UBERON:0000435\txref\tUMLS:C0086527
UBERON:0001937\txref\tUMLS:C0086527
UBERON:0001937\txref\tFMA:62337
"""
_CONTESTED_UMLS_CONCORD = """\
UMLS:C0022646\teq\tFMA:7203
UMLS:C0917714\teq\tFMA:61891
UMLS:C0917714\teq\tMESH:D066208
UMLS:C3496281\teq\tFMA:242642
UMLS:C0086527\teq\tFMA:62337
"""
_CONTESTED_UBERON_NAMES = {
    "UBERON:0002113": {"kidney"},
    "UBERON:0000082": {"adult mammalian kidney"},
    "UBERON:0001883": {"olfactory tubercle"},
    "UBERON:0018141": {"anterior perforated substance"},
    "UBERON:0008930": {"somatosensory cortex"},
    "UBERON:0008933": {"primary somatosensory cortex"},
    "UBERON:0000435": {"lateral tuberal nucleus"},
    "UBERON:0001937": {"lateral hypothalamic nucleus"},
}
_CONTESTED_UMLS_NAMES = {
    "UMLS:C0022646": {"Kidney"},
    "UMLS:C0917714": {"Olfactory tubercle", "Anterior perforated substance"},
    "UMLS:C3496281": {"primary somatosensory cortex", "Somatosensory cortex"},
    "UMLS:C0086527": {"Lateral Hypothalamic Nucleus"},
}
_CONTESTED_LABELS = {
    "uberon_labels": {curie: min(names) for curie, names in _CONTESTED_UBERON_NAMES.items()},
    "umls_labels": {
        "UMLS:C0022646": "Kidney",
        "UMLS:C0917714": "Olfactory tubercle",
        "UMLS:C3496281": "primary somatosensory cortex",
        "UMLS:C0086527": "Lateral Hypothalamic Nucleus",
    },
}


@pytest.fixture
def contested_concords(tmp_path):
    """The contested UBERON and UMLS concord excerpts above, written to files."""
    uberon, umls = tmp_path / UBERON, tmp_path / UMLS
    uberon.write_text(_CONTESTED_UBERON_CONCORD)
    umls.write_text(_CONTESTED_UMLS_CONCORD)
    return uberon, umls


def _review_contested(concords, bad_pairs=frozenset()):
    return find_uberon_umls_joins_to_review(
        *concords, bad_pairs, _CONTESTED_UBERON_NAMES, _CONTESTED_UMLS_NAMES, **_CONTESTED_LABELS
    )


@pytest.mark.unit
def test_xref_to_a_umls_concept_another_uberon_term_claims_is_flagged(contested_concords):
    """An xref should be flagged when another UBERON term also reaches its UMLS concept, since a clique holds one
    UBERON term: FMA:7203 "Kidney" leaves UMLS "Kidney" for the adult mammalian kidney, and UMLS "Olfactory tubercle"
    leaves its MeSH descriptor for the anterior perforated substance, although every name matches there."""
    flagged = _review_contested(contested_concords)
    kidney = flagged[("UBERON:0000082", "FMA:7203")]
    assert COMPETING_TERM_REASON in kidney.reasons
    assert kidney.other_uberon_ids == {"UBERON:0002113"}
    tubercle = flagged[("UBERON:0018141", "FMA:61891")]
    assert tubercle.reasons == {COMPETING_TERM_REASON, BETTER_NAMED_TERM_REASON}
    assert tubercle.other_uberon_ids == {"UBERON:0001883"}


@pytest.mark.unit
def test_xref_to_a_umls_concept_named_for_another_uberon_term_is_flagged(contested_concords):
    """An xref should be flagged when another UBERON term's label is the UMLS concept's, even if that term has no
    xref and a UMLS synonym matches this one: UMLS calls the primary somatosensory cortex "Somatosensory cortex" too."""
    assert _review_contested(contested_concords)[("UBERON:0008930", "FMA:242642")] == JoinToReview(
        {"UMLS:C3496281"}, {BETTER_NAMED_TERM_REASON}, {"UBERON:0008933"}
    )


@pytest.mark.unit
def test_xref_targets_the_build_drops_as_overused_do_not_compete(contested_concords):
    """A UMLS concept two UBERON terms xref directly is dropped by remove_overused_xrefs(), so neither direct xref
    should count as a competing claim to the FMA xref that does join it."""
    assert ("UBERON:0001937", "FMA:62337") not in _review_contested(contested_concords)


@pytest.mark.unit
def test_a_code_two_umls_concepts_share_does_not_compete(contested_concords):
    """remove_overused_xrefs() also drops a code that two UMLS concepts hold, so an xref to it claims neither concept.

    With MESH:D066208 in a second concept, the olfactory tubercle no longer reaches UMLS "Olfactory tubercle", and
    only the concept's label still says that the anterior perforated substance should not have it."""
    with open(contested_concords[1], "a") as umls:
        umls.write("UMLS:C0162436\teq\tMESH:D066208\n")
    flagged = _review_contested(contested_concords)
    assert flagged[("UBERON:0018141", "FMA:61891")].reasons == {BETTER_NAMED_TERM_REASON}


@pytest.mark.unit
@pytest.mark.parametrize(
    "own_names, other_label, other_names, flagged",
    [
        ({"hair of head", "hair"}, "strand of hair", {"strand of hair", "hair"}, False),
        ({"hair of head", "hair"}, "hair", {"hair"}, True),
        ({"hair of head"}, "strand of hair", {"strand of hair", "hair"}, True),
    ],
)
def test_another_term_must_fit_the_umls_label_better(tmp_path, own_names, other_label, other_names, flagged):
    """A label match should beat an exact synonym, and an exact synonym should beat no match; a tie is not flagged.

    Otherwise every synonym two UBERON terms share would be flagged for review."""
    uberon, umls = tmp_path / UBERON, tmp_path / UMLS
    uberon.write_text("UBERON:0016446\txref\tFMA:54241\n")
    umls.write_text("UMLS:C0018494\teq\tFMA:54241\n")
    result = find_uberon_umls_joins_to_review(
        uberon,
        umls,
        set(),
        {"UBERON:0016446": own_names, "UBERON:0001037": other_names},
        {"UMLS:C0018494": {"Hair", "Hair of head"}},
        {"UBERON:0016446": "hair of head", "UBERON:0001037": other_label},
        {"UMLS:C0018494": "Hair"},
    )
    expected = JoinToReview({"UMLS:C0018494"}, {BETTER_NAMED_TERM_REASON}, {"UBERON:0001037"})
    assert result == ({("UBERON:0016446", "FMA:54241"): expected} if flagged else {})


@pytest.mark.unit
def test_dropping_the_losing_pair_settles_a_contested_concept(contested_concords):
    """Dropping either side's pair should leave the other UBERON term unopposed, and nothing to review."""
    bad_pairs = {
        frozenset(("UBERON:0000082", "FMA:7203")),
        frozenset(("UMLS:C0917714", "FMA:61891")),
        frozenset(("UBERON:0008930", "FMA:242642")),
    }
    assert _review_contested(contested_concords, bad_pairs) == {}


@pytest.mark.unit
@pytest.mark.parametrize(
    "umls_ids, reasons, others, reviewed",
    [
        ({"UMLS:C1"}, {"a"}, set(), True),
        ({"UMLS:C1"}, {"a", "b"}, {"UBERON:2"}, True),
        ({"UMLS:C3"}, {"a"}, set(), False),
        ({"UMLS:C1", "UMLS:C3"}, {"a"}, set(), False),
        ({"UMLS:C1"}, {"c"}, set(), False),
        ({"UMLS:C1"}, {"a"}, {"UBERON:2", "UBERON:3"}, False),
    ],
)
def test_a_review_covers_only_what_it_recorded(tmp_path, umls_ids, reasons, others, reviewed):
    """A reviewed row should stop covering its xref once the xref reaches a UMLS concept, is flagged for a reason, or
    competes with another UBERON term, that the row doesn't record: a UMLS release that moves a SNOMED code to another
    concept needs a new review."""
    csv_path = tmp_path / "review.csv"
    csv_path.write_text(
        "uberon_id,xref_id,umls_ids,reasons,other_uberon_ids\n"
        "UBERON:1,SNOMEDCT:1,UMLS:C1;UMLS:C2,a;b,UBERON:2\n"
        "UBERON:9,SNOMEDCT:9,UMLS:C9,a,\n"
    )
    assert read_reviewed_joins(csv_path)[("UBERON:9", "SNOMEDCT:9")].other_uberon_ids == set()
    flagged = {("UBERON:1", "SNOMEDCT:1"): JoinToReview(umls_ids, reasons, others)}
    assert find_unreviewed_joins(flagged, csv_path) == ([] if reviewed else [("UBERON:1", "SNOMEDCT:1")])


@pytest.mark.unit
def test_exact_names_leave_out_looser_synonyms(tmp_path):
    """Only labels and exact synonyms should count as a term's names: UBERON lists "lymphoid organ" as a narrow
    synonym of "hemopoietic organ", and matching on it would hide the wrong join."""
    oio = "http://www.geneontology.org/formats/oboInOwl#"
    labels, synonyms = tmp_path / "labels", tmp_path / "synonyms"
    labels.write_text("UBERON:0004177\themopoietic organ\nUBERON:0000955\tbrain\n")
    synonyms.write_text(
        f"UBERON:0004177\t{oio}hasExactSynonym\thematopoietic system organ\n"
        f"UBERON:0004177\t{oio}hasNarrowSynonym\tlymphoid organ\n"
    )
    assert read_exact_names([labels], [synonyms], {"UBERON:0004177"}) == {
        "UBERON:0004177": {"hemopoietic organ", "hematopoietic system organ"}
    }


@pytest.mark.unit
def test_review_reads_names_from_the_download_directory(named_concords, tmp_path):
    """review_uberon_umls_joins() should flag the same xrefs when it reads the names from a build's labels and
    synonyms files, matching each vocabulary's names to its own side of the concords."""
    for vocab, names in ((UBERON, _UBERON_NAMES), (UMLS, _UMLS_NAMES)):
        directory = tmp_path / "downloads" / vocab
        directory.mkdir(parents=True)
        rows = [(curie, name) for curie, curie_names in names.items() for name in sorted(curie_names)]
        (directory / "labels").write_text("".join(f"{curie}\t{name}\n" for curie, name in rows))
        (directory / "synonyms").write_text("")
    flagged = review_uberon_umls_joins(*named_concords, set(), tmp_path / "downloads")
    assert set(flagged) == {("UBERON:0003864", "SNOMEDCT:113223004"), ("UBERON:0004177", "FMA:7143")}


@pytest.mark.unit
@pytest.mark.parametrize("label, flagged", [("geniculate nucleus", True), ("obsolete geniculate nucleus", False)])
def test_obsolete_uberon_terms_do_not_compete_for_a_name(tmp_path, label, flagged):
    """An obsolete UBERON term can't be in a clique, so a UMLS concept named for one should not be flagged.

    UBERON:0012174 "obsolete geniculate nucleus" keeps "geniculate body" as an exact synonym."""
    downloads = {
        UBERON: {"UBERON:0002704": "metathalamus", "UBERON:0012174": label},
        UMLS: {"UMLS:C0017405": "Geniculate body structure"},
    }
    exact = "http://www.geneontology.org/formats/oboInOwl#hasExactSynonym"
    synonyms = {UBERON: f"UBERON:0012174\t{exact}\tgeniculate body\n", UMLS: f"UMLS:C0017405\t{exact}\tMetathalamus\n"}
    for vocab, labels in downloads.items():
        (tmp_path / vocab).mkdir()
        (tmp_path / vocab / "labels").write_text("".join(f"{curie}\t{name}\n" for curie, name in labels.items()))
        (tmp_path / vocab / "synonyms").write_text(synonyms[vocab])
    uberon, umls = tmp_path / "uberon_concord", tmp_path / "umls_concord"
    uberon.write_text("UBERON:0002704\txref\tFMA:62023\n")
    umls.write_text("UMLS:C0017405\teq\tFMA:62023\n")
    assert bool(review_uberon_umls_joins(uberon, umls, set(), tmp_path)) is flagged


@pytest.mark.unit
def test_no_join_is_both_dropped_and_kept():
    """Every row of umls-join-review.csv should record what it covers, and none should also be in
    anatomy_badxrefs.txt: a pair in both says two things about one xref, and the drop silently wins."""
    reviewed = read_reviewed_joins(get_repo_root() / "docs/sources/UBERON/umls-joins/umls-join-review.csv")
    assert reviewed
    for umls_ids, reasons, others in reviewed.values():
        assert all(umls_id.startswith(f"{UMLS}:") for umls_id in umls_ids)
        assert all(uberon_id.startswith(f"{UBERON}:") for uberon_id in others)
        assert reasons and all(reasons)
    dropped = {frozenset(pair) for pair in read_badxrefs(ANATOMY_BAD_XREFS)}
    assert [key for key in reviewed if frozenset(key) in dropped] == []


# WIKIDATA CELL RELATIONSHIPS


@pytest.mark.network
def test_build_wikidata_cell_relationships(tmp_path):
    """The Wikidata CL/UMLS SPARQL endpoint should still answer and yield usable concord rows."""
    build_wikidata_cell_relationships(str(tmp_path), str(tmp_path / "wikidata.yaml"))

    lines = (tmp_path / WIKIDATA).read_text().splitlines()
    assert len(lines) > 100, "Expected thousands of unique UMLS/CL pairs, got a near-empty concord"
    for line in lines:
        umls_curie, relation, cl_curie = line.split("\t")
        assert umls_curie.startswith(f"{UMLS}:")
        assert relation == "eq"
        assert cl_curie.startswith(f"{CL}:")
