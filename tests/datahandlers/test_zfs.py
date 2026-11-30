"""Unit tests for src/datahandlers/zfs.py, which reads ZFS stages from ZFIN's zfs.owl."""

import pytest

from src.categories import LIFE_STAGE
from src.datahandlers.zfs import load_zfs, read_zfs_stages, write_zfs_ids_and_labels, zfs_curie_from_iri
from tests.conftest import assert_ids_file_valid, read_tsv

# The namespace header of zfs.owl and three of its classes, copied verbatim from the release with versionIRI
# http://purl.obolibrary.org/obo/zfs/releases/2026-07-16/zfs.owl: the root ZFS:0100000 "zebrafish stage",
# ZFS:0000044 "adult" and ZFS:0000049 "segmentation" (which also carries an RO restriction, which must not be
# mistaken for a superclass). Only the closing tag is added.
ZFS_OWL_EXCERPT = """<?xml version="1.0"?>
<rdf:RDF xmlns="http://purl.obolibrary.org/obo/zfs.owl#"
     xml:base="http://purl.obolibrary.org/obo/zfs.owl"
     xmlns:obo="http://purl.obolibrary.org/obo/"
     xmlns:owl="http://www.w3.org/2002/07/owl#"
     xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#"
     xmlns:xml="http://www.w3.org/XML/1998/namespace"
     xmlns:xsd="http://www.w3.org/2001/XMLSchema#"
     xmlns:zfa="http://purl.obolibrary.org/obo/zfa#"
     xmlns:rdfs="http://www.w3.org/2000/01/rdf-schema#"
     xmlns:terms="http://purl.org/dc/terms/"
     xmlns:oboInOwl="http://www.geneontology.org/formats/oboInOwl#">
    <owl:Class rdf:about="http://purl.obolibrary.org/obo/ZFS_0100000">
        <oboInOwl:hasOBONamespace>zebrafish_stages</oboInOwl:hasOBONamespace>
        <oboInOwl:id>ZFS:0100000</oboInOwl:id>
        <rdfs:label>zebrafish stage</rdfs:label>
    </owl:Class>
    <owl:Class rdf:about="http://purl.obolibrary.org/obo/ZFS_0000044">
        <rdfs:subClassOf rdf:resource="http://purl.obolibrary.org/obo/ZFS_0100000"/>
        <oboInOwl:hasDbXref>ZFIN:ZDB-STAGE-010723-39</oboInOwl:hasDbXref>
        <oboInOwl:hasDbXref>ZFIN:ZDB-TERM-100331-2474</oboInOwl:hasDbXref>
        <oboInOwl:hasOBONamespace>zebrafish_stages</oboInOwl:hasOBONamespace>
        <oboInOwl:id>ZFS:0000044</oboInOwl:id>
        <rdfs:label>adult</rdfs:label>
    </owl:Class>
    <owl:Class rdf:about="http://purl.obolibrary.org/obo/ZFS_0000049">
        <rdfs:subClassOf rdf:resource="http://purl.obolibrary.org/obo/ZFS_0100000"/>
        <rdfs:subClassOf>
            <owl:Restriction>
                <owl:onProperty rdf:resource="http://purl.obolibrary.org/obo/RO_0002087"/>
                <owl:someValuesFrom rdf:resource="http://purl.obolibrary.org/obo/ZFS_0000047"/>
            </owl:Restriction>
        </rdfs:subClassOf>
        <oboInOwl:hasOBONamespace>zebrafish_stages</oboInOwl:hasOBONamespace>
        <oboInOwl:id>ZFS:0000049</oboInOwl:id>
        <rdfs:label>segmentation</rdfs:label>
    </owl:Class>
</rdf:RDF>
"""


@pytest.fixture
def zfs_owl(tmp_path):
    path = tmp_path / "zfs.owl"
    path.write_text(ZFS_OWL_EXCERPT)
    return str(path)


# IRI PARSING


