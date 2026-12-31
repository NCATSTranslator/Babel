"""Tests for src/datahandlers/chebi.py: ChEBI's ontology file, and the check that a download is one release."""

import gzip
import shutil
from dataclasses import replace
from pathlib import Path

import pytest
import yaml

from src.datahandlers import chebi
from src.datahandlers.chebi import check_chebi_release, read_chebi_ontology

# The header of chebi_lite.obo, 41 of its terms and one Typedef, verbatim from release 258 (dated 2026-12-17): a racemate, a
# mixture, a peptide, CHEBI:28675 "dextrin" and the role CHEBI:15339 "acceptor" with every term above them;
# CHEBI:36342 "subatomic particle", which is under neither root; CHEBI:13218, one of the entries ChEBI has withdrawn
# but still lists, without a name, because other IDs were merged into it; and the obsolete CHEBI:27189.
CHEBI_LITE_EXCERPT = Path(__file__).parent.parent / "data" / "chebi" / "chebi_lite_excerpt.obo"


@pytest.fixture(scope="module")
def ontology():
    return read_chebi_ontology(str(CHEBI_LITE_EXCERPT))


@pytest.mark.unit
def test_read_chebi_ontology_reads_the_release_and_the_published_terms(ontology):
    """The withdrawn and obsolete terms have no name, and compounds.tsv has neither, so they are not published."""
    assert ontology.version == "chebi/258"
    assert ontology.names["CHEBI:28675"] == "dextrin"
    assert not {"CHEBI:13218", "CHEBI:27189"} & set(ontology.names)
    assert all(curie.startswith("CHEBI:") for curie in ontology.names)  # not the Typedef BFO:0000051


@pytest.mark.unit
def test_read_chebi_ontology_reads_secondary_ids_of_withdrawn_terms_too(ontology):
    """secondary_ids.tsv has both kinds, so leaving one out would make the release check fail."""
    assert ("CHEBI:28675", "CHEBI:23652") in ontology.secondary_ids
    assert ("CHEBI:13218", "CHEBI:13668") in ontology.secondary_ids


@pytest.mark.unit
def test_descendants_follows_is_a_to_any_depth_and_includes_the_root(ontology):
    roles = ontology.descendants("CHEBI:50906")
    assert roles == {"CHEBI:50906", "CHEBI:51086", "CHEBI:15339"}
    chemicals = ontology.descendants("CHEBI:24431")
    assert {"CHEBI:24431", "CHEBI:749672", "CHEBI:28675"} <= chemicals
    assert not chemicals & (roles | {"CHEBI:36342"})


@pytest.mark.unit
@pytest.mark.parametrize("root", ["CHEBI:28675", "CHEBI:999999999"])
def test_descendants_raises_on_a_root_without_any(ontology, root):
    """A root ChEBI has renumbered or emptied would otherwise give an empty ids file, or untyped chemicals."""
    with pytest.raises(ValueError, match=root):
        ontology.descendants(root)


@pytest.mark.unit
def test_read_chebi_ontology_raises_on_a_file_without_a_release(tmp_path):
    truncated = tmp_path / "chebi_lite.obo"
    truncated.write_text("format-version: 1.2\n\n[Term]\nid: CHEBI:24431\nname: chemical entity\n")
    with pytest.raises(ValueError, match="data-version"):
        read_chebi_ontology(str(truncated))


COMPOUNDS_HEADER = "id\tname\tascii_name\n"


def _write_release(tmp_path, ontology, sdf_ids=("CHEBI:28675",)):
    """Write a compounds.tsv, secondary_ids.tsv and SDF that agree with `ontology`; return their paths in order."""
    compounds, secondary_ids, sdf = (tmp_path / n for n in ("compounds.tsv", "secondary_ids.tsv", "chebi.sdf"))
    compounds.write_text(
        COMPOUNDS_HEADER + "".join(f"{c.removeprefix('CHEBI:')}\t{n}\t{n}\n" for c, n in ontology.names.items())
    )
    secondary_ids.write_text(
        "compound_id\tsecondary_id\n"
        + "".join(
            f"{a.removeprefix('CHEBI:')}\t{b.removeprefix('CHEBI:')}\n" for a, b in sorted(ontology.secondary_ids)
        )
    )
    sdf.write_text("".join(f"\n  Marvin\n\nM  END\n> <ChEBI ID>\n{curie}\n\n$$$$\n" for curie in sdf_ids))
    return str(compounds), str(secondary_ids), str(sdf)


@pytest.mark.unit
def test_check_chebi_release_accepts_files_of_one_release(tmp_path, ontology):
    check_chebi_release(ontology, *_write_release(tmp_path, ontology))


