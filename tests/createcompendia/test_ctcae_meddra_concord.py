"""Unit tests for the CTCAE -> MedDRA concord: build_ctcae_meddra_concord() in src/createcompendia/diseasephenotype.py
and the NCIt MedDRA map file it reads (src/datahandlers/ncit.py).

Every map row below is copied verbatim from the file fetch_meddra_maps() wrote from UberGraph on 2026-12-16
(babel_downloads/NCIT/meddra_maps.tsv); the NCIt code in each row is the record to re-derive it from.
"""

import pytest
import yaml

from src.createcompendia.diseasephenotype import build_ctcae_meddra_concord
from src.datahandlers.ncit import MEDDRA_MAP_COLUMNS, get_ncit_curie_from_iri, read_meddra_maps
from tests.conftest import assert_concordance_file_valid

HEADER = "\t".join(MEDDRA_MAP_COLUMNS)

# NCIT:C55060 "Hypertension, CTCAE" and NCIT:C221343 "Hypertension, CTCAE 6.0": two versions of one CTCAE term.
HYPERTENSION_CTCAE = "NCIT:C55060\tHypertension, CTCAE\tHas Synonym\tLLT\t10020772\tHypertension\t20.1"
HYPERTENSION_CTCAE_6 = "NCIT:C221343\tHypertension, CTCAE 6.0\tHas Synonym\tLLT\t10020772\tHypertension\t28.0"
# NCIT:C54996, one severity grade of NCIT:C55060, mapped to the same MedDRA code.
GRADE_1_HYPERTENSION = "NCIT:C54996\tGrade 1 Hypertension, CTCAE\tHas Synonym\tLLT\t10020772\tHypertension\t20.1"
# NCIT:C3117, plain NCIt hypertension: not a CTCAE term, so not this concord's to place.
HYPERTENSION_PLAIN = "NCIT:C3117\tHypertension\tHas Synonym\tLLT\t10020772\tHypertension\t18.1"
# NCIT:C146680, one MedDRA code listed under two MedDRA versions.
PENILE_PAIN_20 = "NCIT:C146680\tPenile Pain, CTCAE\tHas Synonym\tLLT\t10034310\tPenile pain\t20.1"
PENILE_PAIN_28 = "NCIT:C146680\tPenile Pain, CTCAE\tHas Synonym\tLLT\t10034310\tPenile pain\t28.0"
# NCIT:C143323, a CTCAE catch-all mapped to a MedDRA system organ class.
OTHER_SPECIFY = (
    "NCIT:C143323\tBlood and Lymphatic System Disorders - Other, Specify, CTCAE\tHas Synonym\tLLT\t10005329\t"
    "Blood and lymphatic system disorders - Other, specify\t20.1"
)
# NCIT:C111853, a "Narrower Than" map, which is not an equivalence.
NARROWER_THAN = (
    "NCIT:C111853\tSudden Unexplained Infant Death\tNarrower Than\tLLT\t10042436\tSudden death unexplained\t18.1"
)


def run_concord(tmp_path, map_rows, ncit_ids):
    """Write ``map_rows`` and ``ncit_ids`` to files, build the concord, and return (rows, metadata counts)."""
    maps = tmp_path / "meddra_maps.tsv"
    maps.write_text("\n".join([HEADER, *map_rows]) + "\n")
    ids = tmp_path / "NCIT"
    ids.write_text("".join(f"{curie}\tbiolink:PhenotypicFeature\n" for curie in ncit_ids))
    outfile, metadata = tmp_path / "CTCAE", tmp_path / "metadata-CTCAE.yaml"
    build_ctcae_meddra_concord(str(maps), str(ids), str(outfile), str(metadata))
    rows = [tuple(row) for row in assert_concordance_file_valid(str(outfile))] if outfile.stat().st_size else []
    return rows, yaml.safe_load(metadata.read_text())["counts"]


# BUILD_CTCAE_MEDDRA_CONCORD


