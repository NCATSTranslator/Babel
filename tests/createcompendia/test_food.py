"""Unit tests for src/createcompendia/food.py: food's ids/UMLS, and how its curated concords become cliques.

CURIEs are real: UMLS:C0006619 "Cabbage - dietary" (T168 only), UMLS:C0069449 "olive oil" (T109 + T168, so
chemicals'), and the FoodOn classes the ArtisanalConcords release food-2026-12-15 matches to them (FOODON:00001016
"cabbage food product", FOODON:00003406 "cabbage head", FOODON:03301826 "olive oil").
"""

import pytest

from src.categories import CHEMICAL_ENTITY, FOOD
from src.createcompendia import food

CABBAGE, OLIVE_OIL = "UMLS:C0006619", "UMLS:C0069449"
CABBAGE_PRODUCT, CABBAGE_HEAD, FOODON_OLIVE_OIL = "FOODON:00001016", "FOODON:00003406", "FOODON:03301826"


@pytest.fixture
def ownership(tmp_path):
    """An ownership file giving cabbage to food and olive oil to chemicals."""
    path = tmp_path / "mesh_ownership.tsv"
    path.write_text(f"{CABBAGE}\tfood\tA1.4.3\t{FOOD}\n{OLIVE_OIL}\tchemicals\tMESH:D000069463\t{CHEMICAL_ENTITY}\n")
    return str(path)


def write_lines(path, lines):
    path.write_text("".join(line + "\n" for line in lines))
    return str(path)


@pytest.mark.unit
def test_write_umls_ids_writes_exactly_the_owned_cuis(tmp_path, ownership):
    """Food's ids/UMLS should hold the CUIs the ownership file gives food, and nothing another pipeline owns."""
    out = tmp_path / "UMLS"
    food.write_umls_ids(ownership, str(out))
    assert out.read_text() == f"{CABBAGE}\t{FOOD}\n"


@pytest.mark.unit
def test_write_umls_ids_refuses_an_ownership_file_without_food(tmp_path):
    """An ownership file built without food's semantic types gives food nothing; that should fail, not ship an empty
    ids file."""
    path = write_lines(tmp_path / "own.tsv", [f"{OLIVE_OIL}\tchemicals\tMESH:D000069463\t{CHEMICAL_ENTITY}"])
    with pytest.raises(ValueError, match="no CUIs"):
        food.write_umls_ids(path, str(tmp_path / "UMLS"))


@pytest.mark.unit
@pytest.mark.parametrize(
    "parts,dropped",
    [
        ((CABBAGE_PRODUCT, "skos:exactMatch", CABBAGE), False),
        ((FOODON_OLIVE_OIL, "skos:exactMatch", OLIVE_OIL), True),
        (("foodb.food:FOOD00002", "skos:exactMatch", CABBAGE_HEAD), False),
    ],
)
def test_foreign_umls_drop_reason(parts, dropped):
    """A pair naming a CUI food does not own should be dropped; pairs between food's own identifiers kept."""
    reason = food.foreign_umls_drop_reason(parts, frozenset({CABBAGE}))
    assert (reason is not None) == dropped


@pytest.fixture
def inputs(tmp_path, ownership):
    """ids files and one concord, shaped like the build's."""
    ids = [
        write_lines(tmp_path / "FOODON", [f"{c}\t{FOOD}" for c in (CABBAGE_PRODUCT, CABBAGE_HEAD, FOODON_OLIVE_OIL)]),
        write_lines(tmp_path / "UMLS", [f"{CABBAGE}\t{FOOD}"]),
    ]
    concords = [
        write_lines(
            tmp_path / "FOODON_UMLS",
            [
                f"{CABBAGE_PRODUCT}\tskos:exactMatch\t{CABBAGE}",
                f"{CABBAGE_HEAD}\tskos:exactMatch\t{CABBAGE}",
                f"{FOODON_OLIVE_OIL}\tskos:exactMatch\t{OLIVE_OIL}",
            ],
        )
    ]
    return concords, ids, ownership


@pytest.mark.unit
def test_cliques_join_curated_matches_and_keep_foreign_cuis_out(inputs):
    """Both cabbage classes should join the cabbage CUI in one clique; FoodOn's olive oil should stay alone, and the
    chemicals-owned olive oil CUI should not enter the food compendium."""
    concords, ids, ownership = inputs
    dicts, types = food.compute_cliques_for_impact_report(concords, ids, mesh_ownership=ownership)
    cliques = {frozenset(c) for c in dicts.values()}
    assert cliques == {frozenset({CABBAGE_PRODUCT, CABBAGE_HEAD, CABBAGE}), frozenset({FOODON_OLIVE_OIL})}
    assert OLIVE_OIL not in types


@pytest.mark.unit
def test_build_compendia_refuses_members_with_no_ids_row(tmp_path, inputs):
    """A concord naming a FoodOn class that no ids file has means the release and the pinned FoodOn have drifted, so
    the build should stop before writing Food.txt."""
    concords, ids, ownership = inputs
    ids[0] = write_lines(tmp_path / "FOODON", [f"{CABBAGE_PRODUCT}\t{FOOD}", f"{FOODON_OLIVE_OIL}\t{FOOD}"])
    with pytest.raises(ValueError, match="no ids-file row.*FOODON:00003406"):
        food.build_compendia(concords, [], ids, "icRDF.tsv", mesh_ownership=ownership)


@pytest.mark.unit
def test_foreign_umls_drop_reason_drops_identifiers_owned_elsewhere():
    """A pair naming any identifier the ownership file gives another pipeline (taxon's MeSH records with an NCBI
    Taxon registry number) should be dropped too, not only foreign CUIs."""
    parts = ("UMLS:C0006619", "skos:exactMatch", "MESH:C000626778")
    assert food.foreign_umls_drop_reason(parts, frozenset({CABBAGE}), frozenset({"MESH:C000626778"})) is not None
    assert food.foreign_umls_drop_reason(parts, frozenset({CABBAGE})) is None
