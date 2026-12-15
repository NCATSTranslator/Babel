"""Unit tests for src/model/concords.py.

Sections:

- ``# --- find_overused_xref_targets ---`` checks the overuse detection that backs
  ``babel-overused-xrefs`` and mirrors ``remove_overused_xrefs``'s 2+ subject rule.
- ``# --- load_mrconso_labels ---`` checks the MRCONSO fallback used to label the
  classification vocabularies (ICD-10, SNOMED) Babel references but never ingests.
- ``# --- find_unknown_prefixes ---`` checks the prefix report behind
  ``babel-check-concords --prefixes``.
"""

import pytest

from src.model.concords import (
    OverusedTarget,
    UnknownPrefix,
    find_overused_xref_targets,
    find_unknown_prefixes,
    known_curie_prefixes,
    load_mrconso_labels,
)
from src.model.intermediates import MalformedConcordRowError, scan_concord_lines

# --- find_overused_xref_targets ---


def _write_concord(path, rows):
    path.write_text("".join(f"{s}\txref\t{o}\n" for s, o in rows))
    return str(path)


@pytest.mark.unit
def test_finds_targets_claimed_by_multiple_subjects(tmp_path):
    """A target claimed by 2+ subjects is reported with all its subjects; a 1:1 target is not.

    The rows are the real shape from intermediate/disease/concords/DOID: three hereditary spastic
    paraplegia terms all citing ICD10:G11.4, each with its own MIM code.
    """
    concord = _write_concord(
        tmp_path / "DOID",
        [
            ("DOID:0110764", "ICD10:G11.4"),
            ("DOID:0110764", "MIM:604360"),
            ("DOID:0110782", "ICD10:G11.4"),
            ("DOID:0110782", "MIM:610250"),
            ("DOID:2476", "ICD10:G11.4"),
        ],
    )

    overused = find_overused_xref_targets(concord)

    assert [o.target for o in overused] == ["ICD10:G11.4"]
    assert overused[0].subjects == {"DOID:0110764", "DOID:0110782", "DOID:2476"}
    assert overused[0].subject_count == 3
    assert overused[0].prefix == "ICD10"


@pytest.mark.unit
def test_sorted_most_claimed_first_then_by_target(tmp_path):
    """Ordering must be deterministic so a regenerated CSV diffs cleanly."""
    concord = _write_concord(
        tmp_path / "DOID",
        [
            ("DOID:1", "ICD10:B"),
            ("DOID:2", "ICD10:B"),
            ("DOID:1", "ICD10:A"),
            ("DOID:2", "ICD10:A"),
            ("DOID:3", "ICD10:A"),
        ],
    )

    assert [o.target for o in find_overused_xref_targets(concord)] == ["ICD10:A", "ICD10:B"]


@pytest.mark.unit
def test_repeated_row_is_one_subject(tmp_path):
    """The same subject asserting a target twice is not overuse -- subjects are a set."""
    concord = _write_concord(tmp_path / "DOID", [("DOID:1", "ICD10:A"), ("DOID:1", "ICD10:A")])

    assert find_overused_xref_targets(concord) == []


@pytest.mark.unit
def test_min_subjects_is_configurable(tmp_path):
    """--min-subjects raises the bar above remove_overused_xrefs' default of 2."""
    concord = _write_concord(tmp_path / "DOID", [("DOID:1", "ICD10:A"), ("DOID:2", "ICD10:A")])

    assert [o.target for o in find_overused_xref_targets(concord, min_subjects=2)] == ["ICD10:A"]
    assert find_overused_xref_targets(concord, min_subjects=3) == []


@pytest.mark.unit
def test_target_prefixes_restricts_to_the_named_prefixes(tmp_path):
    """--target-prefixes with --min-subjects 1 enumerates every row targeting those namespaces,
    which is how a categorical prefix exclusion (DOID's ICD rows) is written out for review.
    Prefixes are matched case-insensitively, hence the lower-case argument here."""
    concord = _write_concord(
        tmp_path / "DOID",
        [("DOID:0110764", "ICD10:G11.4"), ("DOID:0110764", "MIM:604360"), ("DOID:2476", "ICD10:G11.4")],
    )

    icd_only = find_overused_xref_targets(concord, min_subjects=1, target_prefixes=["icd10"])
    assert [o.target for o in icd_only] == ["ICD10:G11.4"]

    # Without the restriction the 1:1 MIM row is reported too.
    assert [o.target for o in find_overused_xref_targets(concord, min_subjects=1)] == ["ICD10:G11.4", "MIM:604360"]


@pytest.mark.unit
def test_malformed_row_raises(tmp_path):
    """A row that is not exactly three tab-separated columns must raise, not be mis-parsed."""
    concord = tmp_path / "DOID"
    concord.write_text("DOID:1\tICD10:A\n")

    with pytest.raises(MalformedConcordRowError, match="not a valid concord row"):
        find_overused_xref_targets(str(concord))


# --- load_mrconso_labels ---

# Rows copied verbatim from babel_downloads/UMLS/MRCONSO.RRF (UMLS 2026AA) for G11.4 "Hereditary
# spastic paraplegia", plus the Dutch row that beat the English one before the language filter
# existed, and an obsolete SNOMED row (SUPPRESS=O) that must not be used as a label.
_MRCONSO_ROWS = [
    "C0037773|ENG|P|L0037773|VCW|S0377908|N|A17774363|||G11.4|ICD10CM|PT|G11.4|Hereditary spastic paraplegia|4|N||",
    "C0751337|ENG|P|L1500000|PF|S1500000|N|A15000000|||558|ORPHANET|PT|558|Marfan syndrome|0|N||",
    "C0024796|ENG|P|L1600000|PF|S1600000|N|A16000000|||154700|OMIM|PT|154700|MARFAN SYNDROME; MFS|0|N||",
    "C0037773|ENG|P|L0037773|VCW|S0377908|N|A20097855|||G11.4|ICD10CM|AB|G11.4|Hereditary spastic paraplegia|4|Y||",
    "C0037773|DUT|P|L1000000|PF|S1000000|N|A10000000|||G11.4|ICD10DUT|PT|G11.4|Hereditaire spastische paraplegie|3|N||",
    "C0037773|ENG|S|L0037773|PF|S0377908|N|A22000000|166113012|267692008||SNOMEDCT_US|OAS|267692008|Hereditary spastic paraplegia|9|O||",
]


