"""Tests for src/datahandlers/ensembl.py: choosing genebuilds, downloading their GFF3s, and reading their IDs.

The fixtures in tests/data/ensembl/ are copied verbatim from the files the handler reads:

- ``species.json``: four entries of https://ftp.ebi.ac.uk/pub/ensemblorganisms/species.json (last_updated
  2026-11-18), re-serialised but otherwise unchanged -- Acanthochromis_polyacanthus, Amphiprion_percula,
  Saccharomyces_cerevisiae_S288C and Bos_mutus.
- ``ensembl_genomes.tsv``: a genome list in the format of input_data/ensembl_genomes.tsv naming those species, with
  the accessions release 116's species_EnsemblVertebrates.txt gives them. For Amphiprion percula that is
  GCA_003047355.1, which species.json has only as .2, and for Bos mutus an assembly species.json doesn't have.
- ``acanthochromis_polyacanthus.gff3``: every line of gene ENSAPOG00000024566 and its transcript, gene
  ENSAPOG00000024072 (an ncRNA_gene) and its transcript, and pseudogene ENSAPOG00000002615, from
  GCA/002/109/545/1/ensembl/2020_03/geneset/genes.gff3.gz.
- ``saccharomyces_cerevisiae.gff3``: every line of ETS1-1 and YOR125C and their transcripts, from
  GCA/000/146/045/2/community/2018_10/geneset/genes.gff3.gz.
- ``homo_sapiens_release_116.gff3``: the first line, the sequence lines of chromosome 6, KI270726.1, HG76_PATCH
  and HSCHR6_MHC_COX_CTG1, and every line of one gene on each (ENSG00000288614, ENSG00000277856, ENSG00000284781
  and TNF's ENSG00000204490) and its transcript, from https://ftp.ensembl.org/pub/release-116/gff3/homo_sapiens/
  Homo_sapiens.GRCh38.116.chr_patch_hapl_scaff.gff3.gz.
"""

import copy
import gzip
import hashlib
import json
import re
import shutil
import urllib.parse

import pytest

from src.datahandlers import ensembl
from src.util import get_config, get_repo_root
from src.utils.http_download import fetch_url_bytes

FIXTURES = get_repo_root() / "tests" / "data" / "ensembl"
GENOME_LIST = get_repo_root() / "input_data" / "ensembl_genomes.tsv"

# The paths species.json gives the two genebuilds whose GFF3 lines are fixtures.
APOL_GFF3_PATH = "GCA/002/109/545/1/ensembl/2020_03/geneset/genes.gff3.gz"
YEAST_GFF3_PATH = "GCA/000/146/045/2/community/2018_10/geneset/genes.gff3.gz"


def _genomes():
    return ensembl.read_genome_list(str(FIXTURES / "ensembl_genomes.tsv"))


def _gzip_fixture(name, out_path):
    """Write tests/data/ensembl/<name> gzipped to out_path, creating its directories; return its MD5."""
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with open(FIXTURES / name, "rb") as inf, gzip.open(out_path, "wb") as outf:
        shutil.copyfileobj(inf, outf)
    return hashlib.md5(out_path.read_bytes()).hexdigest()


# GENOME LIST


@pytest.mark.unit
def test_read_genome_list_reads_rows_and_skips_comments():
    """Should read every row in file order, skipping comments, including a commented-out genome."""
    genomes = _genomes()
    assert [g["species"] for g in genomes] == [
        "acanthochromis_polyacanthus",
        "amphiprion_percula",
        "bos_mutus",
        "saccharomyces_cerevisiae",
    ]
    assert genomes[0] == {
        "species": "acanthochromis_polyacanthus",
        "assembly": "GCA_002109545.1",
        "provider": "ensembl",
        "name": "Spiny chromis",
    }