@pytest.mark.unit
@pytest.mark.parametrize("in_ontology", [True, False])
def test_check_chebi_release_raises_when_the_entries_differ(tmp_path, ontology, in_ontology):
    """An entry that only one of the ontology and compounds.tsv has means they are from different releases."""
    files = _write_release(tmp_path, ontology)
    names = dict(ontology.names)
    if in_ontology:
        names["CHEBI:757244"] = "new"
    else:
        del names["CHEBI:28675"]
    with pytest.raises(ValueError, match="CHEBI:757244" if in_ontology else "CHEBI:28675"):
        check_chebi_release(replace(ontology, names=names), *files)


@pytest.mark.unit
def test_check_chebi_release_raises_when_the_secondary_ids_differ(tmp_path, ontology):
    files = _write_release(tmp_path, ontology)
    older = replace(ontology, secondary_ids=ontology.secondary_ids - {("CHEBI:28675", "CHEBI:23652")})
    with pytest.raises(ValueError, match="CHEBI:23652"):
        check_chebi_release(older, *files)


@pytest.mark.unit
def test_check_chebi_release_raises_when_a_retired_id_is_still_published(tmp_path, ontology):
    """It would be in the ids file as well as its replacement's clique, so in two cliques (#1125)."""
    both = replace(ontology, names={**ontology.names, "CHEBI:23652": "dextrins"})
    with pytest.raises(ValueError, match="CHEBI:23652"):
        check_chebi_release(both, *_write_release(tmp_path, both))


@pytest.mark.unit
def test_check_chebi_release_raises_when_the_sdf_has_an_unknown_entry(tmp_path, ontology):
    with pytest.raises(ValueError, match="CHEBI:757244"):
        check_chebi_release(ontology, *_write_release(tmp_path, ontology, sdf_ids=("CHEBI:28675", "CHEBI:757244")))


@pytest.mark.unit
def test_check_chebi_release_raises_when_the_sdf_has_no_entry_ids(tmp_path, ontology):
    """If ChEBI renames the SDF's ID tag, the check must say so rather than pass on nothing."""
    with pytest.raises(ValueError, match="ChEBI ID"):
        check_chebi_release(ontology, *_write_release(tmp_path, ontology, sdf_ids=()))


def _fake_downloads(monkeypatch, tmp_path, ontology):
    """Point pull_chebi() at tmp_path and have both download functions copy local files; return the URLs fetched."""
    downloads = tmp_path / "downloads"
    (downloads / "CHEBI").mkdir(parents=True)  # make_local_name() creates it
    release = tmp_path / "release"
    release.mkdir()
    compounds, secondary_ids, sdf = _write_release(release, ontology)
    sources = {
        "CHEBI/compounds.tsv": compounds,
        "CHEBI/secondary_ids.tsv": secondary_ids,
        "CHEBI/ChEBI_complete.sdf": sdf,
    }

    def fake_ftp(site, directory, file, decompress_data, outfilename):
        out = downloads / outfilename
        if outfilename in sources:
            shutil.copy(sources[outfilename], out)
        else:
            out.write_text("")

    urls = []

    def fake_download_url(url, out_path):
        urls.append(url)
        with gzip.open(out_path, "wb") as out:
            out.write(CHEBI_LITE_EXCERPT.read_bytes())

    monkeypatch.setattr(chebi, "make_local_name", lambda name, subpath: str(downloads / subpath / name))
    monkeypatch.setattr(chebi, "pull_via_ftp", fake_ftp)
    monkeypatch.setattr(chebi, "download_url", fake_download_url)
    return downloads / "CHEBI", urls


@pytest.mark.unit
def test_pull_chebi_downloads_the_ontology_and_records_its_release(tmp_path, monkeypatch, ontology):
    chebi_dir, urls = _fake_downloads(monkeypatch, tmp_path, ontology)

    chebi.pull_chebi(str(chebi_dir / "metadata.yaml"))

    assert urls == ["https://ftp.ebi.ac.uk/pub/databases/chebi/ontology/chebi_lite.obo.gz"]
    assert read_chebi_ontology(str(chebi_dir / "chebi_lite.obo.gz")).version == "chebi/258"
    metadata = yaml.safe_load((chebi_dir / "metadata.yaml").read_text())
    assert [source["version"] for source in metadata["sources"]] == ["chebi/258"]


@pytest.mark.unit
def test_pull_chebi_raises_when_the_download_mixes_releases(tmp_path, monkeypatch, ontology):
    """ChEBI's files are replaced one by one on release day, so a download then can mix two releases."""
    older = replace(ontology, names={k: v for k, v in ontology.names.items() if k != "CHEBI:749672"})
    chebi_dir, _ = _fake_downloads(monkeypatch, tmp_path, older)

    with pytest.raises(ValueError, match="CHEBI:749672"):
        chebi.pull_chebi(str(chebi_dir / "metadata.yaml"))
    assert not (chebi_dir / "metadata.yaml").exists()
