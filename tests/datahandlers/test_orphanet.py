"""Unit tests for src/datahandlers/orphanet.py: the one place Babel's Orphanet CURIE form is decided, finding the
nomenclature XML in the pack, and parsing it."""

import xml.etree.ElementTree as ET
from zipfile import ZipFile

import pytest
import yaml

from src.datahandlers.orphanet import (
    ACTIVE_STATUSES,
    INACTIVE_STATUSES,
    OrphanetDisorder,
    _clean_text,
    find_nomenclature_xml,
    is_orphanet_curie,
    legacy_orphanet_curie,
    normalize_orphanet_curie,
    parse_nomenclature,
    pull_orphanet_labels_and_synonyms,
    read_statuses,
    write_legacy_concord,
)
from src.prefixes import OIO
from tests.conftest import REPO_ROOT, assert_labels_file_valid, assert_synonyms_file_valid

# Five Disorder records copied verbatim from the 2026 nomenclature XML; the file's header comment names
# them and the two things changed (the DisorderList count, and CRLF line endings).
EXCERPT_2026 = REPO_ROOT / "tests" / "data" / "orphanet" / "ORPHAnomenclature_en_2026_excerpt.xml"

# CURIE SPELLINGS


@pytest.mark.unit
@pytest.mark.parametrize(
    "curie",
    [
        "orphanet:558",  # Babel's spelling before Biolink v4.4.5, and Text.opt_to_curie()'s of the two below
        "Orphanet:558",  # MONDO and HP as UberGraph returns them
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


@pytest.mark.unit
def test_opt_to_curie_spells_ubergraphs_orphanet_as_the_legacy_prefix():
    """prefixes.ORPHANET_LEGACY puts "orphanet" in Text.prefixmap, which recases UberGraph's Orphanet CURIEs and IRIs.
    normalize_orphanet_curie() has to accept the result, or MONDO's and HP's Orphanet xrefs would join nothing."""
    from src.util import Text

    for text in ["Orphanet:558", "http://www.orpha.net/ORDO/Orphanet_558"]:
        assert normalize_orphanet_curie(Text.opt_to_curie(text)) == "ORDO:Orphanet_558"


# THE PRE-v4.4.5 ALIAS (#1185)


@pytest.mark.unit
def test_legacy_orphanet_curie_is_the_old_spelling():
    assert legacy_orphanet_curie("ORDO:Orphanet_558") == "orphanet:558"


@pytest.mark.unit
@pytest.mark.parametrize("curie", ["orphanet:558", "Orphanet:558", "ORDO:558", "ORDO:Orphanet_", "MONDO:0007947"])
def test_legacy_orphanet_curie_refuses_anything_but_babels_form(curie):
    """The alias is written only beside an identifier the ingest wrote, so any other input is a caller's mistake."""
    with pytest.raises(ValueError, match="not an Orphanet CURIE in Babel's form"):
        legacy_orphanet_curie(curie)


@pytest.mark.unit
def test_write_legacy_concord_aliases_every_id(tmp_path):
    """One row per ids/ORDO row, in the file's order, each an exact match from Babel's form to the old one."""
    idsfile = tmp_path / "ORDO"
    idsfile.write_text("ORDO:Orphanet_558\tbiolink:Disease\nORDO:Orphanet_166024\tbiolink:Disease\n")
    outfile = tmp_path / "ORDO_legacy"

    assert write_legacy_concord(idsfile, outfile) == 2
    assert outfile.read_text().splitlines() == [
        "ORDO:Orphanet_558\toio:exactMatch\torphanet:558",
        "ORDO:Orphanet_166024\toio:exactMatch\torphanet:166024",
    ]


@pytest.mark.unit
def test_write_legacy_concord_raises_on_an_unexpected_id(tmp_path):
    idsfile = tmp_path / "ORDO"
    idsfile.write_text("ORDO:Orphanet_558\tbiolink:Disease\nMONDO:0007947\tbiolink:Disease\n")
    with pytest.raises(ValueError, match="MONDO:0007947"):
        write_legacy_concord(idsfile, tmp_path / "ORDO_legacy")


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


# PARSING THE NOMENCLATURE XML


def _parse(xml_bytes):
    return parse_nomenclature(ET.fromstring(xml_bytes))


def _edited(*edits):
    """The excerpt with each ``(old, new, count)`` edit applied, failing unless ``old`` occurs ``count`` times.

    Checking the count keeps a negative test honest: an edit that matched nothing would leave the
    excerpt valid, so a test expecting a ValueError would fail for the wrong reason, and a test
    expecting success would pass without testing anything.
    """
    text = EXCERPT_2026.read_text(encoding="utf-8")
    for old, new, count in edits:
        assert text.count(old) == count, f"expected {count} of {old!r} in the excerpt, found {text.count(old)}"
        text = text.replace(old, new)
    return text.encode("utf-8")


@pytest.mark.unit
def test_parse_nomenclature_reads_every_record_of_the_excerpt():
    """Each Disorder should yield its OrphaCode, Totalstatus, Name and synonyms, in file order, inactive ones included."""
    records = _parse(EXCERPT_2026.read_bytes())
    assert [(r.orphacode, r.status) for r in records] == [
        ("166024", "Active"),
        ("166038", "Active: Historical Entity"),
        ("166305", "Inactive: Obsolete"),
        ("166068", "Inactive: Deprecated"),
        ("206", "Inactive: Non rare disease in Europe"),
    ]
    assert records[0] == OrphanetDisorder(
        "166024",
        "Active",
        "Multiple epiphyseal dysplasia-macrocephaly-facial dysmorphism syndrome",
        ["Multiple epiphyseal dysplasia, Al-Gazali type"],
    )
    assert records[1].synonyms == []


@pytest.mark.unit
def test_parse_nomenclature_reads_only_the_disorders_own_names():
    """The Name of an associated disorder, or of the DisorderType, must not be taken for the disorder's own.

    166068 was "Moved to" 166063, whose Name sits inside 166068's record; DisorderType and
    ClassificationLevel have Names too ("Malformation syndrome", "Disorder").
    """
    records = {r.orphacode: r for r in _parse(EXCERPT_2026.read_bytes())}
    assert records["166068"].name == "Pontocerebellar hypoplasia type 5"
    assert records["166068"].synonyms == ["PCH5", "Fetal-onset olivopontocerebellar hypoplasia"]


@pytest.mark.unit
def test_every_status_in_the_excerpt_is_classified_once():
    """The excerpt holds one record per Totalstatus Orphanet uses, and each is either active or inactive."""
    statuses = {r.status for r in _parse(EXCERPT_2026.read_bytes())}
    assert statuses == ACTIVE_STATUSES | INACTIVE_STATUSES
    assert not ACTIVE_STATUSES & INACTIVE_STATUSES


@pytest.mark.unit
@pytest.mark.parametrize(
    "edits",
    [
        pytest.param(
            [("<DisorderList ", "<DisorderSet ", 1), ("</DisorderList>", "</DisorderSet>", 1)],
            id="DisorderList-renamed",
        ),
        pytest.param(
            [("    <Disorder id=", "    <Entity id=", 5), ("    </Disorder>", "    </Entity>", 5)],
            id="Disorder-renamed",
        ),
        pytest.param(
            [
                ("  <DisorderList ", "  <Wrapper>\n  <DisorderList ", 1),
                ("</DisorderList>", "</DisorderList></Wrapper>", 1),
            ],
            id="DisorderList-nested-deeper",
        ),
        pytest.param([('<DisorderList count="5">', '<DisorderList count="6">', 1)], id="count-mismatch"),
        pytest.param(
            [('<DisorderList count="5">', '<DisorderList count="5">\n    <DisorderGroup/>', 1)],
            id="unexpected-child-of-DisorderList",
        ),
        pytest.param([("<JDBOR ", "<ORPHA ", 1), ("</JDBOR>", "</ORPHA>", 1)], id="root-renamed"),
        pytest.param([("<OrphaCode>206</OrphaCode>", "", 1)], id="OrphaCode-missing"),
        pytest.param(
            [("<OrphaCode>206</OrphaCode>", "<OrphaCode>ORPHA:206</OrphaCode>", 1)], id="OrphaCode-not-a-number"
        ),
        pytest.param(
            [('<Name lang="en">NON RARE IN EUROPE: Crohn disease</Name>', '<Name lang="en"> </Name>', 1)],
            id="Name-blank",
        ),
        pytest.param(
            [
                (
                    '<Totalstatus lang="en">Active</Totalstatus>',
                    '<Totalstatus lang="en">Active: Provisional</Totalstatus>',
                    1,
                )
            ],
            id="Totalstatus-unrecognized",
        ),
        pytest.param([('<Totalstatus lang="en">Active</Totalstatus>', "", 1)], id="Totalstatus-missing"),
    ],
)
def test_parse_nomenclature_raises_on_an_unrecognized_structure(edits):
    """A renamed, re-nested or miscounted element should stop the build, not produce empty or partial labels.

    Reading whatever is found under the root would write fewer labels (or none) for each of these
    without an error. A missing Name raises too: ids/ORDO is made from the labels file, so
    skipping the record would silently drop the code.
    """
    with pytest.raises(ValueError):
        _parse(_edited(*edits))


# CLEANING NAMES AND SYNONYMS


@pytest.mark.unit
@pytest.mark.parametrize(
    "text,expected",
    [
        pytest.param(None, None, id="missing"),
        pytest.param("", None, id="empty"),
        pytest.param("  \n ", None, id="blank"),
        pytest.param("  PCH5 ", "PCH5", id="padded"),
        pytest.param("PCH5", "PCH5", id="clean"),
    ],
)
def test_clean_text(text, expected):
    """Missing or blank text should become None, and surrounding whitespace should be stripped."""
    assert _clean_text(text, "test") == expected


@pytest.mark.unit
@pytest.mark.parametrize("text", ["PCH\t5", "PCH\n5", "PCH\r5"])
def test_clean_text_raises_on_a_tab_or_line_break_inside(text):
    """A tab or line break inside a name would break the row of the TSV it is written to, so it should raise."""
    with pytest.raises(ValueError, match="tab or line break"):
        _clean_text(text, "test")


@pytest.mark.unit
def test_parse_nomenclature_skips_a_blank_synonym():
    """An empty Synonym should be left out, not written as the string "None"."""
    xml = _edited(('<Synonym lang="en">PCH5</Synonym>', '<Synonym lang="en"/>', 1))
    records = {r.orphacode: r.synonyms for r in _parse(xml)}
    assert records["166068"] == ["Fetal-onset olivopontocerebellar hypoplasia"]


# WRITING LABELS AND SYNONYMS


@pytest.mark.unit
def test_pull_orphanet_labels_and_synonyms_from_a_pack(tmp_path):
    """The labels and synonyms files should hold the active codes only, with their names and synonyms.

    The three inactive records (obsolete 166305, deprecated 166068, non-rare 206) were each a
    biolink:Disease clique of their own in the released build, labelled e.g. "OBSOLETE: ...".
    """
    pack = tmp_path / "Orphanet_Nomenclature_Pack_EN.zip"
    with ZipFile(pack, "w") as zf:
        zf.writestr("Orphanet_Nomenclature_Pack_EN/", "")
        zf.writestr("Orphanet_Nomenclature_Pack_EN/ORPHAnomenclature_en_2026.xml", EXCERPT_2026.read_bytes())
    labelfile, synonymfile, statusfile = tmp_path / "labels", tmp_path / "synonyms", tmp_path / "statuses"
    pull_orphanet_labels_and_synonyms(
        str(pack), str(labelfile), str(synonymfile), str(statusfile), str(tmp_path / "metadata.yaml")
    )

    labels = dict(assert_labels_file_valid(str(labelfile)))
    assert labels == {
        "ORDO:Orphanet_166024": "Multiple epiphyseal dysplasia-macrocephaly-facial dysmorphism syndrome",
        "ORDO:Orphanet_166038": "Metaphyseal chondrodysplasia, Kaitila type",
    }
    exact = f"{OIO}:hasExactSynonym"
    assert assert_synonyms_file_valid(str(synonymfile)) == [
        ["ORDO:Orphanet_166024", exact, "Multiple epiphyseal dysplasia-macrocephaly-facial dysmorphism syndrome"],
        ["ORDO:Orphanet_166024", exact, "Multiple epiphyseal dysplasia, Al-Gazali type"],
        ["ORDO:Orphanet_166038", exact, "Metaphyseal chondrodysplasia, Kaitila type"],
    ]
    # Every code, inactive ones included, goes to the statuses file, in file order.
    assert read_statuses(str(statusfile)) == {
        "ORDO:Orphanet_166024": "Active",
        "ORDO:Orphanet_166038": "Active: Historical Entity",
        "ORDO:Orphanet_166068": "Inactive: Deprecated",
        "ORDO:Orphanet_166305": "Inactive: Obsolete",
        "ORDO:Orphanet_206": "Inactive: Non rare disease in Europe",
    }


@pytest.mark.unit
def test_pull_orphanet_labels_and_synonyms_records_the_release(tmp_path):
    """The metadata YAML should name the XML read, its ExtractionDate and version, and the counts by status.

    The pack's URL always serves the current release, so this is the only record of which one a
    build used.
    """
    pack = tmp_path / "Orphanet_Nomenclature_Pack_EN.zip"
    with ZipFile(pack, "w") as zf:
        zf.writestr("Orphanet_Nomenclature_Pack_EN/ORPHAnomenclature_en_2026.xml", EXCERPT_2026.read_bytes())
    metadata_yaml = tmp_path / "metadata.yaml"
    pull_orphanet_labels_and_synonyms(
        str(pack), str(tmp_path / "labels"), str(tmp_path / "synonyms"), str(tmp_path / "statuses"), str(metadata_yaml)
    )

    metadata = yaml.safe_load(metadata_yaml.read_text())
    (source,) = metadata["sources"]
    assert source["url"] == "https://www.orphacode.org/data/packs/Orphanet_Nomenclature_Pack_EN.zip"
    assert source["file"] == "Orphanet_Nomenclature_Pack_EN/ORPHAnomenclature_en_2026.xml"
    # Copied from the excerpt's JDBOR element, which is the 2026 pack's verbatim.
    assert source["extraction_date"] == "2026-06-23 07:28:38"
    assert source["version"] == "1.3.42 / 4.1.8 [2025-03-03]"
    assert metadata["counts"] == {
        "disorders_by_status": {
            "Active": 1,
            "Active: Historical Entity": 1,
            "Inactive: Deprecated": 1,
            "Inactive: Non rare disease in Europe": 1,
            "Inactive: Obsolete": 1,
        },
        "labels": 2,
        "synonyms": 3,
    }


@pytest.mark.unit
@pytest.mark.parametrize(
    "line", ["ORDO:Orphanet_206\tInactive: Retired\n", "ORDO:Orphanet_206\n", "ORDO:Orphanet_206\tActive\textra\n"]
)
def test_read_statuses_raises_on_a_row_it_did_not_write(tmp_path, line):
    """A row that isn't CURIE<tab>known status means the file isn't what the handler wrote."""
    statusfile = tmp_path / "statuses"
    statusfile.write_text("ORDO:Orphanet_166024\tActive\n" + line)
    with pytest.raises(ValueError, match=":2:"):
        read_statuses(str(statusfile))