@pytest.mark.unit
@pytest.mark.parametrize(
    "rows,error",
    [
        (["homo_sapiens\tGCA_000001405.29\tensembl"], "homo_sapiens"),  # a column short
        (["homo_sapiens\tGCA_000001405.29\tensembl\tHuman\textra"], "homo_sapiens"),
        (["homo_sapiens\tGCA_000001405.29\t\tHuman"], "homo_sapiens"),
        (["homo_sapiens\tGCA_000001405.29\tensembl \tHuman"], "homo_sapiens"),  # would match no provider
        (["homo_sapiens\tGRCh38\tensembl\tHuman"], "GRCh38"),
        (
            ["homo_sapiens\tGCA_000001405.29\tensembl\tHuman", "homo_sapiens\tGCA_009914755.4\tensembl\tHuman"],
            "homo_sapiens",
        ),
        (
            ["homo_sapiens\tGCA_000001405.28\tensembl\tHuman", "human\tGCA_000001405.29\tensembl\tHuman"],
            "GCA_000001405",
        ),
    ],
)
def test_read_genome_list_rejects_a_malformed_or_repeated_row(tmp_path, rows, error):
    """Should raise, naming the problem, rather than leave a genome out or take one twice: two versions of one
    assembly would select the same genebuild if the older had none."""
    path = tmp_path / "genomes.tsv"
    path.write_text("\n".join(["species\tassembly\tprovider\tname", *rows]) + "\n")
    with pytest.raises(ValueError, match=error):
        ensembl.read_genome_list(str(path))


@pytest.mark.unit
def test_read_genome_list_rejects_a_wrong_header(tmp_path):
    """Should raise rather than take the first genome for a header."""
    path = tmp_path / "genomes.tsv"
    path.write_text("homo_sapiens\tGCA_000001405.29\tensembl\tHuman\n")
    with pytest.raises(ValueError, match="columns"):
        ensembl.read_genome_list(str(path))


@pytest.mark.unit
def test_committed_genome_list_has_every_genome_a_download_needs():
    """input_data/ensembl_genomes.tsv should parse and name every REQUIRED_SPECIES and every species in
    ensembl_alternate_loci_gff3s, with enough rows to reach ensembl_min_genebuilds."""
    config = get_config()
    species = {g["species"] for g in ensembl.read_genome_list(str(GENOME_LIST))}
    alternate_loci_species = {source["species"] for source in config["ensembl_alternate_loci_gff3s"]}
    assert set(ensembl.REQUIRED_SPECIES) | alternate_loci_species <= species
    assert len(species) >= config["ensembl_min_genebuilds"]


# GENEBUILD SELECTION


@pytest.fixture
def selection():
    species_json = json.loads((FIXTURES / "species.json").read_text())
    return ensembl.select_genebuilds(species_json, _genomes())


@pytest.mark.unit
def test_select_takes_the_ensembl_genebuild_of_the_listed_assembly(selection):
    """Acanthochromis polyacanthus has two assemblies in species.json; the listed one should be chosen,
    not the newer GCA_021347895.1, which is a different assembly."""
    selected, _ = selection
    assert selected[0] == ensembl.Genebuild(
        "acanthochromis_polyacanthus", "GCA_002109545.1", "GCA_002109545.1", "ensembl", "2020_03", APOL_GFF3_PATH
    )


@pytest.mark.unit
def test_select_takes_a_newer_version_of_the_listed_accession(selection):
    """The genome list names GCA_003047355.1 for Amphiprion percula; species.json has only .2, which should
    be taken as a revision of the same assembly."""
    selected, _ = selection
    assert selected[1] == ensembl.Genebuild(
        "amphiprion_percula",
        "GCA_003047355.1",
        "GCA_003047355.2",
        "ensembl",
        "2023_06",
        "GCA/003/047/355/2/ensembl/2023_06/geneset/genes.gff3.gz",
    )


@pytest.mark.unit
def test_select_takes_the_imported_annotation_legacy_ensembl_served(selection):
    """S. cerevisiae S288C has only a 'community' genebuild (SGD's annotation), which the genome list names; it should
    be taken."""
    selected, _ = selection
    assert selected[2] == ensembl.Genebuild(
        "saccharomyces_cerevisiae", "GCA_000146045.2", "GCA_000146045.2", "community", "2018_10", YEAST_GFF3_PATH
    )
    assert len(selected) == 3


def _select_with_providers(species, accession, edit_providers):
    """Select from the fixtures after edit_providers() changes one assembly's genebuild_providers in place.

    Returns ``(provider, reason)`` for ``species``: the provider selected, or None and why there is none.
    """
    species_json = json.loads((FIXTURES / "species.json").read_text())
    (assembly,) = [
        entry["assemblies"][accession] for entry in species_json["species"].values() if accession in entry["assemblies"]
    ]
    edit_providers(assembly["genebuild_providers"])
    selected, unselected = ensembl.select_genebuilds(species_json, _genomes())
    providers = [g.provider for g in selected if g.species == species]
    reasons = [u["reason"] for u in unselected if u["species"] == species]
    return (providers or [None])[0], (reasons or [None])[0]


