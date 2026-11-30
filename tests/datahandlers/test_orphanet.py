"""Unit tests for src/datahandlers/orphanet.py: locating the nomenclature XML inside the pack."""

import pytest

from src.datahandlers.orphanet import find_nomenclature_xml

# Member names copied verbatim from `unzip -Z1` of the 2026 pack
# (https://www.orphacode.org/data/packs/Orphanet_Nomenclature_Pack_EN.zip, downloaded 2026-11-30): the
# folder entries, a classification XML and the two nomenclature spreadsheets sit beside the XML we want.
PACK_2026_MEMBERS = [
    "Orphanet_Nomenclature_Pack_EN/",
    "Orphanet_Nomenclature_Pack_EN/Classifications/",
    "Orphanet_Nomenclature_Pack_EN/Classifications/ORPHAclassification_146_rare_cardiac_diseases_en_2026.xml",
    "Orphanet_Nomenclature_Pack_EN/ORPHAnomenclature_diff_en_2026.xlsx",
    "Orphanet_Nomenclature_Pack_EN/ORPHAnomenclature_en_2026.xml",
    "Orphanet_Nomenclature_Pack_EN/ORPHAnomenclature_MasterFile_en_2026.xlsx",
]


# FINDING THE NOMENCLATURE XML


@pytest.mark.unit
def test_find_nomenclature_xml_in_2026_pack():
    """The 2026 pack's year-suffixed nomenclature XML should be picked out from its siblings."""
    assert find_nomenclature_xml(PACK_2026_MEMBERS) == "Orphanet_Nomenclature_Pack_EN/ORPHAnomenclature_en_2026.xml"


@pytest.mark.unit
def test_find_nomenclature_xml_in_2025_pack():
    """The 2025 pack's member name (verbatim from orphacode.org's previous_versions
    Orphanet_Nomenclature_Pack_EN_2025.zip) should match too, so a new release year needs no code change."""
    assert (
        find_nomenclature_xml(["Orphanet_Nomenclature_Pack_EN/ORPHAnomenclature_en_2025.xml"])
        == "Orphanet_Nomenclature_Pack_EN/ORPHAnomenclature_en_2025.xml"
    )


@pytest.mark.unit
def test_find_nomenclature_xml_raises_when_missing():
    """A pack without the nomenclature XML should raise rather than yield empty labels."""
    without_xml = [m for m in PACK_2026_MEMBERS if not m.endswith("ORPHAnomenclature_en_2026.xml")]
    with pytest.raises(ValueError, match="found \\[\\]"):
        find_nomenclature_xml(without_xml)


@pytest.mark.unit
def test_find_nomenclature_xml_raises_when_ambiguous():
    """Two candidate XMLs should raise rather than pick one arbitrarily."""
    with pytest.raises(ValueError, match="exactly one"):
        find_nomenclature_xml(PACK_2026_MEMBERS + ["Orphanet_Nomenclature_Pack_EN/ORPHAnomenclature_en_2025.xml"])
