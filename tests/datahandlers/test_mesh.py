"""Unit tests for src/datahandlers/mesh/__init__.py

Tests cover:
  - write_ids() parameter validation
  - write_ids() SCR filtering logic, and its NCBI Taxon registry number rule (#1240) (mock-based)
  - Mesh.get_scr_terms_mapped_to_trees() (inline pyoxigraph store)
  - normalize_mesh_nt() on per-year MeSH RDF (fixture copied from mesh2026.nt)
  - read_mesh_xml_registry() and pull_mesh_registry() on MeSH XML (fixtures copied from desc2026.gz / supp2026.gz)
  - write_mesh_registry() / read_mesh_registry() and mesh_registry_sources(), and their same-year check
  - fetch_mesh_nt()'s checksum handling and atomic writes, fetch_mesh_xml_dir()'s choice, and how a download
    treats NLM's redirect for a missing file, and how Last-Modified is recorded (mocked HTTPS)
  - that the configured mesh_year is published on NLM's download site (network)
"""

import gzip
import hashlib
import json
import shutil
import time
import urllib.error
from unittest.mock import MagicMock, patch

import pyoxigraph
import pytest

from src.categories import CHEMICAL_ENTITY, NUCLEIC_ACID_ENTITY, ORGANISM_TAXON, PROTEIN
from src.datahandlers.mesh import (
    Mesh,
    MeshFileMissing,
    _check_mesh_url,
    _last_modified_utc,
    _open_mesh_url,
    _retrieve_mesh_url,
    fetch_mesh_nt,
    fetch_mesh_xml_dir,
    mesh_rdf_location,
    mesh_registry_sources,
    normalize_mesh_nt,
    parse_sha1_file,
    pull_mesh_registry,
    pull_mesh_xml,
    read_mesh_rdf_year,
    read_mesh_registry,
    read_mesh_xml_registry,
    write_ids,
    write_mesh_registry,
)
from src.datahandlers.mesh.tree_numbers import ScrTypeRule
from src.util import get_config, get_repo_root
from tests.datahandlers.conftest import make_graph_from_store, nn, quad

_MESH_NS = "http://id.nlm.nih.gov/mesh/"
_MESHV_NS = "http://id.nlm.nih.gov/mesh/vocab#"


def _mesh(local: str) -> pyoxigraph.NamedNode:
    return nn(f"{_MESH_NS}{local}")


def _meshv(local: str) -> pyoxigraph.NamedNode:
    return nn(f"{_MESHV_NS}{local}")


def _make_test_store() -> pyoxigraph.Store:
    """Return an in-memory Store with a small set of known MeSH-like triples.

    Fixture summary
    ---------------
    C000001 --mappedTo--> D12345 --treeNumber--> D12.776.123
                                   D12.776.123 --parentTreeNumber--> D12.776

    C000002 --preferredMappedTo--> D05678 --treeNumber--> D05.500.123
                                    D05.500.123 --parentTreeNumber--> D05.500
                                    D05.500     --parentTreeNumber--> D05

    C000003 --mappedTo--> D23456 --treeNumber--> D23.123
                                   D23.123 --parentTreeNumber--> D23

    C000004 --mappedTo--> D12345 and --preferredMappedTo--> D23456
    C000005 --mappedTo--> D12345 and --mappedTo--> D23456Q000031, a descriptor with a qualifier
    """
    store = pyoxigraph.Store()
    mapped_to = _meshv("mappedTo")
    preferred_mapped_to = _meshv("preferredMappedTo")
    tree_number = _meshv("treeNumber")
    parent_tree = _meshv("parentTreeNumber")

    triples = [
        # C000001 under D12.776 (one hop)
        quad(_mesh("C000001"), mapped_to, _mesh("D12345")),
        quad(_mesh("D12345"), tree_number, _mesh("D12.776.123")),
        quad(_mesh("D12.776.123"), parent_tree, _mesh("D12.776")),
        # C000002 under D05 (two hops via D05.500)
        quad(_mesh("C000002"), preferred_mapped_to, _mesh("D05678")),
        quad(_mesh("D05678"), tree_number, _mesh("D05.500.123")),
        quad(_mesh("D05.500.123"), parent_tree, _mesh("D05.500")),
        quad(_mesh("D05.500"), parent_tree, _mesh("D05")),
        # C000003 under D23 only (not protein)
        quad(_mesh("C000003"), mapped_to, _mesh("D23456")),
        quad(_mesh("D23456"), tree_number, _mesh("D23.123")),
        quad(_mesh("D23.123"), parent_tree, _mesh("D23")),
        # C000004 and C000005 under both D12.776 and D23
        quad(_mesh("C000004"), mapped_to, _mesh("D12345")),
        quad(_mesh("C000004"), preferred_mapped_to, _mesh("D23456")),
        quad(_mesh("C000005"), mapped_to, _mesh("D12345")),
        quad(_mesh("C000005"), mapped_to, _mesh("D23456Q000031")),
    ]
    for triple in triples:
        store.add(triple)
    return store


# ---------------------------------------------------------------------------
# Group 1: write_ids() parameter validation
# ---------------------------------------------------------------------------


def _registry_file(tmp_path, rows=("MESH:D000068877\t8A1O1M485B",)):
    """Write a rule get_mesh_registry-style TSV of ``rows`` and return its path. The default has no txid rows."""
    path = tmp_path / "registry.tsv"
    path.write_text("".join(f"{row}\n" for row in rows))
    return path


@pytest.mark.unit
def test_write_ids_raises_when_both_scr_params_set(tmp_path):
    outfile = str(tmp_path / "out.txt")
    with pytest.raises(ValueError, match="cannot both be set"):
        write_ids(
            {},
            outfile,
            scr_exclude_trees=["D05"],
            scr_include_trees=["D12.776"],
            pipeline="chemicals",
            mesh_registry=_registry_file(tmp_path),
        )


# ---------------------------------------------------------------------------
# Group 2: write_ids() filtering logic (Mesh mocked)
# ---------------------------------------------------------------------------