@pytest.fixture
def mrconso(tmp_path):
    path = tmp_path / "MRCONSO.RRF"
    path.write_text("".join(f"{row}\n" for row in _MRCONSO_ROWS))
    return str(path)


@pytest.mark.unit
def test_resolves_icd10_curie_against_icd10cm_sab(mrconso):
    """ICD10:G11.4 must match SAB=ICD10CM: the prefix is a token-prefix of the SAB, not equal to
    it, which is the whole reason this is a heuristic rather than a lookup table."""
    assert load_mrconso_labels(mrconso, {"ICD10:G11.4"}) == {"ICD10:G11.4": "Hereditary spastic paraplegia"}


@pytest.mark.unit
def test_non_english_rows_are_ignored(mrconso):
    """MRCONSO is multilingual and the Dutch row sorts no worse than the English one on TTY, so
    without the language filter it can win. Regression guard: the first generated CSV was Dutch."""
    labels = load_mrconso_labels(mrconso, {"ICD10:G11.4"})

    assert labels["ICD10:G11.4"] == "Hereditary spastic paraplegia"
    assert load_mrconso_labels(mrconso, {"ICD10:G11.4"}, language="DUT") == {
        "ICD10:G11.4": "Hereditaire spastische paraplegie"
    }


@pytest.mark.unit
def test_obsolete_rows_do_not_supply_a_label(mrconso):
    """DOID xrefs retired SNOMED concepts whose only MRCONSO strings are SUPPRESS=O. An empty
    cell is more honest than an obsolete string presented as the current label."""
    assert load_mrconso_labels(mrconso, {"SNOMEDCT_US_2025_09_01:267692008"}) == {}


@pytest.mark.unit
def test_unknown_curie_yields_no_entry(mrconso):
    """A CURIE MRCONSO has nothing for is simply absent, not an empty string."""
    assert load_mrconso_labels(mrconso, {"ICD10:Z99.9"}) == {}


@pytest.mark.unit
def test_lower_case_prefix_matches_an_upper_case_sab(mrconso):
    """A concord's prefix need not be spelled like the SAB: MONDO and HP emit `orphanet:558`.

    Matching case-sensitively left every Orphanet row in the audit unlabelled -- and only on a
    case-sensitive filesystem, so it looked fine on a developer's Mac and blank on the cluster.
    """
    assert load_mrconso_labels(mrconso, {"orphanet:558"}) == {"orphanet:558": "Marfan syndrome"}


@pytest.mark.unit
def test_mim_prefix_resolves_against_the_omim_sab(mrconso):
    """`MIM:` is a spelling of OMIM (issue #321) that no SAB starts with, so the startswith()
    heuristic alone can never match it -- this is why _SAB_ALIASES exists."""
    assert load_mrconso_labels(mrconso, {"MIM:154700"}) == {"MIM:154700": "MARFAN SYNDROME; MFS"}


@pytest.mark.unit
def test_ordo_curie_resolves_against_the_orphanet_sab(mrconso):
    """Babel writes Orphanet as Biolink does, `ORDO:Orphanet_558`, which is CODE 558 under SAB=ORPHANET."""
    assert load_mrconso_labels(mrconso, {"ORDO:Orphanet_558"}) == {"ORDO:Orphanet_558": "Marfan syndrome"}


@pytest.mark.unit
def test_overused_target_prefix_preserves_case():
    """The audit's target_prefix column must echo the CURIE, not an upper-cased version of it."""
    assert OverusedTarget(target="orphanet:558", subjects={"DOID:1", "DOID:2"}).prefix == "orphanet"
    assert OverusedTarget(target="no-colon", subjects={"DOID:1"}).prefix == ""


# --- find_unknown_prefixes ---


@pytest.mark.unit
def test_known_prefixes_add_babels_own_to_biolinks():
    """Should accept a prefix only src/prefixes.py defines (icd11 is missing from Biolink's prefix map)."""
    known = known_curie_prefixes(["UBERON"])
    assert {"UBERON", "icd11", "SNOMEDCT"} <= known


@pytest.mark.unit
def test_unknown_prefixes_are_listed_with_a_case_hint():
    """Should list only unknown prefixes, subjects first and then by row count, and name the known
    prefix an unknown one differs from only in case."""
    lines = [
        "UBERON:1\txref\tSCTID:1\n",
        "UBERON:2\txref\tSCTID:2\n",
        "UBERON:3\txref\tsnomedct:3\n",
        "UBERON:4\txref\tSNOMEDCT:4\n",
        "NOPE:5\txref\tSNOMEDCT:5\n",
    ]
    scan = scan_concord_lines(lines, "UBERON", count_prefixes=True)
    assert find_unknown_prefixes(scan, frozenset({"UBERON", "SNOMEDCT"})) == [
        UnknownPrefix("subject", "NOPE", 1, "NOPE:5"),
        UnknownPrefix("object", "SCTID", 2, "SCTID:1"),
        UnknownPrefix("object", "snomedct", 1, "snomedct:3", case_variant_of="SNOMEDCT"),
    ]
