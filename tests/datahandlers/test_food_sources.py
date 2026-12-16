"""Unit tests for the food pipeline's source handlers: src/datahandlers/foodon.py, foodb.py and artisanal_concords.py.

The fixtures in tests/data/food/ are excerpts copied verbatim from the files the pipeline downloads:

- foodon-excerpt.owl: the header and eight owl:Class blocks of FoodOn release 2026-09-20 (config.yaml:
  food.foodon_owl_url): FOODON:00002403 "food material", FOODON:00001002 "food product", FOODON:00001133
  "condiment", FOODON:00003855 "tahini", FOODON:03400361 "agency food product type", FOODON:03400356 "European
  Union agency food product type", the mirror class FOODON:03401895 "efsa food classification and description
  system for exposure assessment (efsa foodex2)" and the organism FOODON:00001155 "watermelon plant".
- Food-excerpt.csv: the header and first two foods of FooDB's Food.csv (2020-04-07), FOOD00001 "Angelica" and
  FOOD00002 "Savoy cabbage".
- foodon-umls-excerpt.sssom.tsv: the metadata header, column header and four rows of the ArtisanalConcords release
  foodon-umls.sssom.tsv at tag food-2026-12-15: the three FoodOn classes matched to UMLS:C0006619 "Cabbage -
  dietary" and FOODON:03301826 "olive oil".
"""

import pytest

from src.categories import FOOD
from src.datahandlers import artisanal_concords, foodb, foodon
from src.predicates import HAS_EXACT_SYNONYM
from tests.conftest import (
    REPO_ROOT,
    assert_concordance_file_valid,
    assert_ids_file_valid,
    assert_labels_file_valid,
    assert_synonyms_file_valid,
)

FIXTURES = REPO_ROOT / "tests" / "data" / "food"
FOODON_EXCERPT = FIXTURES / "foodon-excerpt.owl"
FOODB_EXCERPT = FIXTURES / "Food-excerpt.csv"
SSSOM_EXCERPT = FIXTURES / "foodon-umls-excerpt.sssom.tsv"
FOOD_ROOTS = ["FOODON:00001002", "FOODON:00002403"]


# FOODON


@pytest.mark.unit
def test_read_food_classes_keeps_food_branches_only():
    """Should keep the classes at or under "food product" and "food material", and leave out the EFSA FoodEx2 mirror
    class and the organism class "watermelon plant", which sits under NCBITaxon, not a food root."""
    labels, _ = foodon.read_food_classes(foodon.load_foodon(FOODON_EXCERPT), FOOD_ROOTS)
    assert labels == {
        "FOODON:00002403": "food material",
        "FOODON:00001002": "food product",
        "FOODON:00001133": "condiment",
        "FOODON:00003855": "tahini",
        "FOODON:03400361": "agency food product type",
        "FOODON:03400356": "European Union agency food product type",
    }


@pytest.mark.unit
def test_read_food_classes_keeps_synonyms_of_kept_classes_only():
    """Should keep the exact synonyms of food classes ("tahina" for tahini) and drop those of classes left out (the
    watermelon plant's "watermelon")."""
    _, synonyms = foodon.read_food_classes(foodon.load_foodon(FOODON_EXCERPT), FOOD_ROOTS)
    assert ("FOODON:00003855", "tahina") in synonyms
    assert ("FOODON:00002403", "foodstuff") in synonyms
    assert not any(curie == "FOODON:00001155" for curie, _ in synonyms)


@pytest.mark.unit
def test_read_food_classes_from_one_root():
    """Should take only the subtree of the roots given: "food product" alone excludes "food material" and the agency
    classes under it."""
    labels, _ = foodon.read_food_classes(foodon.load_foodon(FOODON_EXCERPT), ["FOODON:00001002"])
    assert set(labels) == {"FOODON:00001002", "FOODON:00001133", "FOODON:00003855"}


@pytest.mark.unit
def test_write_foodon_files(tmp_path):
    """Should write every food class to the ids file typed biolink:Food, with a label each and its exact synonyms."""
    ids, labels, synonyms = tmp_path / "FOODON", tmp_path / "labels", tmp_path / "synonyms"
    foodon.write_foodon_files(FOODON_EXCERPT, FOOD_ROOTS, ids, labels, synonyms)
    id_rows = assert_ids_file_valid(str(ids))
    assert len(id_rows) == 6
    assert {row[1] for row in id_rows} == {FOOD}
    assert {row[0] for row in assert_labels_file_valid(str(labels))} == {row[0] for row in id_rows}
    assert ["FOODON:00003855", HAS_EXACT_SYNONYM, "tahina"] in assert_synonyms_file_valid(str(synonyms))