@pytest.mark.unit
@pytest.mark.parametrize("provider", ["braker", "refseq", "community"])
def test_select_refuses_a_provider_the_list_does_not_name(provider):
    """If Ensembl withdrew its Acanthochromis polyacanthus genebuild, another provider's should not be taken in its
    place, even as the only one: its gene IDs are not Ensembl's, but would be written as ENSEMBL CURIEs."""

    def replace_ensembl(providers):
        providers[provider] = providers.pop("ensembl")

    selected, reason = _select_with_providers("acanthochromis_polyacanthus", "GCA_002109545.1", replace_ensembl)
    assert selected is None
    assert reason == f"GCA_002109545.1 has no ensembl genebuild (it has: {provider})"


def _select_with_newer_versions(edit_by_version):
    """Select Acanthochromis polyacanthus after adding versions .2 and .3 of its listed assembly GCA_002109545.1.

    Each version is a copy of the fixture's .1 entry, whose genebuild_providers ``edit_by_version[version]``, if
    given, then changes in place. Returns ``(assembly, reason)``: the accession selected, or None and why not.
    """
    species_json = json.loads((FIXTURES / "species.json").read_text())
    (assemblies,) = [
        e["assemblies"] for e in species_json["species"].values() if "GCA_002109545.1" in e.get("assemblies", {})
    ]
    for version in (2, 3):
        assemblies[f"GCA_002109545.{version}"] = copy.deepcopy(assemblies["GCA_002109545.1"])
    for version, edit_providers in edit_by_version.items():
        edit_providers(assemblies[f"GCA_002109545.{version}"]["genebuild_providers"])
    selected, unselected = ensembl.select_genebuilds(species_json, _genomes())
    accessions = [g.assembly for g in selected if g.species == "acanthochromis_polyacanthus"]
    reasons = [u["reason"] for u in unselected if u["species"] == "acanthochromis_polyacanthus"]
    return (accessions or [None])[0], (reasons or [None])[0]


def _leave_only_refseq(providers):
    """Replace an assembly's ensembl genebuilds with refseq ones, whose IDs are not Ensembl's."""
    providers["refseq"] = providers.pop("ensembl")


def _remove_gff3s(providers):
    """Remove genes.gff3.gz from every ensembl genebuild of an assembly."""
    for genebuild in providers["ensembl"].values():
        del genebuild["paths"]["genebuild"]["files"]["annotations"]["genes.gff3.gz"]


@pytest.mark.unit
@pytest.mark.parametrize(
    "edit_by_version,expected",
    [
        ({}, "GCA_002109545.1"),
        ({1: _leave_only_refseq}, "GCA_002109545.3"),
        ({1: _remove_gff3s}, "GCA_002109545.3"),
        ({1: _leave_only_refseq, 3: _remove_gff3s}, "GCA_002109545.2"),
    ],
)
def test_select_falls_back_to_the_newest_version_with_a_usable_genebuild(edit_by_version, expected):
    """The listed version should be taken while it has a usable genebuild; once it has none, the genome should
    move to the newest version that does rather than drop out of the build."""
    assert _select_with_newer_versions(edit_by_version) == (expected, None)


@pytest.mark.unit
def test_select_gives_the_reason_for_every_version_it_tried():
    """If no version is usable, the report should say why for each, in the order they were tried."""
    edits = {1: _leave_only_refseq, 2: _leave_only_refseq, 3: _remove_gff3s}
    assert _select_with_newer_versions(edits) == (
        None,
        "GCA_002109545.1 has no ensembl genebuild (it has: refseq); "
        "GCA_002109545.3 has no ensembl genebuild with a genes.gff3.gz; "
        "GCA_002109545.2 has no ensembl genebuild (it has: refseq)",
    )


@pytest.mark.unit
@pytest.mark.parametrize("provider", ["refseq", "ensembl"])
def test_select_keeps_the_listed_annotation_beside_another_provider(provider):
    """A genebuild from another provider, even Ensembl, added beside yeast's 'community' one should not be taken in
    its place: the genome list decides whose annotation is used."""

    def add_provider(providers):
        providers[provider] = providers["community"]

    selected, _ = _select_with_providers("saccharomyces_cerevisiae", "GCA_000146045.2", add_provider)
    assert selected == "community"