@pytest.mark.unit
@pytest.mark.parametrize(
    "iri", ["http://purl.obolibrary.org/obo/ZFS_0000044", "<http://purl.obolibrary.org/obo/ZFS_0000044>"]
)
def test_zfs_curie_from_iri_accepts_bare_and_bracketed_iris(iri):
    """A ZFS PURL, with or without pyoxigraph's angle brackets, should become ZFS:0000044."""
    assert zfs_curie_from_iri(iri) == "ZFS:0000044"


@pytest.mark.unit
@pytest.mark.parametrize(
    "iri", ["http://purl.obolibrary.org/obo/ZFA_0000044", "http://purl.obolibrary.org/obo/ZFS_", "ZFS:0000044"]
)
def test_zfs_curie_from_iri_rejects_anything_else(iri):
    """A ZFA IRI, a bare prefix or a CURIE should raise rather than produce a wrong identifier."""
    with pytest.raises(ValueError):
        zfs_curie_from_iri(iri)


# READING STAGES


@pytest.mark.unit
def test_read_zfs_stages_walks_subclasses_with_labels(zfs_owl):
    """Every class at or below the root should be returned with its label, the root included; an RO restriction
    on a class is not a stage of its own."""
    stages = read_zfs_stages(load_zfs(zfs_owl), "ZFS:0100000")
    assert stages == {"ZFS:0100000": "zebrafish stage", "ZFS:0000044": "adult", "ZFS:0000049": "segmentation"}


@pytest.mark.unit
def test_read_zfs_stages_raises_when_the_root_has_no_classes(zfs_owl):
    """A root the file does not have should raise, not yield an empty ids file."""
    with pytest.raises(ValueError, match="No ZFS classes"):
        read_zfs_stages(load_zfs(zfs_owl), "ZFS:9999999")


@pytest.mark.unit
def test_write_zfs_ids_and_labels_writes_sorted_files(zfs_owl, tmp_path):
    """The ids file should type every stage as LifeStage and both files should be sorted by CURIE."""
    ids_path, labels_path = tmp_path / "ids", tmp_path / "labels"
    write_zfs_ids_and_labels(zfs_owl, "ZFS:0100000", LIFE_STAGE, str(ids_path), str(labels_path))
    rows = assert_ids_file_valid(str(ids_path))
    assert rows == [[c, LIFE_STAGE] for c in ["ZFS:0000044", "ZFS:0000049", "ZFS:0100000"]]
    assert read_tsv(str(labels_path)) == [
        ["ZFS:0000044", "adult"],
        ["ZFS:0000049", "segmentation"],
        ["ZFS:0100000", "zebrafish stage"],
    ]


@pytest.mark.unit
def test_write_zfs_ids_and_labels_leaves_out_excluded_stages(zfs_owl, tmp_path):
    """An excluded stage should be in neither the ids file nor the labels file."""
    ids_path, labels_path = tmp_path / "ids", tmp_path / "labels"
    write_zfs_ids_and_labels(
        zfs_owl, "ZFS:0100000", LIFE_STAGE, str(ids_path), str(labels_path), exclude={"ZFS:0000049"}
    )
    assert [row[0] for row in read_tsv(str(ids_path))] == ["ZFS:0000044", "ZFS:0100000"]
    assert [row[0] for row in read_tsv(str(labels_path))] == ["ZFS:0000044", "ZFS:0100000"]


@pytest.mark.unit
def test_write_zfs_ids_and_labels_rejects_a_stale_exclusion(zfs_owl, tmp_path):
    """Excluding a CURIE the walk did not find should raise, so an exclusion list that no longer matches the
    ontology is noticed instead of silently doing nothing."""
    with pytest.raises(ValueError, match="not under"):
        write_zfs_ids_and_labels(
            zfs_owl, "ZFS:0100000", LIFE_STAGE, str(tmp_path / "ids"), str(tmp_path / "labels"), exclude={"ZFS:1"}
        )