@pytest.mark.unit
def test_write_foodon_files_refuses_an_empty_selection(tmp_path):
    """Should raise rather than write an empty ids file when no class sits under the roots given."""
    with pytest.raises(ValueError, match="No FoodOn classes"):
        foodon.write_foodon_files(
            FOODON_EXCERPT, ["FOODON:99999999"], tmp_path / "ids", tmp_path / "labels", tmp_path / "synonyms"
        )


@pytest.mark.unit
@pytest.mark.parametrize("iri", ["http://purl.obolibrary.org/obo/NCBITaxon_3654", "FOODON_00001002"])
def test_foodon_curie_rejects_other_iris(iri):
    """Should raise on an IRI that is not a FoodOn class IRI."""
    with pytest.raises(ValueError):
        foodon.foodon_curie(iri)


# FOODB


@pytest.mark.unit
def test_read_foodb_foods():
    """Should read each food's public_id as a foodb.food CURIE, labelled with its name."""
    assert foodb.read_foodb_foods(FOODB_EXCERPT) == {
        "foodb.food:FOOD00001": "Angelica",
        "foodb.food:FOOD00002": "Savoy cabbage",
    }


@pytest.mark.unit
def test_read_foodb_foods_requires_its_columns(tmp_path):
    """Should raise if Food.csv lacks a column it reads, rather than reading a different file's layout."""
    bad = tmp_path / "Food.csv"
    bad.write_text("id,name\n1,Angelica\n")
    with pytest.raises(ValueError, match="public_id"):
        foodb.read_foodb_foods(bad)


@pytest.mark.unit
def test_write_foodb_files(tmp_path):
    """Should type every food biolink:Food and label it."""
    ids, labels = tmp_path / "foodb.food", tmp_path / "labels"
    foodb.write_foodb_files(FOODB_EXCERPT, ids, labels)
    assert assert_ids_file_valid(str(ids)) == [["foodb.food:FOOD00001", FOOD], ["foodb.food:FOOD00002", FOOD]]
    assert ["foodb.food:FOOD00002", "Savoy cabbage"] in assert_labels_file_valid(str(labels))


# ARTISANAL CONCORDS


@pytest.mark.unit
def test_read_sssom_rows_skips_the_metadata_header():
    """Should yield one dict per mapping row, keyed by the column header, past the # metadata block."""
    rows = list(artisanal_concords.read_sssom_rows(SSSOM_EXCERPT))
    assert len(rows) == 4
    assert rows[0]["subject_id"] == "FOODON:00001016"
    assert rows[0]["predicate_id"] == "skos:exactMatch"


@pytest.mark.unit
def test_write_exact_match_concord(tmp_path):
    """Should write each exact match as a concord row, sorted, and its metadata."""
    concord, metadata = tmp_path / "FOODON_UMLS", tmp_path / "metadata-FOODON_UMLS.yaml"
    artisanal_concords.write_exact_match_concord(SSSOM_EXCERPT, ["FOODON", "UMLS"], concord, metadata, "url")
    assert assert_concordance_file_valid(str(concord)) == [
        ["FOODON:00001016", "skos:exactMatch", "UMLS:C0006619"],
        ["FOODON:00003406", "skos:exactMatch", "UMLS:C0006619"],
        ["FOODON:03301326", "skos:exactMatch", "UMLS:C0006619"],
        ["FOODON:03301826", "skos:exactMatch", "UMLS:C0069449"],
    ]
    assert metadata.exists()


@pytest.mark.unit
def test_write_exact_match_concord_refuses_unexpected_prefixes(tmp_path):
    """Should raise when a release names a prefix the concord does not allow, rather than glom it into Food.txt."""
    with pytest.raises(ValueError, match="UMLS:C0006619 is not one of the expected prefixes"):
        artisanal_concords.write_exact_match_concord(
            SSSOM_EXCERPT, ["FOODON", "foodb.food"], tmp_path / "c", tmp_path / "m.yaml", "url"
        )


@pytest.mark.unit
def test_write_exact_match_concord_skips_other_predicates(tmp_path):
    """Should leave a broad match out of the concord: only exact matches merge cliques. The release has none, so this
    rewrites one fixture row's predicate."""
    text = SSSOM_EXCERPT.read_text().replace(
        "FOODON:03301826\tolive oil\tskos:exactMatch", "FOODON:03301826\tolive oil\tskos:broadMatch"
    )
    sssom = tmp_path / "release.sssom.tsv"
    sssom.write_text(text)
    concord = tmp_path / "c"
    artisanal_concords.write_exact_match_concord(sssom, ["FOODON", "UMLS"], concord, tmp_path / "m.yaml", "url")
    assert "FOODON:03301826" not in concord.read_text()
    assert "FOODON:00001016" in concord.read_text()