def _make_mock_mesh(
    tree_map: dict[str, list[str]],
    scr_chemical_terms: list[str],
    scr_mapped_to_trees: dict[tuple, set[str]] | None = None,
) -> MagicMock:
    """Return a configured MagicMock for the Mesh instance.

    tree_map: treenum → list of CURIE strings returned by get_terms_in_tree
    scr_chemical_terms: list returned by get_terms_with_type("SCR_Chemical")
    scr_mapped_to_trees: mapping of frozenset(top_treenums) → set of CURIEs
    """
    mock = MagicMock()
    mock.get_terms_in_tree.side_effect = lambda t: tree_map.get(t, [])
    mock.get_terms_with_type.return_value = scr_chemical_terms

    if scr_mapped_to_trees is not None:

        def _mapped(trees):
            return scr_mapped_to_trees.get(tuple(sorted(trees)), set())

        mock.get_scr_terms_mapped_to_trees.side_effect = _mapped

    return mock


@pytest.mark.unit
@patch("src.datahandlers.mesh.Mesh")
def test_write_ids_scr_exclude_trees_removes_protein_scrs(mock_cls, tmp_path):
    mock_mesh = _make_mock_mesh(
        tree_map={"D02": ["MESH:D000002"]},
        scr_chemical_terms=["MESH:C000001", "MESH:C000002"],
        scr_mapped_to_trees={("D05",): {"MESH:C000001"}},
    )
    mock_cls.return_value = mock_mesh
    outfile = str(tmp_path / "out.txt")

    write_ids(
        {"D02": CHEMICAL_ENTITY},
        outfile,
        order=["EXCLUDE", CHEMICAL_ENTITY],
        extra_vocab={"SCR_Chemical": CHEMICAL_ENTITY},
        scr_exclude_trees=["D05"],
        pipeline="chemicals",
        mesh_registry=_registry_file(tmp_path),
    )

    content = open(outfile).read()
    assert "MESH:D000002" in content
    assert "MESH:C000002" in content
    assert "MESH:C000001" not in content


@pytest.mark.unit
@patch("src.datahandlers.mesh.Mesh")
def test_write_ids_scr_include_trees_keeps_only_protein_scrs(mock_cls, tmp_path):
    include_trees = ["D05", "D08", "D12.776"]
    mock_mesh = _make_mock_mesh(
        tree_map={"D12.776": ["MESH:D000001"]},
        scr_chemical_terms=["MESH:C000001", "MESH:C000002"],
        scr_mapped_to_trees={tuple(sorted(include_trees)): {"MESH:C000001"}},
    )
    mock_cls.return_value = mock_mesh
    outfile = str(tmp_path / "out.txt")

    write_ids(
        {"D12.776": PROTEIN},
        outfile,
        order=[PROTEIN],
        extra_vocab={"SCR_Chemical": PROTEIN},
        scr_include_trees=include_trees,
        pipeline="protein",
        mesh_registry=_registry_file(tmp_path),
    )

    content = open(outfile).read()
    assert "MESH:D000001" in content
    assert "MESH:C000001" in content
    assert "MESH:C000002" not in content


@pytest.mark.unit
@pytest.mark.parametrize(
    "pipeline, tree_args, reviewed_args, expected",
    [
        ("chemicals", {"scr_exclude_trees": ["D12.776"]}, {"scrs_taken": {"MESH:C115990"}}, {"C115990", "C000002"}),
        ("protein", {"scr_include_trees": ["D12.776"]}, {"scrs_ceded": {"MESH:C115990"}}, {"C018271"}),
        ("protein", {"scr_include_trees": ["D12.776"]}, {"scrs_taken": {"MESH:C000002"}}, None),
        ("taxon", {}, {"scrs_ceded": {"MESH:C115990"}}, {"C018271", "C000002"}),
    ],
)
@patch("src.datahandlers.mesh.Mesh")
def test_write_ids_reviewed_scrs_override_the_tree_mapping(
    mock_cls, tmp_path, pipeline, tree_args, reviewed_args, expected
):
    """An SCR in scrs_taken should be written even though the trees it is mapped to exclude it, and one in scrs_ceded
    left out even though they include it, whichever way the pipeline gates its SCRs (#567). C115990 and C018271 are
    mapped to D12.776 here, C000002 is not; ``None`` stands for all three."""
    mock_cls.return_value = _make_mock_mesh(
        tree_map={},
        scr_chemical_terms=["MESH:C115990", "MESH:C018271", "MESH:C000002"],
        scr_mapped_to_trees={("D12.776",): {"MESH:C115990", "MESH:C018271"}},
    )
    outfile = tmp_path / "out.txt"

    write_ids(
        {},
        outfile,
        order=["EXCLUDE", PROTEIN],
        extra_vocab={"SCR_Chemical": PROTEIN},
        pipeline=pipeline,
        mesh_registry=_registry_file(tmp_path, rows=("MESH:D000068877\t8A1O1M485B",)),
        **tree_args,
        **reviewed_args,
    )

    written = {line.split("\t")[0].removeprefix("MESH:") for line in outfile.read_text().splitlines()}
    assert written == (expected or {"C115990", "C018271", "C000002"})


@pytest.mark.unit
@patch("src.datahandlers.mesh.Mesh")
def test_write_ids_scr_type_rules_change_the_type_but_not_which_scrs_are_written(mock_cls, tmp_path):
    """An SCR a ScrTypeRule matches, by its descriptors or by name, should get the rule's type instead of extra_vocab's.
    One the pipeline excludes should stay out though a rule names it, and the first of two matching rules should win."""
    mock_mesh = _make_mock_mesh(
        tree_map={},
        scr_chemical_terms=["MESH:C000001", "MESH:C000002", "MESH:C000003", "MESH:C000004"],
        scr_mapped_to_trees={("D12.776",): {"MESH:C000004"}},
    )
    mock_mesh.get_scr_terms_mapped_only_to_trees.side_effect = lambda trees, except_trees: (
        {"MESH:C000001"} if (trees, except_trees) == (("D13.444",), ("D13.444.308.135",)) else set()
    )
    mock_cls.return_value = mock_mesh
    outfile = tmp_path / "out.txt"

    write_ids(
        {},
        outfile,
        order=["EXCLUDE", NUCLEIC_ACID_ENTITY, CHEMICAL_ENTITY],
        extra_vocab={"SCR_Chemical": CHEMICAL_ENTITY},
        scr_exclude_trees=["D12.776"],
        pipeline="chemicals",
        mesh_registry=_registry_file(tmp_path),
        scr_type_rules=(
            ScrTypeRule(NUCLEIC_ACID_ENTITY, ("D13.444",), ("D13.444.308.135",), ("MESH:C000002", "MESH:C000004")),
            ScrTypeRule(CHEMICAL_ENTITY, ("D05",), scrs=("MESH:C000002",)),
        ),
    )

    assert dict(line.split("\t") for line in outfile.read_text().splitlines()) == {
        "MESH:C000001": NUCLEIC_ACID_ENTITY,
        "MESH:C000002": NUCLEIC_ACID_ENTITY,
        "MESH:C000003": CHEMICAL_ENTITY,
    }