@pytest.mark.unit
def test_select_reports_why_each_other_species_was_not_selected(selection):
    """Bos mutus is in species.json only as a different assembly; it should not be selected, and should say why."""
    _, unselected = selection
    assert unselected == [
        {
            "species": "bos_mutus",
            "listed_assembly": "GCA_000298355.1",
            "reason": "assembly (or a newer version of it) not in species.json",
        },
    ]


# DOWNLOAD

# Verbatim from GCA/002/109/545/1/ensembl/2020_03/geneset/md5sum.txt, fetched 2026-12-10.
APOL_MD5SUM = """eb3ab962e965a33d6ac2399e750f29c3  cdna.fa.bgz
e8459a8d0963ecf3f3e1bc71025dddb3  cdna.fa.bgz.fai
0a2076b17256c059703736419c058cee  cdna.fa.bgz.gzi
12485f7858d4f2f53783d9b96b04abb2  genes.embl.gz
2eae8a2727d6e2eff18023dcb9eab6dd  genes.gff3.bgz
f5ec3151959f477b4e624f30d58beeff  genes.gff3.bgz.csi
05049cc155a3a52a95b444cf6eb6d312  genes.gff3.gz
15008b25271a271f87f46d2dff6603df  genes.gtf.bgz
5e9249fe75b96e8a69ceca5dd65e7902  genes.gtf.bgz.csi
dab6a1b5562a63c184b9d56cd2561f70  genes.gtf.gz
e1a280956736b48aa9ab396dd1a5778a  pep.fa.bgz
844c3cfc0bfb1d9fe903119bfdb4aac5  pep.fa.bgz.fai
1ccc7645939cff10bce96ef2e3fc407b  pep.fa.bgz.gzi
824ab16cdf12f4c5c80e0a9621999ed3  xref.tsv.gz
"""


@pytest.mark.unit
def test_parse_md5sum_finds_the_named_file():
    """Should return genes.gff3.gz's hash, not that of genes.gff3.bgz or any other line."""
    assert ensembl.parse_md5sum(APOL_MD5SUM, "genes.gff3.gz") == "05049cc155a3a52a95b444cf6eb6d312"


@pytest.mark.unit
def test_parse_md5sum_raises_for_a_missing_file():
    """Should raise rather than skip the checksum when md5sum.txt doesn't list the file."""
    with pytest.raises(ValueError, match="genes.gff3.gz"):
        ensembl.parse_md5sum(APOL_MD5SUM.replace("genes.gff3.gz", "other.gz"), "genes.gff3.gz")


def _fake_ftp(root, md5_override=None):
    """Lay out the two fixture genebuilds under root like the FTP site, with md5sum.txt files; return its URL."""
    for name, path in [
        ("acanthochromis_polyacanthus.gff3", APOL_GFF3_PATH),
        ("saccharomyces_cerevisiae.gff3", YEAST_GFF3_PATH),
    ]:
        md5 = _gzip_fixture(name, root / path)
        (root / path).with_name("md5sum.txt").write_text(f"{md5_override or md5}  genes.gff3.gz\n")
    return root.as_uri() + "/"


@pytest.mark.unit
def test_download_genebuild_verifies_and_keeps_the_gff3(tmp_path):
    """Should download the GFF3 to the same relative path under the download directory."""
    base_url = _fake_ftp(tmp_path / "ftp")
    genebuild = ensembl.Genebuild("saccharomyces_cerevisiae", "", "", "community", "2018_10", YEAST_GFF3_PATH)
    out = ensembl.download_genebuild(base_url, genebuild, str(tmp_path / "ENSEMBL"))
    assert out == str(tmp_path / "ENSEMBL" / YEAST_GFF3_PATH)
    assert gzip.open(out, "rt").read() == (FIXTURES / "saccharomyces_cerevisiae.gff3").read_text()


