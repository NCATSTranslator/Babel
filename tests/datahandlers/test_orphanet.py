"""Tests for src/datahandlers/orphanet.py: the one place Babel's Orphanet CURIE form is decided, locating the
nomenclature XML inside the pack, and which disorders the ingest keeps."""

from zipfile import ZipFile

import pytest

from src.datahandlers.orphanet import (
    find_nomenclature_xml,
    is_orphanet_curie,
    normalize_orphanet_curie,
    pull_orphanet_labels_and_synonyms,
)

# CURIE SPELLINGS


@pytest.mark.unit
@pytest.mark.parametrize(
    "curie",
    [
        "orphanet:558",  # Babel's spelling before Biolink v4.4.5
        "Orphanet:558",  # MONDO and HP, and Text.opt_to_curie() of an orpha.net IRI
        "ORDO:558",  # DOID
        "ORDO:Orphanet_558",  # Biolink's own form, which must come back unchanged
    ],
)
def test_every_orphanet_spelling_becomes_biolinks(curie):
    """Every spelling should reach Biolink's ORDO:Orphanet_<n>, so the sources' Orphanet xrefs join the ingest's ids."""
    assert normalize_orphanet_curie(curie) == "ORDO:Orphanet_558"


@pytest.mark.unit
@pytest.mark.parametrize("curie", ["MONDO:0007947", "ORDO:", "no-colon"])
def test_other_curies_are_left_alone(curie):
    """A CURIE of another prefix, or one with no local id, is not an Orphanet term to rewrite."""
    assert normalize_orphanet_curie(curie) == curie


@pytest.mark.unit
def test_is_orphanet_curie_accepts_every_spelling_and_nothing_else():
    """EFO and CLO drop Orphanet xrefs with this; missing a spelling would let them back into the concords."""
    assert all(is_orphanet_curie(c) for c in ["Orphanet:558", "orphanet:558", "ORDO:Orphanet_558", "Orphanet_558"])
    assert not is_orphanet_curie("MONDO:0007947")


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


# DISORDER STATUS

# One disorder of each kind the ingest treats differently, copied verbatim from
# Orphanet_Nomenclature_Pack_EN/ORPHAnomenclature_en_2026.xml (the 2026 pack, downloaded 2026-12-02), except that each
# record's SummaryInformationList (its definition) and AggregationLevelSection are cut. In order: 166024 (Active),
# 166038 (Active: Historical Entity), 166305 (Inactive: Obsolete), 166068 (Inactive: Deprecated, moved to 166063) and
# 771 (Inactive: Non rare disease in Europe).
DISORDERS_2026 = """\
    <Disorder id="17601">
      <OrphaCode>166024</OrphaCode>
      <ExpertLink lang="en">http://www.orpha.net/consor/cgi-bin/OC_Exp.php?lng=en&amp;Expert=166024</ExpertLink>
      <Name lang="en">Multiple epiphyseal dysplasia-macrocephaly-facial dysmorphism syndrome</Name>
      <FlagValue>1</FlagValue>
      <Totalstatus lang="en">Active</Totalstatus>
      <SynonymList count="1">
        <Synonym lang="en">Multiple epiphyseal dysplasia, Al-Gazali type</Synonym>
      </SynonymList>
      <DisorderType id="21394">
        <Name lang="en">Disease</Name>
      </DisorderType>
      <ClassificationLevel id="36547">
        <Name lang="en">Disorder</Name>
      </ClassificationLevel>
      <DisorderDisorderAssociationList count="0">
      </DisorderDisorderAssociationList>
    </Disorder>
    <Disorder id="17605">
      <OrphaCode>166038</OrphaCode>
      <ExpertLink lang="en">http://www.orpha.net/consor/cgi-bin/OC_Exp.php?lng=en&amp;Expert=166038</ExpertLink>
      <Name lang="en">Metaphyseal chondrodysplasia, Kaitila type</Name>
      <FlagValue>513</FlagValue>
      <Totalstatus lang="en">Active: Historical Entity</Totalstatus>
      <SynonymList count="0">
      </SynonymList>
      <DisorderType id="21394">
        <Name lang="en">Disease</Name>
      </DisorderType>
      <ClassificationLevel id="36547">
        <Name lang="en">Disorder</Name>
      </ClassificationLevel>
      <DisorderDisorderAssociationList count="0">
      </DisorderDisorderAssociationList>
    </Disorder>
    <Disorder id="17634">
      <OrphaCode>166305</OrphaCode>
      <ExpertLink lang="en">http://www.orpha.net/consor/cgi-bin/OC_Exp.php?lng=en&amp;Expert=166305</ExpertLink>
      <Name lang="en">OBSOLETE: Benign infantile seizures associated with mild gastroenteritis</Name>
      <FlagValue>8208</FlagValue>
      <Totalstatus lang="en">Inactive: Obsolete</Totalstatus>
      <SynonymList count="0">
      </SynonymList>
      <DisorderType id="21394">
        <Name lang="en">Disease</Name>
      </DisorderType>
      <ClassificationLevel id="36547">
        <Name lang="en">Disorder</Name>
      </ClassificationLevel>
      <DisorderDisorderAssociationList count="1">
        <DisorderDisorderAssociation>
          <TargetDisorder id="32248">
            <OrphaCode>693802</OrphaCode>
            <Name lang="en">Neonatal/infantile-onset epilepsy syndrome</Name>
          </TargetDisorder>
          <RootDisorder id="17634" cycle="true"/>
          <DisorderDisorderAssociationType id="27341">
            <Name lang="en">Referred to</Name>
          </DisorderDisorderAssociationType>
        </DisorderDisorderAssociation>
      </DisorderDisorderAssociationList>
    </Disorder>
    <Disorder id="17609">
      <OrphaCode>166068</OrphaCode>
      <ExpertLink lang="en">http://www.orpha.net/consor/cgi-bin/OC_Exp.php?lng=en&amp;Expert=166068</ExpertLink>
      <Name lang="en">Pontocerebellar hypoplasia type 5</Name>
      <FlagValue>8449</FlagValue>
      <Totalstatus lang="en">Inactive: Deprecated</Totalstatus>
      <SynonymList count="2">
        <Synonym lang="en">PCH5</Synonym>
        <Synonym lang="en">Fetal-onset olivopontocerebellar hypoplasia</Synonym>
      </SynonymList>
      <DisorderType id="21401">
        <Name lang="en">Malformation syndrome</Name>
      </DisorderType>
      <ClassificationLevel id="36547">
        <Name lang="en">Disorder</Name>
      </ClassificationLevel>
      <DisorderDisorderAssociationList count="1">
        <DisorderDisorderAssociation>
          <TargetDisorder id="17608">
            <OrphaCode>166063</OrphaCode>
            <Name lang="en">Pontocerebellar hypoplasia type 4</Name>
          </TargetDisorder>
          <RootDisorder id="17609" cycle="true"/>
          <DisorderDisorderAssociationType id="21471">
            <Name lang="en">Moved to</Name>
          </DisorderDisorderAssociationType>
        </DisorderDisorderAssociation>
      </DisorderDisorderAssociationList>
    </Disorder>
    <Disorder id="34">
      <OrphaCode>771</OrphaCode>
      <ExpertLink lang="en">http://www.orpha.net/consor/cgi-bin/OC_Exp.php?lng=en&amp;Expert=771</ExpertLink>
      <Name lang="en">NON RARE IN EUROPE: Ulcerative colitis</Name>
      <FlagValue>8225</FlagValue>
      <Totalstatus lang="en">Inactive: Non rare disease in Europe</Totalstatus>
      <SynonymList count="2">
        <Synonym lang="en">NON RARE IN EUROPE: Ulcerative proctitis</Synonym>
        <Synonym lang="en">NON RARE IN EUROPE: Ulcerative proctosigmoiditis</Synonym>
      </SynonymList>
      <DisorderType id="21394">
        <Name lang="en">Disease</Name>
      </DisorderType>
      <ClassificationLevel id="36547">
        <Name lang="en">Disorder</Name>
      </ClassificationLevel>
      <DisorderDisorderAssociationList count="0">
      </DisorderDisorderAssociationList>
    </Disorder>
"""