@pytest.mark.unit
@patch("src.datahandlers.mesh.Mesh")
def test_write_ids_default_includes_all_scr_terms(mock_cls, tmp_path):
    mock_mesh = _make_mock_mesh(
        tree_map={"D02": ["MESH:D000002"]},
        scr_chemical_terms=["MESH:C000001", "MESH:C000002"],
    )
    mock_cls.return_value = mock_mesh
    outfile = str(tmp_path / "out.txt")

    write_ids(
        {"D02": CHEMICAL_ENTITY},
        outfile,
        order=[CHEMICAL_ENTITY],
        extra_vocab={"SCR_Chemical": CHEMICAL_ENTITY},
        pipeline="chemicals",
        mesh_registry=_registry_file(tmp_path),
    )

    content = open(outfile).read()
    assert "MESH:D000002" in content
    assert "MESH:C000001" in content
    assert "MESH:C000002" in content
    mock_mesh.get_scr_terms_mapped_to_trees.assert_not_called()


@pytest.mark.unit
@patch("src.datahandlers.mesh.Mesh")
def test_write_ids_exclude_flag_suppresses_term_from_output(mock_cls, tmp_path):
    mock_mesh = _make_mock_mesh(
        tree_map={"D02": ["MESH:D000002"], "D05": ["MESH:D000005"]},
        scr_chemical_terms=["MESH:C000001", "MESH:C000002"],
        scr_mapped_to_trees={("D05",): {"MESH:C000001"}},
    )
    mock_cls.return_value = mock_mesh
    outfile = str(tmp_path / "out.txt")

    write_ids(
        {"D02": CHEMICAL_ENTITY, "D05": "EXCLUDE"},
        outfile,
        order=["EXCLUDE", CHEMICAL_ENTITY],
        extra_vocab={"SCR_Chemical": CHEMICAL_ENTITY},
        scr_exclude_trees=["D05"],
        pipeline="chemicals",
        mesh_registry=_registry_file(tmp_path),
    )

    content = open(outfile).read()
    assert "MESH:D000002" in content
    assert "MESH:C000002" in content
    assert "MESH:D000005" not in content  # in D05 tree → EXCLUDE
    assert "MESH:C000001" not in content  # mapped to D05 → EXCLUDE


@pytest.mark.unit
@pytest.mark.parametrize("pipeline", ["anatomy", "chemicals", "disease", "protein"])
@patch("src.datahandlers.mesh.Mesh")
def test_write_ids_leaves_ncbitaxon_records_to_taxon(mock_cls, tmp_path, pipeline):
    """A record with an NCBI Taxon registry number should be left out of every pipeline's ids/MESH but taxon's,
    even when it sits in that pipeline's own tree (#1240): write_ids() decides this for all five."""
    mock_cls.return_value = _make_mock_mesh(tree_map={"A01": ["MESH:D000001", "MESH:D000002"]}, scr_chemical_terms=[])
    outfile = tmp_path / "out.txt"
    registry = _registry_file(tmp_path, ["MESH:D000002\ttxid9606", "MESH:D000001\t8A1O1M485B"])
    write_ids({"A01": CHEMICAL_ENTITY}, outfile, order=[CHEMICAL_ENTITY], pipeline=pipeline, mesh_registry=registry)
    assert outfile.read_text() == f"MESH:D000001\t{CHEMICAL_ENTITY}\n"


@pytest.mark.unit
@patch("src.datahandlers.mesh.Mesh")
def test_write_ids_adds_ncbitaxon_records_to_taxon(mock_cls, tmp_path):
    """Taxon's ids/MESH should gain every record with an NCBI Taxon registry number, whatever its tree or record
    class, typed OrganismTaxon (#1240)."""
    mock_cls.return_value = _make_mock_mesh(tree_map={"B04": ["MESH:D000003"]}, scr_chemical_terms=[])
    outfile = tmp_path / "out.txt"
    registry = _registry_file(tmp_path, ["MESH:C000626778\ttxid12138", "MESH:D000001\t8A1O1M485B"])
    write_ids({"B04": ORGANISM_TAXON}, outfile, order=[ORGANISM_TAXON], pipeline="taxon", mesh_registry=registry)
    assert sorted(outfile.read_text().splitlines()) == [
        f"MESH:C000626778\t{ORGANISM_TAXON}",
        f"MESH:D000003\t{ORGANISM_TAXON}",
    ]


@pytest.mark.unit
@patch("src.datahandlers.mesh.Mesh")
def test_write_ids_writes_ncbitaxon_records_in_sorted_order(mock_cls, tmp_path):
    """The registry-number records taxon gains come from a set. They should be appended in sorted order, so
    taxon's ids/MESH is the same from run to run rather than following the process's hash seed."""
    mock_cls.return_value = _make_mock_mesh(tree_map={"B04": ["MESH:D000003"]}, scr_chemical_terms=[])
    outfile = tmp_path / "out.txt"
    records = [f"MESH:C0006267{n:02d}" for n in (78, 12, 95, 3, 41, 60, 27, 89)]
    registry = _registry_file(tmp_path, [f"{record}\ttxid12138" for record in records])
    write_ids({"B04": ORGANISM_TAXON}, outfile, order=[ORGANISM_TAXON], pipeline="taxon", mesh_registry=registry)
    written = [line.split("\t")[0] for line in outfile.read_text().splitlines()]
    assert written == ["MESH:D000003", *sorted(records)]


# ---------------------------------------------------------------------------
# Group 3: get_scr_terms_mapped_to_trees() with inline pyoxigraph store
# ---------------------------------------------------------------------------


