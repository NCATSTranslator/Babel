"""Unit tests for src/createcompendia/protein.py: its Ensembl protein ids and its concord builders.

The Ensembl fixtures are the GFF3 lines in tests/data/ensembl/, copied verbatim from the new Ensembl
platform's genebuilds (see tests/datahandlers/test_ensembl.py for which records they are).
"""

import gzip
import shutil

import pytest

from src.categories import PROTEIN
from src.createcompendia import gene, protein
from src.createcompendia.protein import build_ncit_uniprot_relationships
from src.datahandlers import ensembl
from src.prefixes import DRUGBANK
from src.util import get_repo_root

ENSEMBL_FIXTURES = get_repo_root() / "tests" / "data" / "ensembl"


@pytest.fixture
def manifest(tmp_path):
    """A genebuild manifest listing the yeast and Acanthochromis polyacanthus fixture GFF3s, yeast first."""
    root = tmp_path / "ENSEMBL"
    genebuilds = [
        ensembl.Genebuild(
            "saccharomyces_cerevisiae",
            "GCA_000146045.2",
            "GCA_000146045.2",
            "community",
            "2018_10",
            "GCA/000/146/045/2/community/2018_10/geneset/genes.gff3.gz",
        ),
        ensembl.Genebuild(
            "acanthochromis_polyacanthus",
            "GCA_002109545.1",
            "GCA_002109545.1",
            "ensembl",
            "2020_03",
            "GCA/002/109/545/1/ensembl/2020_03/geneset/genes.gff3.gz",
        ),
    ]
    for genebuild, fixture in zip(genebuilds, ["saccharomyces_cerevisiae.gff3", "acanthochromis_polyacanthus.gff3"]):
        out = root / genebuild.path
        out.parent.mkdir(parents=True)
        with open(ENSEMBL_FIXTURES / fixture, "rb") as inf, gzip.open(out, "wb") as outf:
            shutil.copyfileobj(inf, outf)
    ensembl.write_manifest(str(root / "genesets.tsv"), genebuilds)
    return str(root / "genesets.tsv")


def _ids(path):
    return [line.rstrip("\n") for line in open(path) if line.strip()]


# ENSEMBL PROTEIN IDS


@pytest.mark.unit
def test_write_ensembl_protein_ids_skips_ids_that_are_gene_ids(manifest, tmp_path):
    """Yeast translation YOR125C is also a gene ID and should not be written as a protein id; the
    Acanthochromis translation should be written once despite its 27 CDS lines."""
    outfile = tmp_path / "ids" / "ENSEMBL"
    outfile.parent.mkdir()
    protein.write_ensembl_protein_ids(manifest, str(outfile))
    assert _ids(outfile) == ["ENSEMBL:ENSAPOP00000034950"]


@pytest.mark.unit
def test_write_ensembl_gene_ids_keeps_yeast_ids(manifest, tmp_path):
    """The gene pipeline should still claim the yeast systematic names, so the ID lives in exactly one
    compendium (the gene claim wins; see write_ensembl_protein_ids), and should take non-coding genes and
    pseudogenes too, in manifest order."""
    outfile = tmp_path / "ids" / "ENSEMBL"
    outfile.parent.mkdir()
    gene.write_ensembl_gene_ids(manifest, str(outfile))
    assert _ids(outfile) == [
        "ENSEMBL:ETS1-1",
        "ENSEMBL:YOR125C",
        "ENSEMBL:ENSAPOG00000024566",
        "ENSEMBL:ENSAPOG00000024072",
        "ENSEMBL:ENSAPOG00000002615",
    ]


# NCIT-SWISSPROT MAPPING

# Rows copied verbatim (CRLF line endings included) from NCIt-SwissProt_Mapping.txt, downloaded
# 2026-09-25 from https://evs.nci.nih.gov/ftp1/NCI_Thesaurus/Mappings/. The row's NCIt code is its ID.
NCIT_SWISSPROT_ROWS = (
    "NCIt Code\tSwissProt ID\tNCIt Preferred Name\r\n"
    "C150023\tQ9C0C9\t(E3-Independent) E2 Ubiquitin-Conjugating Enzyme\r\n"
    "C16375\tP0DP24|P0DP23|P0DP25\tCalmodulin\r\n"
    "C184960\tP0DTC1|P0DTD1\tSARS-CoV-2 3C-Like Proteinase Nsp5\r\n"
    "C71447\tU65002\tZinc Finger Protein PLAG1\r\n"
)


@pytest.mark.unit
def test_ncit_uniprot_keeps_only_single_uniprot_accessions(tmp_path):
    """Should map only rows with one UniProt accession, skipping the header, "|"-joined accession
    lists (C16375, C184960) and GenBank accessions (C71447)."""
    infile = tmp_path / "NCIt-SwissProt_Mapping.txt"
    infile.write_bytes(NCIT_SWISSPROT_ROWS.encode())
    outfile = tmp_path / "NCIT_UniProtKB"
    build_ncit_uniprot_relationships(infile, outfile, tmp_path / "metadata.yaml")
    assert outfile.read_text() == "NCIT:C150023\teq\tUniProtKB:Q9C0C9\n"


@pytest.mark.unit
def test_ncit_uniprot_rejects_unexpected_header(tmp_path):
    """Should raise rather than silently treat the first row as a header if NCIt drops the header."""
    infile = tmp_path / "NCIt-SwissProt_Mapping.txt"
    infile.write_bytes(NCIT_SWISSPROT_ROWS.split("\r\n", 1)[1].encode())
    with pytest.raises(ValueError, match="Unexpected header"):
        build_ncit_uniprot_relationships(infile, tmp_path / "out", tmp_path / "metadata.yaml")


# EXTRA PREFIXES


@pytest.mark.unit
def test_build_protein_compendia_passes_drugbank_as_an_extra_prefix(monkeypatch):
    """build_protein_compendia() should give write_compendium config.yaml: protein_extra_prefixes_by_biolink_class's
    Protein entry, so the DrugBank biotech drugs the UMLS concord joins to proteins are not dropped from Protein.txt."""
    calls = []
    monkeypatch.setattr(protein, "write_compendium", lambda *args, **kwargs: calls.append((args, kwargs)))

    protein.build_protein_compendia([], ["metadata.yaml"], [], "icRDF.tsv")

    ((args, kwargs),) = calls
    assert args[3] == PROTEIN
    assert kwargs["extra_prefixes"] == [DRUGBANK]