def _write_pack(tmp_path, disorders):
    """Write a nomenclature pack holding ``disorders`` in the 2026 pack's layout; return its path."""
    xml = f"""<?xml version="1.0" encoding="UTF-8"?>
<JDBOR>
  <DisorderList count="5">
{disorders}  </DisorderList>
</JDBOR>
"""
    pack = tmp_path / "Orphanet_Nomenclature_Pack_EN.zip"
    with ZipFile(pack, "w") as zf:
        zf.writestr("Orphanet_Nomenclature_Pack_EN/ORPHAnomenclature_en_2026.xml", xml)
    return pack


def _ingest(tmp_path, disorders):
    """Run the ingest over ``disorders``; return its labels and synonyms rows as lists of tab-split tuples."""
    labels, synonyms = tmp_path / "labels", tmp_path / "synonyms"
    pull_orphanet_labels_and_synonyms(_write_pack(tmp_path, disorders), labels, synonyms)
    return (
        [tuple(line.rstrip("\n").split("\t")) for line in labels.open()],
        [tuple(line.rstrip("\n").split("\t")) for line in synonyms.open()],
    )


@pytest.mark.unit
def test_retired_disorders_are_left_out(tmp_path):
    """Obsolete, deprecated and non-rare codes get no label, so no ids row and no clique of their own (#1039)."""
    labels, synonyms = _ingest(tmp_path, DISORDERS_2026)
    assert labels == [
        ("ORDO:Orphanet_166024", "Multiple epiphyseal dysplasia-macrocephaly-facial dysmorphism syndrome"),
        ("ORDO:Orphanet_166038", "Metaphyseal chondrodysplasia, Kaitila type"),
    ]
    assert {curie for curie, _, _ in synonyms} == {"ORDO:Orphanet_166024", "ORDO:Orphanet_166038"}


@pytest.mark.unit
def test_active_disorder_writes_its_name_and_synonyms(tmp_path):
    """An active code's name is its label and its first exact synonym, followed by the pack's synonyms."""
    _, synonyms = _ingest(tmp_path, DISORDERS_2026)
    assert [row for row in synonyms if row[0] == "ORDO:Orphanet_166024"] == [
        (
            "ORDO:Orphanet_166024",
            "OIO:hasExactSynonym",
            "Multiple epiphyseal dysplasia-macrocephaly-facial dysmorphism syndrome",
        ),
        ("ORDO:Orphanet_166024", "OIO:hasExactSynonym", "Multiple epiphyseal dysplasia, Al-Gazali type"),
    ]


@pytest.mark.unit
def test_unknown_status_stops_the_ingest(tmp_path):
    """A status nobody has classified should stop the build rather than be kept or dropped silently."""
    renamed = DISORDERS_2026.replace(
        '<Totalstatus lang="en">Active: Historical Entity</Totalstatus>',
        '<Totalstatus lang="en">Inactive: Something new</Totalstatus>',
    )
    with pytest.raises(ValueError, match="Inactive: Something new"):
        _ingest(tmp_path, renamed)