@pytest.fixture(scope="module")
def mesh_with_test_store():
    return make_graph_from_store(Mesh, _make_test_store())


@pytest.mark.unit
def test_get_scr_terms_mapped_to_trees_direct_mapping(mesh_with_test_store):
    assert mesh_with_test_store.get_scr_terms_mapped_to_trees(["D12.776"]) == {
        "MESH:C000001",
        "MESH:C000004",
        "MESH:C000005",
    }


@pytest.mark.unit
def test_get_scr_terms_mapped_to_trees_transitive_parent(mesh_with_test_store):
    assert mesh_with_test_store.get_scr_terms_mapped_to_trees(["D05"]) == {"MESH:C000002"}


@pytest.mark.unit
def test_get_scr_terms_mapped_to_trees_preferred_mapped_to(mesh_with_test_store):
    # C000002 uses preferredMappedTo — covered by the D05 transitive test above,
    # but explicitly confirmed here for clarity.
    assert "MESH:C000002" in mesh_with_test_store.get_scr_terms_mapped_to_trees(["D05"])


@pytest.mark.unit
def test_get_scr_terms_mapped_to_trees_multiple_top_treenums(mesh_with_test_store):
    result = mesh_with_test_store.get_scr_terms_mapped_to_trees(["D12.776", "D05"])
    assert result == {"MESH:C000001", "MESH:C000002", "MESH:C000004", "MESH:C000005"}
    assert "MESH:C000003" not in result


@pytest.mark.unit
def test_get_scr_terms_mapped_to_trees_no_match(mesh_with_test_store):
    assert mesh_with_test_store.get_scr_terms_mapped_to_trees(["D01"]) == set()


@pytest.mark.unit
def test_get_scr_terms_mapped_only_to_trees_needs_every_descriptor_to_be_under_them(mesh_with_test_store):
    """An SCR should count only when all of its descriptors are under the trees, by either mapping predicate and with
    or without a qualifier: C000004 and C000005 are also mapped to D23456, under D23."""
    assert mesh_with_test_store.get_scr_terms_mapped_only_to_trees(["D12.776"]) == {"MESH:C000001"}
    assert mesh_with_test_store.get_scr_terms_mapped_only_to_trees(["D12.776", "D23"]) == {
        "MESH:C000001",
        "MESH:C000003",
        "MESH:C000004",
        "MESH:C000005",
    }


@pytest.mark.unit
def test_get_scr_terms_mapped_only_to_trees_leaves_out_the_excepted_subtree(mesh_with_test_store):
    """An SCR mapped to a descriptor in except_treenums should be left out, though that subtree is inside treenums."""
    assert mesh_with_test_store.get_scr_terms_mapped_only_to_trees(["D05"]) == {"MESH:C000002"}
    assert mesh_with_test_store.get_scr_terms_mapped_only_to_trees(["D05"], ["D05.500.123"]) == set()


@pytest.mark.unit
def test_tree_queries_accept_a_tree_number_four_levels_deep(mesh_with_test_store):
    """pyoxigraph can't parse a prefixed name with as many dots as mesh:D13.444.308.135, so both queries should name
    trees by full IRI. The store has no such tree; what matters is that neither query raises."""
    assert mesh_with_test_store.get_terms_in_tree("D13.444.308.135") == []
    assert mesh_with_test_store.get_scr_terms_mapped_to_trees(["D13.444.308.135"]) == set()


# ---------------------------------------------------------------------------
# Group 4: normalize_mesh_nt() on a per-year RDF dump
# ---------------------------------------------------------------------------

MESH_TEST_DATA = get_repo_root() / "tests" / "data" / "mesh"


def _gzip_fixture(src, tmp_path):
    """Gzip a fixture file into tmp_path, the way NLM ships it."""
    gz_path = tmp_path / (src.name + ".gz")
    with open(src, "rb") as inf, gzip.open(gz_path, "wb") as outf:
        shutil.copyfileobj(inf, outf)
    return gz_path


@pytest.fixture
def normalized_mesh2026(tmp_path):
    """mesh2026_sample.nt (every triple for C000730045 foliglurax and D002839 Chromans, copied from
    mesh2026.nt) gzipped and run through normalize_mesh_nt()."""
    out = tmp_path / "mesh.nt"
    normalize_mesh_nt(_gzip_fixture(MESH_TEST_DATA / "mesh2026_sample.nt", tmp_path), out, "2026")
    return out


@pytest.mark.unit
def test_normalize_mesh_nt_strips_year_from_record_iris(normalized_mesh2026):
    """Record IRIs like <http://id.nlm.nih.gov/mesh/2026/D002839> should become <http://id.nlm.nih.gov/mesh/D002839>,
    leaving no year-versioned IRIs behind and the vocab# namespace untouched."""
    text = normalized_mesh2026.read_text()
    assert "/mesh/2026/" not in text
    assert (
        "<http://id.nlm.nih.gov/mesh/D002839> <http://id.nlm.nih.gov/mesh/vocab#treeNumber> <http://id.nlm.nih.gov/mesh/D03.383.663.283.240> ."
        in text
    )
    assert len(text.splitlines()) == len((MESH_TEST_DATA / "mesh2026_sample.nt").read_text().splitlines())


@pytest.mark.unit
def test_normalized_mesh_nt_works_with_mesh_queries(normalized_mesh2026):
    """The Mesh SPARQL helpers should find records in a normalized per-year dump (they would find nothing
    in the raw one, whose IRIs carry the year)."""
    store = pyoxigraph.Store()
    with open(normalized_mesh2026, "rb") as inf:
        store.bulk_load(input=inf, format=pyoxigraph.RdfFormat.N_TRIPLES)
    m = make_graph_from_store(Mesh, store)
    assert m.get_terms_with_type("SCR_Chemical") == ["MESH:C000730045"]
    assert m.get_tree_numbers("MESH:D002839") == ["D03.383.663.283.240", "D03.633.100.150.240"]


@pytest.mark.unit
def test_normalize_mesh_nt_rejects_wrong_year(tmp_path):
    """A 2026 dump normalized as if it were 2025 should raise rather than produce a file the queries can't use."""
    with pytest.raises(ValueError, match="mesh/2025/"):
        normalize_mesh_nt(_gzip_fixture(MESH_TEST_DATA / "mesh2026_sample.nt", tmp_path), tmp_path / "mesh.nt", "2025")