@pytest.mark.unit
def test_download_genebuild_rejects_a_checksum_mismatch(tmp_path):
    """Should raise on an MD5 mismatch and leave no file behind, so a retry downloads it again."""
    base_url = _fake_ftp(tmp_path / "ftp", md5_override="0" * 32)
    genebuild = ensembl.Genebuild("saccharomyces_cerevisiae", "", "", "community", "2018_10", YEAST_GFF3_PATH)
    with pytest.raises(RuntimeError, match="MD5"):
        ensembl.download_genebuild(base_url, genebuild, str(tmp_path / "ENSEMBL"))
    assert not list((tmp_path / "ENSEMBL").rglob("genes.gff3.gz*"))


@pytest.mark.unit
def test_download_genebuild_accepts_only_the_pinned_md5_of_a_known_stale_md5sum(tmp_path, monkeypatch):
    """Should accept a KNOWN_STALE_MD5SUMS entry's MD5 in place of md5sum.txt's, and no other."""
    base_url = _fake_ftp(tmp_path / "ftp", md5_override="0" * 32)
    served_md5 = hashlib.md5((tmp_path / "ftp" / YEAST_GFF3_PATH).read_bytes()).hexdigest()
    genebuild = ensembl.Genebuild("saccharomyces_cerevisiae", "", "", "community", "2018_10", YEAST_GFF3_PATH)

    monkeypatch.setattr(ensembl, "KNOWN_STALE_MD5SUMS", {YEAST_GFF3_PATH: "1" * 32})
    with pytest.raises(RuntimeError, match="MD5"):
        ensembl.download_genebuild(base_url, genebuild, str(tmp_path / "ENSEMBL"))

    monkeypatch.setattr(ensembl, "KNOWN_STALE_MD5SUMS", {YEAST_GFF3_PATH: served_md5})
    out = ensembl.download_genebuild(base_url, genebuild, str(tmp_path / "ENSEMBL"))
    assert gzip.open(out, "rt").read() == (FIXTURES / "saccharomyces_cerevisiae.gff3").read_text()


@pytest.fixture
def pull_inputs(tmp_path, monkeypatch):
    """A fake FTP site with species.json and the two fixture genebuilds, and a genome list naming those two and
    Bos mutus, whose listed assembly species.json doesn't have. Returns the list's path and the site's URL."""
    base_url = _fake_ftp(tmp_path / "ftp")
    shutil.copy(FIXTURES / "species.json", tmp_path / "ftp" / "species.json")
    lines = (FIXTURES / "ensembl_genomes.tsv").read_text().splitlines(keepends=True)
    genomes = tmp_path / "ensembl_genomes.tsv"
    genomes.write_text("".join(line for line in lines if not line.startswith("amphiprion")))
    monkeypatch.setattr(ensembl, "REQUIRED_SPECIES", ("saccharomyces_cerevisiae",))
    return str(genomes), base_url


@pytest.fixture
def alternate_loci_source(tmp_path):
    """A config.yaml ensembl_alternate_loci_gff3s entry for the release-116 human fixture, served from file://."""
    gff3 = tmp_path / "legacy" / "pub" / "release-116" / "gff3" / "homo_sapiens" / "Homo_sapiens.gff3.gz"
    _gzip_fixture("homo_sapiens_release_116.gff3", gff3)
    return {
        "species": "homo_sapiens",
        "assembly": "GCA_000001405.29",
        "url": gff3.as_uri(),
        "sha256": hashlib.sha256(gff3.read_bytes()).hexdigest(),
    }


def _pull(ensembl_dir, pull_inputs, min_genebuilds=2, alternate_loci_sources=()):
    """Run pull_ensembl() on the fake site, which has two genebuilds to select; return the manifest's path."""
    genomes_file, organisms_url = pull_inputs
    manifest = ensembl_dir / "genesets.tsv"
    ensembl.pull_ensembl(
        str(ensembl_dir),
        genomes_file,
        str(manifest),
        str(ensembl_dir / "selection.json"),
        organisms_url,
        min_genebuilds,
        alternate_loci_sources,
    )
    return manifest


@pytest.mark.unit
def test_pull_ensembl_writes_selection_and_manifest(tmp_path, pull_inputs):
    """Should download both genebuilds and list them in the manifest, with the unselected species in the
    selection report."""
    ensembl_dir = tmp_path / "ENSEMBL"
    manifest = _pull(ensembl_dir, pull_inputs)
    assert ensembl.read_manifest(str(manifest)) == [
        ("acanthochromis_polyacanthus", str(ensembl_dir / APOL_GFF3_PATH)),
        ("saccharomyces_cerevisiae", str(ensembl_dir / YEAST_GFF3_PATH)),
    ]
    report = json.loads((ensembl_dir / "selection.json").read_text())
    assert report["species_json_last_updated"] == "2026-11-18T14:12:09.833461"
    assert [u["species"] for u in report["unselected"]] == ["bos_mutus"]


