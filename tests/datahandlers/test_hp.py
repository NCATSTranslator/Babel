"""Tests for src/datahandlers/hp.py: reading HP's SNOMED CT mappings from the two files config.yaml pins.

The fixtures in tests/data/hp/ are copied verbatim from those files: hpo-snomed.sssom.tsv is the 2026-10-04
snapshot's header and its rows for HP:0000016, HP:0000122 and HP:0000294; hp-2026-06-23.obo is that release's
first two lines and its stanzas for the same terms, HP:0002697, HP:0008780 and HP:0046507.
"""

import hashlib
from pathlib import Path

import pytest

from src.datahandlers import hp
from src.util import get_config
from src.utils import http_download

FIXTURES = Path(__file__).parent.parent / "data" / "hp"
CURATED = FIXTURES / "hpo-snomed.sssom.tsv"
LEGACY = FIXTURES / "hp-2026-06-23.obo"


@pytest.mark.unit
def test_read_curated_snomed_keeps_only_exact_matches_but_covers_every_term():
    """HP:0000016 "Urinary retention" has an exactMatch; HP:0000122 "Unilateral renal agenesis" only a broadMatch,
    and HP:0000294 "Low anterior hairline" sssom:NoTermFound. All three are covered; only the first has a code."""
    exact, covered = hp.read_curated_snomed(CURATED)
    assert exact == {"HP:0000016": {"SNOMEDCT:267064002"}}
    assert covered == {"HP:0000016", "HP:0000122", "HP:0000294"}


@pytest.mark.unit
def test_read_curated_snomed_rejects_an_exact_match_to_another_vocabulary(tmp_path):
    """An exactMatch whose object is neither a SCTID nor sssom:NoTermFound is a shape to look at, not to read."""
    sssom = tmp_path / "hpo-snomed.sssom.tsv"
    sssom.write_text(CURATED.read_text().replace("SCTID:267064002", "MONDO:0000001"))
    with pytest.raises(ValueError, match="MONDO:0000001"):
        hp.read_curated_snomed(sssom)


@pytest.mark.unit
def test_read_legacy_snomed_reads_snomed_xrefs_only():
    """Every SNOMED CT xref becomes a SNOMEDCT CURIE, whether spelled SNOMEDCT_US or, as on HP:0046507 "Bradypnea",
    SNOMED_CT; Fyler and UMLS xrefs are ignored, and a term with no SNOMED CT xref (HP:0000294) is absent."""
    assert hp.read_legacy_snomed(LEGACY) == {
        "HP:0000016": {"SNOMEDCT:130951007", "SNOMEDCT:267064002", "SNOMEDCT:449491000124101"},
        "HP:0000122": {"SNOMEDCT:55726006"},
        "HP:0002697": {"SNOMEDCT:11240000", "SNOMEDCT:29307005"},
        "HP:0008780": {"SNOMEDCT:10155006"},
        "HP:0046507": {"SNOMEDCT:86684002"},
    }


@pytest.mark.unit
def test_read_legacy_snomed_skips_obsolete_terms(tmp_path):
    """An obsoleted term's xrefs should not be read. HP 2026-06-23 has no obsolete term with a SNOMED CT xref, so
    this marks a real stanza obsolete."""
    obo = tmp_path / "hp.obo"
    obo.write_text(
        LEGACY.read_text().replace("xref: SNOMEDCT_US:10155006\n", "xref: SNOMEDCT_US:10155006\nis_obsolete: true\n")
    )
    assert "HP:0008780" not in hp.read_legacy_snomed(obo)


@pytest.mark.unit
def test_read_legacy_snomed_rejects_a_code_that_is_not_a_concept_id(tmp_path):
    obo = tmp_path / "hp.obo"
    obo.write_text(LEGACY.read_text().replace("SNOMEDCT_US:10155006", "SNOMEDCT_US:10155006x"))
    with pytest.raises(ValueError, match="10155006x"):
        hp.read_legacy_snomed(obo)


@pytest.mark.unit
def test_pull_hp_snomedct_sources_checks_each_file_against_its_pin(tmp_path):
    """Should download both files, and refuse one whose SHA-256 isn't the pinned one."""
    curated = {"url": CURATED.as_uri(), "sha256": hashlib.sha256(CURATED.read_bytes()).hexdigest()}
    legacy = {"url": LEGACY.as_uri(), "sha256": hashlib.sha256(LEGACY.read_bytes()).hexdigest()}
    hp.pull_hp_snomedct_sources(curated, legacy, str(tmp_path / "c.tsv"), str(tmp_path / "l.obo"))
    assert (tmp_path / "l.obo").read_bytes() == LEGACY.read_bytes()
    with pytest.raises(RuntimeError, match="SHA-256"):
        hp.pull_hp_snomedct_sources(
            curated, legacy | {"sha256": "0" * 64}, str(tmp_path / "c.tsv"), str(tmp_path / "l2.obo")
        )


@pytest.mark.network
def test_curated_snomed_snapshot_is_current():
    """Monarch's latest/ HPO-SNOMED CT set should be the snapshot config.yaml pins.

    The curated set is a work in progress, so a newer one may cover more HP terms. If this fails, find the dated
    directory under https://data.monarchinitiative.org/mappings/ that serves the new file, and move
    disease_hp_snomedct.curated's url and sha256 to it.
    """
    pinned = get_config()["disease_hp_snomedct"]["curated"]
    latest = http_download.fetch_url_bytes("https://data.monarchinitiative.org/mappings/latest/hpo-snomed.sssom.tsv")
    assert hashlib.sha256(latest).hexdigest() == pinned["sha256"], (
        f"Monarch's latest hpo-snomed.sssom.tsv is not the one config.yaml pins ({pinned['url']})"
    )


@pytest.mark.network
def test_pinned_hp_snomedct_sources_are_served(tmp_path):
    """Both pinned URLs should still serve the pinned files."""
    sources = get_config()["disease_hp_snomedct"]
    hp.pull_hp_snomedct_sources(
        sources["curated"], sources["legacy_hp"], str(tmp_path / "curated.tsv"), str(tmp_path / "legacy.obo")
    )