# ---------------------------------------------------------------------------
# Group 5: read_mesh_xml_registry() on MeSH XML
# ---------------------------------------------------------------------------


@pytest.mark.unit
def test_read_mesh_xml_registry_descriptor_uses_preferred_concept_only(tmp_path):
    """D000068877 (Imatinib Mesylate, copied from desc2026.gz) should yield only its preferred concept's
    RegistryNumber: not the RelatedRegistryNumbers, not the non-preferred concept's BKJ8M8G5HI, not the
    "0" placeholders, and not the DescriptorUIs nested in its pharmacological actions."""
    gz_path = _gzip_fixture(MESH_TEST_DATA / "desc2026_sample.xml", tmp_path)
    assert list(read_mesh_xml_registry(gz_path, "DescriptorRecord", "DescriptorUI")) == [
        ("MESH:D000068877", "8A1O1M485B")
    ]


@pytest.mark.unit
def test_read_mesh_xml_registry_scrs(tmp_path):
    """From supp2026.gz: C000730045 (foliglurax) has only the "0" placeholder and should be skipped;
    C000612320 should yield its NCBI Taxon registry number."""
    gz_path = _gzip_fixture(MESH_TEST_DATA / "supp2026_sample.xml", tmp_path)
    assert list(read_mesh_xml_registry(gz_path, "SupplementalRecord", "SupplementalRecordUI")) == [
        ("MESH:C000612320", "txid354090")
    ]


# Labels of the two fixture records with registry numbers, in the format of babel_downloads/MESH/labels, copied
# from the rdfs:label triples of D000068877 and C000612320 in mesh2026.nt.
IMATINIB_MESYLATE_LABEL = "MESH:D000068877\tImatinib Mesylate\n"
UR2_SARCOMA_VIRUS_LABEL = "MESH:C000612320\tUR2 sarcoma virus\n"


def _registry(tmp_path, labels):
    """Run pull_mesh_registry() on the desc/supp fixtures with a labels file holding ``labels``."""
    labels_file = tmp_path / "labels"
    labels_file.write_text("".join(labels))
    desc = _gzip_fixture(MESH_TEST_DATA / "desc2026_sample.xml", tmp_path)
    supp = _gzip_fixture(MESH_TEST_DATA / "supp2026_sample.xml", tmp_path)
    return pull_mesh_registry(desc, supp, labels_file)


@pytest.mark.unit
def test_pull_mesh_registry_merges_desc_and_supp(tmp_path):
    """Registry numbers from both XML files should be merged and sorted when every record is in the dump."""
    assert _registry(tmp_path, [IMATINIB_MESYLATE_LABEL, UR2_SARCOMA_VIRUS_LABEL]) == [
        ("MESH:C000612320", "txid354090"),
        ("MESH:D000068877", "8A1O1M485B"),
    ]


@pytest.mark.unit
def test_pull_mesh_registry_skips_records_missing_from_dump(tmp_path):
    """A record in the (daily-updated) XML but not in the RDF dump's labels should get no registry number, so the
    NCBITaxon concord cannot bring in a MeSH ID the rest of the build knows nothing about."""
    assert _registry(tmp_path, [IMATINIB_MESYLATE_LABEL]) == [("MESH:D000068877", "8A1O1M485B")]


@pytest.mark.unit
def test_pull_mesh_registry_raises_when_empty(tmp_path):
    """No registry numbers at all should raise rather than let the CAS/UNII/NCBITaxon concords come out empty."""
    with pytest.raises(ValueError, match="No registry numbers"):
        _registry(tmp_path, [])


@pytest.mark.unit
def test_mesh_registry_round_trips_through_tsv(tmp_path):
    """read_mesh_registry() should return exactly what write_mesh_registry() computed."""
    labels_file = tmp_path / "labels"
    labels_file.write_text(IMATINIB_MESYLATE_LABEL + UR2_SARCOMA_VIRUS_LABEL)
    desc = _gzip_fixture(MESH_TEST_DATA / "desc2026_sample.xml", tmp_path)
    supp = _gzip_fixture(MESH_TEST_DATA / "supp2026_sample.xml", tmp_path)
    registry = tmp_path / "registry.tsv"
    rdf_source, xml_sources = _source_files(tmp_path)
    write_mesh_registry(desc, supp, labels_file, registry, rdf_source_file=rdf_source, xml_sources_file=xml_sources)
    assert read_mesh_registry(registry) == pull_mesh_registry(desc, supp, labels_file)


@pytest.mark.unit
def test_write_mesh_registry_rejects_mismatched_years(tmp_path):
    """XML from one MeSH year filtered against another year's RDF labels should raise before registry.tsv is
    written, since the taxon and chemical ids/MESH are built from it."""
    labels_file = tmp_path / "labels"
    labels_file.write_text(IMATINIB_MESYLATE_LABEL + UR2_SARCOMA_VIRUS_LABEL)
    desc = _gzip_fixture(MESH_TEST_DATA / "desc2026_sample.xml", tmp_path)
    supp = _gzip_fixture(MESH_TEST_DATA / "supp2026_sample.xml", tmp_path)
    registry = tmp_path / "registry.tsv"
    rdf_source, xml_sources = _source_files(tmp_path, rdf_year="2025", xml_year="2026")
    with pytest.raises(ValueError, match="same mesh_year"):
        write_mesh_registry(desc, supp, labels_file, registry, rdf_source_file=rdf_source, xml_sources_file=xml_sources)
    assert not registry.exists()


@pytest.mark.unit
@pytest.mark.parametrize("content", ["", "MESH:D000068877\n", "MESH:D000068877\t\n"])
def test_read_mesh_registry_rejects_bad_files(tmp_path, content):
    """An empty registry or a row that is not two non-empty fields should raise rather than yield nothing."""
    registry = tmp_path / "registry.tsv"
    registry.write_text(content)
    with pytest.raises(ValueError):
        read_mesh_registry(registry)