@pytest.mark.unit
def test_pull_ensembl_adds_only_the_genes_on_alternate_loci(tmp_path, pull_inputs, alternate_loci_source):
    """Should list a species' alternate loci after the genebuilds, with the genes and translations of the
    haplotype and patch sequences but not those of chromosome 6 or the unlocalized scaffold KI270726.1, which
    are the new platform's to keep or retire."""
    ensembl_dir = tmp_path / "ENSEMBL"
    manifest = _pull(ensembl_dir, pull_inputs, alternate_loci_sources=[alternate_loci_source])
    assert list(ensembl.read_manifest_ids(str(manifest)))[2:] == [
        ("homo_sapiens", ["ENSG00000284781", "ENSG00000204490"], ["ENSP00000494492", "ENSP00000365290"])
    ]
    report = json.loads((ensembl_dir / "selection.json").read_text())
    assert [(a["species"], a["genebuild"]) for a in report["alternate_loci"]] == [("homo_sapiens", "release-116")]


def _alternate_loci_genes(source, ensembl_dir):
    """Download a source's alternate loci and return the gene IDs in the file written."""
    return ensembl.read_gff3_ids(ensembl.download_alternate_loci(source, str(ensembl_dir)))[0]


@pytest.mark.unit
def test_download_alternate_loci_replaces_a_cached_file_the_config_no_longer_pins(tmp_path, alternate_loci_source):
    """If config.yaml's sha256 is changed to that of a new file at the same URL, a rerun over existing downloads
    should take the new file, not the one already there."""
    ensembl_dir = tmp_path / "ENSEMBL"
    assert _alternate_loci_genes(alternate_loci_source, ensembl_dir) == ["ENSG00000284781", "ENSG00000204490"]

    served = tmp_path / "legacy/pub/release-116/gff3/homo_sapiens/Homo_sapiens.gff3.gz"
    text = (FIXTURES / "homo_sapiens_release_116.gff3").read_text()
    with gzip.open(served, "wt") as outf:
        outf.writelines(line for line in text.splitlines(keepends=True) if not line.startswith("HG76_PATCH\t"))
    source = alternate_loci_source | {"sha256": hashlib.sha256(served.read_bytes()).hexdigest()}
    assert _alternate_loci_genes(source, ensembl_dir) == ["ENSG00000204490"]


@pytest.mark.unit
def test_download_alternate_loci_checks_a_cached_file_against_the_config(tmp_path, alternate_loci_source):
    """Should raise if neither the cached file nor the one served is the one config.yaml pins."""
    ensembl_dir = tmp_path / "ENSEMBL"
    ensembl.download_alternate_loci(alternate_loci_source, str(ensembl_dir))
    with pytest.raises(RuntimeError, match="SHA-256"):
        ensembl.download_alternate_loci(alternate_loci_source | {"sha256": "0" * 64}, str(ensembl_dir))


@pytest.mark.unit
def test_download_alternate_loci_filters_a_cached_file_again(tmp_path, alternate_loci_source, monkeypatch):
    """A rerun should apply the current PRIMARY_SEQUENCE_NAME, without downloading the pinned file again."""
    ensembl_dir = tmp_path / "ENSEMBL"
    ensembl.download_alternate_loci(alternate_loci_source, str(ensembl_dir))
    (tmp_path / "legacy/pub/release-116/gff3/homo_sapiens/Homo_sapiens.gff3.gz").unlink()
    monkeypatch.setattr(ensembl, "PRIMARY_SEQUENCE_NAME", re.compile(r"6|KI270726\.1|HG76_PATCH"))
    assert _alternate_loci_genes(alternate_loci_source, ensembl_dir) == ["ENSG00000204490"]


@pytest.mark.unit
def test_download_alternate_loci_rejects_a_checksum_mismatch(tmp_path, alternate_loci_source):
    """Should raise if the frozen file is not the one config.yaml pins, and leave no file behind."""
    source = alternate_loci_source | {"sha256": "0" * 64}
    with pytest.raises(RuntimeError, match="SHA-256"):
        ensembl.download_alternate_loci(source, str(tmp_path / "ENSEMBL"))
    assert not list((tmp_path / "ENSEMBL").rglob("*.gff3.gz*"))