@pytest.mark.unit
def test_every_version_of_a_ctcae_term_is_concorded_to_its_meddra_code(tmp_path):
    """Both versions of "Hypertension, CTCAE" should be paired with MEDDRA:10020772, so they share its clique."""
    rows, _ = run_concord(tmp_path, [HYPERTENSION_CTCAE, HYPERTENSION_CTCAE_6], ["NCIT:C55060", "NCIT:C221343"])
    assert rows == [("NCIT:C221343", "eq", "MEDDRA:10020772"), ("NCIT:C55060", "eq", "MEDDRA:10020772")]


@pytest.mark.unit
def test_grade_other_specify_and_non_ctcae_terms_are_left_out(tmp_path):
    """A grade term, an "Other, Specify" catch-all, a plain NCIt term and a "Narrower Than" map should not be written;
    the first two should be counted in the metadata."""
    terms = ["NCIT:C55060", "NCIT:C54996", "NCIT:C3117", "NCIT:C143323", "NCIT:C111853"]
    rows, counts = run_concord(
        tmp_path,
        [HYPERTENSION_CTCAE, GRADE_1_HYPERTENSION, HYPERTENSION_PLAIN, OTHER_SPECIFY, NARROWER_THAN],
        terms,
    )
    assert rows == [("NCIT:C55060", "eq", "MEDDRA:10020772")]
    assert counts["skipped_grade_terms"] == 1
    assert counts["skipped_other_specify_terms"] == 1


@pytest.mark.unit
def test_one_code_under_two_meddra_versions_is_written_once(tmp_path):
    """NCIt lists MEDDRA:10034310 for "Penile Pain, CTCAE" under MedDRA 20.1 and 28.0; that is one row, not two,
    and not an ambiguous mapping."""
    rows, counts = run_concord(tmp_path, [PENILE_PAIN_20, PENILE_PAIN_28], ["NCIT:C146680"])
    assert rows == [("NCIT:C146680", "eq", "MEDDRA:10034310")]
    assert counts["skipped_mapped_to_several_meddra_codes"] == []


@pytest.mark.unit
def test_term_mapped_to_two_meddra_codes_is_left_out_and_listed(tmp_path):
    """A CTCAE term mapped to two different MedDRA codes would bridge their cliques, so it should be skipped and
    named in the metadata. No real term does this; the second row is NCIT:C55060's, with Penile Pain's code."""
    second_code = HYPERTENSION_CTCAE.replace("10020772\tHypertension", "10034310\tPenile pain")
    rows, counts = run_concord(tmp_path, [HYPERTENSION_CTCAE, second_code], ["NCIT:C55060"])
    assert rows == []
    assert counts["skipped_mapped_to_several_meddra_codes"] == ["NCIT:C55060"]


@pytest.mark.unit
def test_term_missing_from_ncit_ids_is_left_out_and_listed(tmp_path):
    """A CTCAE term the pipeline's ids/NCIT does not hold should not be introduced by this concord."""
    rows, counts = run_concord(tmp_path, [HYPERTENSION_CTCAE, HYPERTENSION_CTCAE_6], ["NCIT:C55060"])
    assert rows == [("NCIT:C55060", "eq", "MEDDRA:10020772")]
    assert counts["skipped_not_in_ncit_ids"] == ["NCIT:C221343"]


# NCIT MEDDRA MAP FILE


@pytest.mark.unit
def test_read_meddra_maps_rejects_a_changed_header(tmp_path):
    """A map file whose header is not MEDDRA_MAP_COLUMNS should raise rather than be read by position."""
    maps = tmp_path / "meddra_maps.tsv"
    maps.write_text("ncit\tlabel\n" + HYPERTENSION_CTCAE + "\n")
    with pytest.raises(ValueError, match="expected header"):
        read_meddra_maps(str(maps))


@pytest.mark.unit
def test_get_ncit_curie_from_iri():
    """An NCIt OBO IRI should become an NCIT CURIE; any other IRI should raise."""
    assert get_ncit_curie_from_iri("http://purl.obolibrary.org/obo/NCIT_C55060") == "NCIT:C55060"
    with pytest.raises(ValueError):
        get_ncit_curie_from_iri("http://purl.obolibrary.org/obo/MONDO_0005044")