def _source_files(tmp_path, rdf_year="2026", xml_year="2026"):
    """Write rdf_source.json and xml_sources.json as pull_mesh() and pull_mesh_xml() would."""
    rdf = tmp_path / "rdf_source.json"
    rdf.write_text(
        json.dumps(
            {
                "mesh_year": rdf_year,
                "url": f"https://nlmpubs.nlm.nih.gov/projects/mesh/rdf/{rdf_year}/mesh{rdf_year}.nt.gz",
                "sha1": "a" * 40,
            }
        )
    )
    xml = tmp_path / "xml_sources.json"
    xml.write_text(
        json.dumps(
            [
                {
                    "mesh_year": xml_year,
                    "url": f"https://nlmpubs.nlm.nih.gov/projects/mesh/MESH_FILES/xmlmesh/{prefix}{xml_year}.gz",
                    "sha1": "b" * 40,
                    "size": 1,
                    "modified": "2026-08-12T18:33:00Z",
                }
                for prefix in ("desc", "supp")
            ]
        )
    )
    return rdf, xml


@pytest.mark.unit
def test_mesh_registry_sources_names_xml_and_rdf(tmp_path):
    """The metadata sources should list the XML files pull_mesh_xml() recorded, then the RDF dump pull_mesh()
    recorded, with their SHA-1s."""
    sources = mesh_registry_sources(*_source_files(tmp_path))
    assert [(source["url"], source["sha1"]) for source in sources] == [
        ("https://nlmpubs.nlm.nih.gov/projects/mesh/MESH_FILES/xmlmesh/desc2026.gz", "b" * 40),
        ("https://nlmpubs.nlm.nih.gov/projects/mesh/MESH_FILES/xmlmesh/supp2026.gz", "b" * 40),
        ("https://nlmpubs.nlm.nih.gov/projects/mesh/rdf/2026/mesh2026.nt.gz", "a" * 40),
    ]
    assert sources[-1]["name"] == "MeSH 2026 RDF (records kept)"


@pytest.mark.unit
def test_read_mesh_rdf_year_reads_the_download_record(tmp_path):
    """The skew report's MeSH year should be the downloaded dump's, from rdf_source.json, not config.yaml's."""
    rdf_source, _ = _source_files(tmp_path, rdf_year="2025", xml_year="2025")
    assert read_mesh_rdf_year(rdf_source) == "2025"


@pytest.mark.unit
def test_mesh_registry_sources_rejects_mismatched_years(tmp_path):
    """XML from one MeSH year and an RDF dump from another should raise, not be recorded as if they matched."""
    with pytest.raises(ValueError, match="same mesh_year"):
        mesh_registry_sources(*_source_files(tmp_path, rdf_year="2026", xml_year="2025"))


# ---------------------------------------------------------------------------
# Group 6: fetch_mesh_nt() checksum handling and atomic writes, fetch_mesh_xml_dir()
# ---------------------------------------------------------------------------


MESH_SITE = "https://nlmpubs.nlm.nih.gov/projects/mesh/"
RDF_2026_DIR = f"{MESH_SITE}rdf/2026/"
XML_CURRENT_DIR = f"{MESH_SITE}MESH_FILES/xmlmesh/"
LAST_MODIFIED = "Wed, 12 Aug 2026 18:33:47 GMT"  # as NLM sends it for MESH_FILES/xmlmesh/desc2026.gz


class _FakeMeshResponse:
    """A urllib response for _FakeMeshSite: a context manager with read(), geturl() and headers."""

    def __init__(self, url, data, content_length=None, last_modified=LAST_MODIFIED):
        self.url = url
        self.data = data
        self.pos = 0
        self.headers = {"Content-Length": str(len(data) if content_length is None else content_length)}
        self.headers["Last-Modified"] = last_modified

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def close(self):
        pass

    def geturl(self):
        return self.url

    def read(self, size=-1):
        if size < 0:
            size = len(self.data) - self.pos
        chunk = self.data[self.pos : self.pos + size]
        self.pos += len(chunk)
        return chunk


NLM_ERROR_PAGE = "https://www.nlm.nih.gov/cgi/archive/error.cgi"