@pytest.mark.unit
@pytest.mark.parametrize(
    "sequence,primary",
    [
        ("6", True),
        ("X", True),
        ("MT", True),
        ("KI270711.1", True),  # unlocalized human scaffold, in the new platform's GFF3
        ("KN147632.2", True),  # unplaced zebrafish scaffold, likewise
        ("HSCHR6_MHC_COX_CTG1", False),
        ("HSCHR19KIR_FH05_A_HAP_CTG3_1", False),
        ("HG76_PATCH", False),
        ("ALT_CTG7_1_14", False),  # zebrafish
    ],
)
def test_primary_sequence_names(sequence, primary):
    """Should tell chromosomes and INSDC-named scaffolds from Ensembl's names for alternate loci and patches."""
    assert bool(ensembl.PRIMARY_SEQUENCE_NAME.fullmatch(sequence)) == primary


@pytest.mark.unit
@pytest.mark.parametrize(
    "required,reason",
    [
        ("bos_mutus", r"assembly \(or a newer version of it\) not in species.json"),
        ("homo_sapiens", "not in the genome list"),
    ],
)
def test_pull_ensembl_says_why_a_required_species_is_unselected(tmp_path, pull_inputs, monkeypatch, required, reason):
    """Should refuse to write a manifest when a required species has no genebuild, and give the reason in the
    error itself, since Snakemake deletes selection.json when the rule fails."""
    monkeypatch.setattr(ensembl, "REQUIRED_SPECIES", ("saccharomyces_cerevisiae", required))
    with pytest.raises(RuntimeError, match=f"{required}.*: {reason}"):
        _pull(tmp_path / "ENSEMBL", pull_inputs)
    assert not (tmp_path / "ENSEMBL" / "genesets.tsv").exists()


@pytest.mark.unit
def test_pull_ensembl_raises_when_too_few_genebuilds_are_selected(tmp_path, pull_inputs):
    """Should fail before downloading anything, naming each unselected species and why, when fewer genebuilds
    are selected than min_genebuilds, even though every required species is among them."""
    with pytest.raises(RuntimeError, match="(?s)Only 2 genebuilds.*at least 3.*bos_mutus.*not in species.json"):
        _pull(tmp_path / "ENSEMBL", pull_inputs, min_genebuilds=3)
    assert not list((tmp_path / "ENSEMBL").rglob("genes.gff3.gz"))


# GFF3 IDS


@pytest.mark.unit
def test_read_gff3_ids_takes_every_gene_feature_and_each_translation_once(tmp_path):
    """Should take gene, ncRNA_gene and pseudogene IDs, and one protein ID despite 27 CDS lines."""
    _gzip_fixture("acanthochromis_polyacanthus.gff3", tmp_path / "apol.gff3.gz")
    genes, proteins = ensembl.read_gff3_ids(tmp_path / "apol.gff3.gz")
    assert genes == ["ENSAPOG00000024566", "ENSAPOG00000024072", "ENSAPOG00000002615"]
    assert proteins == ["ENSAPOP00000034950"]


@pytest.mark.unit
def test_read_gff3_ids_keeps_yeast_gene_ids_that_are_also_translation_ids(tmp_path):
    """SGD's annotation names translation YOR125C after its gene; both lists should include it, and the
    protein writer (not this reader) decides which pipeline gets it."""
    _gzip_fixture("saccharomyces_cerevisiae.gff3", tmp_path / "yeast.gff3.gz")
    genes, proteins = ensembl.read_gff3_ids(tmp_path / "yeast.gff3.gz")
    assert genes == ["ETS1-1", "YOR125C"]
    assert proteins == ["YOR125C"]


# MANIFEST


def _manifest_of(tmp_path, gff3_text):
    """Write a manifest naming one yeast genebuild whose genes.gff3.gz holds gff3_text; return its path."""
    gff3 = tmp_path / YEAST_GFF3_PATH
    gff3.parent.mkdir(parents=True)
    with gzip.open(gff3, "wt") as outf:
        outf.write(gff3_text)
    genebuild = ensembl.Genebuild("saccharomyces_cerevisiae", "", "", "community", "2018_10", YEAST_GFF3_PATH)
    ensembl.write_manifest(str(tmp_path / "genesets.tsv"), [genebuild])
    return str(tmp_path / "genesets.tsv")


