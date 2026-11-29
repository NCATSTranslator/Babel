"""Tests for src/createcompendia/anatomy.py."""

import pytest

from src.createcompendia import anatomy
from src.createcompendia.anatomy import build_wikidata_cell_relationships
from src.prefixes import CL, UMLS, WIKIDATA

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


@pytest.mark.unit
def test_clique_build_skips_concord_pairs_naming_a_rehomed_ncit_term(tmp_path):
    """An NCIT term another pipeline re-homes (config.yaml: anatomy_ncit_rehoming_pipelines) must not reach an anatomy
    clique through a UMLS partner, or two compendia would share it. NCIT:C13746 "Ring Finger Domain" sits in the
    CellularComponent clique of MESH:D054829 and UMLS:C1521759 in 2026jul22 through such pairs. Without the
    re-homed ids file the pair should be kept."""
    (tmp_path / "ids").write_text("MESH:D054829\tbiolink:CellularComponent\n")
    (tmp_path / "UMLS").write_text("MESH:D054829\teq\tNCIT:C13746\nMESH:D054829\teq\tUMLS:C1521759\n")
    (tmp_path / "rehomed").write_text("NCIT:C13746\tbiolink:ProteinDomain\n")
    concords, ids = [str(tmp_path / "UMLS")], [str(tmp_path / "ids")]

    dicts, _ = anatomy.compute_cliques_for_impact_report(
        concords, ids, badxrefs="", rehomed_ids=[str(tmp_path / "rehomed")]
    )
    assert "NCIT:C13746" not in dicts
    assert dicts["MESH:D054829"] == {"MESH:D054829", "UMLS:C1521759"}

    dicts, _ = anatomy.compute_cliques_for_impact_report(concords, ids, badxrefs="")
    assert "NCIT:C13746" in dicts["MESH:D054829"]