class _FakeMeshSite:
    """Stands in for urllib.request.urlopen(), serving ``files`` (URL -> bytes). Like NLM, it answers any other URL
    by redirecting to an HTML error page that returns 200, so the response's URL is not the one requested; if
    ``error_page_status`` is set, that error page fails with that HTTP status instead. ``truncated`` names URLs
    whose body stops short of the Content-Length sent with it. A HEAD request gets the same answer with an empty
    body. Every request must carry a timeout, so a stalled connection fails for Snakemake to retry rather than
    hanging the job. ``requests`` records each (method, URL) asked for."""

    def __init__(self, files, truncated=(), last_modified=LAST_MODIFIED, error_page_status=None):
        self.files = files
        self.truncated = set(truncated)
        self.last_modified = last_modified
        self.error_page_status = error_page_status
        self.requests = []

    def __call__(self, request, timeout=None):
        method = request.get_method()
        assert method in ("GET", "HEAD")
        assert timeout is not None, "every MeSH request needs a timeout"
        url = request.full_url
        self.requests.append((method, url))
        if url not in self.files:
            if self.error_page_status is not None:
                raise urllib.error.HTTPError(NLM_ERROR_PAGE, self.error_page_status, "Error", {}, None)
            return _FakeMeshResponse(NLM_ERROR_PAGE, b"" if method == "HEAD" else b"<html>Not found</html>")
        data = self.files[url]
        body = data[: len(data) // 2] if url in self.truncated else data
        if method == "HEAD":
            body = b""
        return _FakeMeshResponse(url, body, content_length=len(data), last_modified=self.last_modified)


def _fake_mesh_site(sha1=None, with_sha1_file=True, truncated=()):
    """A _FakeMeshSite serving the gzipped mesh2026_sample.nt and (unless with_sha1_file is False) a .sha1 file
    in NLM's "<hash>  <filename>" format, holding ``sha1`` or the dump's real SHA-1."""
    gz = gzip.compress((MESH_TEST_DATA / "mesh2026_sample.nt").read_bytes())
    files = {f"{RDF_2026_DIR}mesh2026.nt.gz": gz}
    if with_sha1_file:
        files[f"{RDF_2026_DIR}mesh2026.nt.gz.sha1"] = (
            f"{sha1 or hashlib.sha1(gz).hexdigest()}  mesh2026.nt.gz\n".encode()
        )
    return _FakeMeshSite(files, truncated=[f"{RDF_2026_DIR}{name}" for name in truncated])


@pytest.mark.unit
def test_fetch_mesh_nt_verifies_and_normalizes(tmp_path):
    """A dump matching its .sha1 should be normalized into out_path, and the compressed download removed."""
    out = tmp_path / "mesh.nt"
    with patch("src.datahandlers.mesh.urllib.request.urlopen", _fake_mesh_site()):
        source = fetch_mesh_nt("2026", out)
    assert "<http://id.nlm.nih.gov/mesh/D002839>" in out.read_text()
    assert list(tmp_path.iterdir()) == [out]
    assert source["url"] == f"{RDF_2026_DIR}mesh2026.nt.gz"
    assert source["mesh_year"] == "2026"


@pytest.mark.unit
def test_fetch_mesh_nt_accepts_uppercase_checksum(tmp_path):
    """NLM's .sha1 digest should be compared case-insensitively."""
    gz = gzip.compress((MESH_TEST_DATA / "mesh2026_sample.nt").read_bytes())
    with patch(
        "src.datahandlers.mesh.urllib.request.urlopen", _fake_mesh_site(sha1=hashlib.sha1(gz).hexdigest().upper())
    ):
        fetch_mesh_nt("2026", tmp_path / "mesh.nt")
    assert (tmp_path / "mesh.nt").exists()


@pytest.mark.unit
def test_fetch_mesh_nt_rejects_truncated_download(tmp_path):
    """A body shorter than its Content-Length should raise and leave nothing behind, rather than be hashed,
    reported as a checksum mismatch, or reused."""
    with patch("src.datahandlers.mesh.urllib.request.urlopen", _fake_mesh_site(truncated=["mesh2026.nt.gz"])):
        with pytest.raises(RuntimeError, match="Content-Length"):
            fetch_mesh_nt("2026", tmp_path / "mesh.nt")
    assert list(tmp_path.iterdir()) == []


@pytest.mark.unit
@pytest.mark.parametrize("content", [b"", b"\n", b"not-a-hash  mesh2026.nt.gz\n"])
def test_parse_sha1_file_rejects_malformed(content):
    """An empty or malformed .sha1 file should raise naming the file, not an IndexError or a false mismatch."""
    with pytest.raises(RuntimeError, match="40-digit hex SHA-1"):
        parse_sha1_file(content, "https://example/mesh2026.nt.gz.sha1")


@pytest.mark.unit
def test_normalize_mesh_nt_leaves_no_partial_file(tmp_path):
    """A normalization that fails part-way should leave neither out_path nor its .part file behind, so nothing
    reuses a truncated mesh.nt."""
    out = tmp_path / "mesh.nt"
    gz_path = _gzip_fixture(MESH_TEST_DATA / "mesh2026_sample.nt", tmp_path)
    with pytest.raises(ValueError):
        normalize_mesh_nt(gz_path, out, "2025")
    assert not out.exists()
    assert not (tmp_path / "mesh.nt.part").exists()


def _xml_files(directory, year):
    return {f"{directory}{prefix}{year}.gz": f"{prefix} bytes".encode() for prefix in ("desc", "supp")}


@pytest.mark.unit
def test_fetch_mesh_xml_dir_prefers_the_archive():
    """A year whose archive exists should come from the archive, even if the current directory still has it."""
    site = _FakeMeshSite(_xml_files(f"{MESH_SITE}2025/xmlmesh/", "2025") | _xml_files(XML_CURRENT_DIR, "2025"))
    with patch("src.datahandlers.mesh.urllib.request.urlopen", site):
        assert fetch_mesh_xml_dir("2025") == f"{MESH_SITE}2025/xmlmesh/"


@pytest.mark.unit
def test_fetch_mesh_xml_dir_falls_back_to_current():
    """The current year, which has no archive yet, should come from the current directory."""
    with patch("src.datahandlers.mesh.urllib.request.urlopen", _FakeMeshSite(_xml_files(XML_CURRENT_DIR, "2026"))):
        assert fetch_mesh_xml_dir("2026") == XML_CURRENT_DIR


@pytest.mark.unit
def test_fetch_mesh_xml_dir_checks_without_downloading():
    """fetch_mesh_xml_dir() should check each file with a HEAD request, so pull_mesh_xml() is the only thing that
    transfers it."""
    site = _FakeMeshSite(_xml_files(XML_CURRENT_DIR, "2026"))
    with patch("src.datahandlers.mesh.urllib.request.urlopen", site):
        fetch_mesh_xml_dir("2026")
    assert site.requests
    assert {method for method, _ in site.requests} == {"HEAD"}


@pytest.mark.unit
def test_fetch_mesh_xml_dir_falls_back_when_the_error_page_fails():
    """A missing archive file whose redirect target (NLM's error page) itself fails should still count as missing,
    so the current year falls back to the current directory rather than failing the rule."""
    site = _FakeMeshSite(_xml_files(XML_CURRENT_DIR, "2026"), error_page_status=503)
    with patch("src.datahandlers.mesh.urllib.request.urlopen", site):
        assert fetch_mesh_xml_dir("2026") == XML_CURRENT_DIR


@pytest.mark.unit
def test_open_mesh_url_raises_other_errors_from_the_file_itself():
    """An HTTP error answered by the requested URL itself, not a redirect target, is not a missing file: it should
    be raised as it is, for Snakemake to retry."""
    url = f"{XML_CURRENT_DIR}desc2026.gz"

    def unavailable(request, timeout=None):
        raise urllib.error.HTTPError(request.full_url, 503, "Service Unavailable", {}, None)

    with patch("src.datahandlers.mesh.urllib.request.urlopen", unavailable):
        with pytest.raises(urllib.error.HTTPError) as excinfo:
            _open_mesh_url(url)
    assert not isinstance(excinfo.value, MeshFileMissing)
    assert excinfo.value.code == 503


@pytest.mark.unit
def test_fetch_mesh_xml_dir_raises_mid_rollover():
    """A year in neither place (the current directory has moved on, the archive is not up yet) should raise
    an error that mentions the rollover as well as mesh_year."""
    with patch("src.datahandlers.mesh.urllib.request.urlopen", _FakeMeshSite(_xml_files(XML_CURRENT_DIR, "2027"))):
        with pytest.raises(RuntimeError, match="rollover"):
            fetch_mesh_xml_dir("2026")


@pytest.mark.unit
def test_fetch_mesh_nt_rejects_checksum_mismatch(tmp_path):
    """A dump whose SHA-1 differs from NLM's should raise, leaving neither the download nor a mesh.nt behind."""
    with patch("src.datahandlers.mesh.urllib.request.urlopen", _fake_mesh_site(sha1="0" * 40)):
        with pytest.raises(RuntimeError, match="but NLM publishes 0000"):
            fetch_mesh_nt("2026", tmp_path / "mesh.nt")
    assert list(tmp_path.iterdir()) == []


@pytest.mark.unit
def test_fetch_mesh_nt_unpublished_year_names_mesh_year(tmp_path):
    """A year NLM has not published should raise pointing at mesh_year in config.yaml."""
    with patch("src.datahandlers.mesh.urllib.request.urlopen", _fake_mesh_site()):
        with pytest.raises(RuntimeError, match="mesh_year in config.yaml"):
            fetch_mesh_nt("2027", tmp_path / "mesh.nt")


@pytest.mark.unit
def test_fetch_mesh_nt_missing_checksum_is_not_blamed_on_mesh_year(tmp_path):
    """A published dump without its .sha1 should raise about the checksum file, not about mesh_year."""
    with patch("src.datahandlers.mesh.urllib.request.urlopen", _fake_mesh_site(with_sha1_file=False)):
        with pytest.raises(RuntimeError, match="checksum file") as excinfo:
            fetch_mesh_nt("2026", tmp_path / "mesh.nt")
    assert "mesh_year" not in str(excinfo.value)


@pytest.mark.unit
def test_pull_mesh_xml_records_what_it_downloaded(tmp_path):
    """pull_mesh_xml() should save both files and record each one's URL, SHA-1, size and NLM timestamp."""
    xml_sources = tmp_path / "xml_sources.json"
    with (
        patch("src.datahandlers.mesh.urllib.request.urlopen", _FakeMeshSite(_xml_files(XML_CURRENT_DIR, "2026"))),
        patch("src.datahandlers.mesh.make_local_name", lambda name, subpath: str(tmp_path / name)),
    ):
        pull_mesh_xml("2026", xml_sources)
    assert (tmp_path / "desc.xml.gz").read_bytes() == b"desc bytes"
    assert json.loads(xml_sources.read_text())[1] == {
        "mesh_year": "2026",
        "url": f"{XML_CURRENT_DIR}supp2026.gz",
        "sha1": hashlib.sha1(b"supp bytes").hexdigest(),
        "size": len(b"supp bytes"),
        "modified": "2026-08-12T18:33:47Z",
    }
    assert not list(tmp_path.glob("*.part"))


@pytest.mark.unit
def test_retrieve_mesh_url_does_not_save_nlms_error_page(tmp_path):
    """A file that has gone (NLM redirects it to a 200 HTML error page) should raise MeshFileMissing naming the
    redirect, and leave nothing behind, however recently fetch_mesh_xml_dir() saw it."""
    with patch("src.datahandlers.mesh.urllib.request.urlopen", _FakeMeshSite({})):
        with pytest.raises(MeshFileMissing, match="redirects to https://www.nlm.nih.gov/cgi/archive/error.cgi"):
            _retrieve_mesh_url(f"{XML_CURRENT_DIR}desc2026.gz", tmp_path / "desc.xml.gz")
    assert list(tmp_path.iterdir()) == []


@pytest.mark.unit
@pytest.mark.parametrize("last_modified", [None, "", "yesterday"])
def test_retrieve_mesh_url_records_no_time_for_a_bad_last_modified(tmp_path, last_modified):
    """A missing or malformed Last-Modified header should be recorded as None, not fail a download that is fine."""
    site = _FakeMeshSite(_xml_files(XML_CURRENT_DIR, "2026"), last_modified=last_modified)
    with patch("src.datahandlers.mesh.urllib.request.urlopen", site):
        _, modified = _retrieve_mesh_url(f"{XML_CURRENT_DIR}desc2026.gz", tmp_path / "desc.xml.gz")
    assert modified is None
    assert (tmp_path / "desc.xml.gz").read_bytes() == b"desc bytes"


@pytest.mark.unit
@pytest.mark.parametrize("last_modified", ["Wed, 12 Aug 2026 18:33:47 -0000", "Wed, 12 Aug 2026 18:33:47"])
def test_last_modified_without_a_zone_is_utc(monkeypatch, last_modified):
    """A Last-Modified with no zone, or "-0000", should be recorded as UTC, not shifted by the machine's offset."""
    monkeypatch.setenv("TZ", "America/New_York")
    time.tzset()
    try:
        assert _last_modified_utc(last_modified) == "2026-08-12T18:33:47Z"
    finally:
        monkeypatch.undo()
        time.tzset()


# ---------------------------------------------------------------------------
# Group 7: the configured mesh_year is published
# ---------------------------------------------------------------------------


@pytest.mark.network
def test_configured_mesh_year_is_published():
    """config.yaml's mesh_year should name a year with both an RDF dump and XML files on NLM's download site,
    so get_mesh and get_mesh_xml will not fail partway through a build."""
    mesh_year = get_config()["mesh_year"]
    rdf_dir, rdf_file = mesh_rdf_location(mesh_year)
    _check_mesh_url(f"{rdf_dir}{rdf_file}")
    _check_mesh_url(f"{rdf_dir}{rdf_file}.sha1")
    # fetch_mesh_xml_dir() raises unless both XML files are in the directory it returns.
    fetch_mesh_xml_dir(mesh_year)


@pytest.mark.network
def test_unpublished_mesh_year_is_reported_missing():
    """NLM redirects a missing file to an HTML error page that returns 200, so a check on the status code alone
    would call any year published. _open_mesh_url() must still raise MeshFileMissing, and fetch_mesh_xml_dir()
    must raise for a year in neither XML directory."""
    rdf_dir, rdf_file = mesh_rdf_location("2099")
    with pytest.raises(MeshFileMissing):
        _open_mesh_url(f"{rdf_dir}{rdf_file}.sha1")
    with pytest.raises(RuntimeError, match="rollover"):
        fetch_mesh_xml_dir("2099")