@pytest.mark.unit
def test_read_manifest_ids_yields_each_genebuilds_ids(tmp_path):
    """Should give the species with its gene and translation IDs."""
    manifest = _manifest_of(tmp_path, (FIXTURES / "saccharomyces_cerevisiae.gff3").read_text())
    assert list(ensembl.read_manifest_ids(manifest)) == [
        ("saccharomyces_cerevisiae", ["ETS1-1", "YOR125C"], ["YOR125C"])
    ]


@pytest.mark.unit
@pytest.mark.parametrize(
    "old,new,missing",
    [("ID=gene:", "ID=", "no gene IDs"), ("protein_id=", "protein=", "no protein IDs")],
    ids=["gene prefix dropped", "protein_id dropped"],
)
def test_read_manifest_ids_rejects_a_genebuild_without_ids(tmp_path, old, new, missing):
    """Should raise, naming the species and file, if a provider changes its GFF3 so that no gene or no
    translation ID is recognised, rather than leave that genome out of the build."""
    text = (FIXTURES / "saccharomyces_cerevisiae.gff3").read_text()
    assert old in text
    manifest = _manifest_of(tmp_path, text.replace(old, new))
    with pytest.raises(ValueError, match=f"saccharomyces_cerevisiae.*{YEAST_GFF3_PATH}.*{missing}"):
        list(ensembl.read_manifest_ids(manifest))


@pytest.mark.unit
def test_read_manifest_rejects_unexpected_columns(tmp_path):
    """Should raise on a manifest whose header isn't MANIFEST_COLUMNS, e.g. one from an older handler."""
    manifest = tmp_path / "genesets.tsv"
    manifest.write_text("species\tpath\nhomo_sapiens\tx.gff3.gz\n")
    with pytest.raises(ValueError, match="columns"):
        ensembl.read_manifest(str(manifest))


# LIVE FTP


@pytest.mark.network
def test_live_selection_covers_the_required_species():
    """species.json should still parse, and the selection should find a genebuild for every required species and at
    least as many as a build requires (all 267 in the genome list, on 2026-12-17)."""
    config = get_config()
    species_json = ensembl.fetch_species_json(config["ensembl_organisms_url"] + "species.json")
    selected, unselected = ensembl.select_genebuilds(species_json, ensembl.read_genome_list(str(GENOME_LIST)))
    assert set(ensembl.REQUIRED_SPECIES) <= {g.species for g in selected}
    assert len(selected) >= config["ensembl_min_genebuilds"], (
        f"Only {len(selected)} genebuilds selected; unselected: {unselected}"
    )


@pytest.mark.network
@pytest.mark.parametrize("path,pinned_md5", sorted(ensembl.KNOWN_STALE_MD5SUMS.items()))
def test_live_known_stale_md5sums_are_still_needed(path, pinned_md5):
    """Each KNOWN_STALE_MD5SUMS entry should still be needed and still right: md5sum.txt still disagrees with
    the file Ensembl serves, and that file still has the pinned MD5.

    The entry for the Wuzhishan pig is reported upstream in #1392. Once md5sum.txt agrees with the file, remove
    the entry and close that issue (each entry's comment names its issue).
    """
    url = urllib.parse.urljoin(get_config()["ensembl_organisms_url"], path)
    md5sum_url = urllib.parse.urljoin(url, ensembl.GENESET_MD5SUM)
    listed_md5 = ensembl.parse_md5sum(fetch_url_bytes(md5sum_url).decode("utf-8"), path.rsplit("/", 1)[1])
    served_md5 = hashlib.md5(fetch_url_bytes(url)).hexdigest()
    assert listed_md5 != served_md5, (
        f"{md5sum_url} now gives {url} its served MD5 {served_md5}: remove its KNOWN_STALE_MD5SUMS entry "
        "and close the issue its comment names"
    )
    assert served_md5 == pinned_md5, (
        f"{url} has changed (MD5 {served_md5}, pinned {pinned_md5}), and md5sum.txt still gives {listed_md5}: "
        "check the new file before updating or removing its KNOWN_STALE_MD5SUMS entry"
    )
