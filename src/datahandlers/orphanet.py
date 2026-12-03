"""Download Orphanet's nomenclature pack and extract the labels and synonyms of its disorders."""

import re
import xml.etree.ElementTree as ET
from zipfile import ZipFile

from src.babel_utils import pull_via_urllib
from src.prefixes import OIO, ORPHANET

# Orphanet has moved the nomenclature packs from orphadata.org/data/RD-CODE/Packs/ to orphacode.org;
# the old host timed out on 2026-11-30. Download page: https://www.orphacode.org/pack-nomenclature/
ORPHANET_PACK_BASE_URL = "https://www.orphacode.org/data/packs/"

# The nomenclature XML inside the pack. The pack Babel used to fetch from orphadata.org held
# "Orphanet_Nomenclature_Pack_en/ORPHAnomenclature_en.xml"; orphacode.org's packs (the 2025 and 2026
# releases checked) hold "Orphanet_Nomenclature_Pack_EN/ORPHAnomenclature_en_<year>.xml". Matched rather
# than hard-coded so the yearly rename doesn't break the build; find_nomenclature_xml() raises unless
# exactly one member matches.
NOMENCLATURE_XML_PATTERN = re.compile(
    r"^Orphanet_Nomenclature_Pack_EN/ORPHAnomenclature_en(?:_\d{4})?\.xml$", re.IGNORECASE
)


def pull_orphanet():
    pull_via_urllib(
        ORPHANET_PACK_BASE_URL,
        "Orphanet_Nomenclature_Pack_EN.zip",
        subpath="Orphanet",
        decompress=False,
    )


def find_nomenclature_xml(member_names):
    """Return the one member of the pack that is the English nomenclature XML.

    Raises ValueError if none or several match NOMENCLATURE_XML_PATTERN, rather than guessing: a
    pack layout we don't recognize should stop the build, not silently produce empty labels.
    """
    matches = [name for name in member_names if NOMENCLATURE_XML_PATTERN.match(name)]
    if len(matches) != 1:
        raise ValueError(
            f"Expected exactly one Orphanet nomenclature XML matching {NOMENCLATURE_XML_PATTERN.pattern}, "
            f"found {matches}"
        )
    return matches[0]


def _clean_text(text, what):
    """Return ``text`` stripped of surrounding whitespace, or None if it is missing or blank.

    Raises ValueError on a tab or line break inside the text: either would split or shift the row of
    the tab-separated labels or synonyms file it is written to. The 2026 pack has none of these, and
    no blank or padded names or synonyms either, so this guards future releases rather than cleaning
    the current one.
    """
    if text is None:
        return None
    text = text.strip()
    if not text:
        return None
    if any(c in text for c in "\t\r\n"):
        raise ValueError(f"Orphanet {what} contains a tab or line break: {text!r}")
    return text


def _required_text(disorder, tag, orphacode="?"):
    """Return the cleaned text of ``disorder``'s ``tag`` child, raising ValueError if it is missing or blank."""
    text = _clean_text(disorder.findtext(tag), f"{tag} of Orphanet:{orphacode}")
    if text is None:
        raise ValueError(f"Orphanet disorder {orphacode} has no {tag}")
    return text


def read_disorders(root):
    """Return the Disorder elements of a parsed nomenclature XML, checking the structure the parser relies on.

    The parser reads ``JDBOR/DisorderList/Disorder``. If a release renames or re-nests any of those, the
    old loop found nothing and wrote empty labels and synonyms without complaint, which emptied
    ``ids/Orphanet`` and dropped every Orphanet CURIE from the disease compendium. So this raises
    ValueError unless the root is JDBOR, it holds exactly one DisorderList, and that list holds exactly
    as many Disorder elements as its ``count`` attribute says (and nothing else).
    """
    if root.tag != "JDBOR":
        raise ValueError(f"Expected the Orphanet nomenclature XML's root to be JDBOR, found {root.tag}")
    disorder_lists = root.findall("DisorderList")
    if len(disorder_lists) != 1:
        raise ValueError(f"Expected one DisorderList under JDBOR, found {len(disorder_lists)}")
    disorder_list = disorder_lists[0]
    disorders = disorder_list.findall("Disorder")
    declared = disorder_list.get("count")
    if not disorders or declared != str(len(disorders)) or len(disorder_list) != len(disorders):
        raise ValueError(
            f"Orphanet DisorderList declares count={declared!r} but holds {len(disorders)} Disorder elements "
            f"among {len(disorder_list)} children"
        )
    return disorders


def parse_nomenclature(xml_bytes):
    """Parse the nomenclature XML into a list of ``(orphacode, name, synonyms)`` tuples, one per Disorder.

    Raises ValueError on a structure read_disorders() doesn't recognize, on a Disorder without an
    OrphaCode or a Name, and on an OrphaCode that isn't a number. A Disorder without a name is an
    error rather than skipped because ``ids/Orphanet`` is made from the labels file, so skipping the
    name would silently drop the code from the disease compendium. Blank synonyms are skipped.
    """
    records = []
    for disorder in read_disorders(ET.fromstring(xml_bytes)):
        orphacode = _required_text(disorder, "OrphaCode")
        if not orphacode.isdigit():
            raise ValueError(f"Orphanet OrphaCode is not a number: {orphacode!r}")
        name = _required_text(disorder, "Name", orphacode)
        synonyms = []
        for synonym in disorder.findall("SynonymList/Synonym"):
            text = _clean_text(synonym.text, f"synonym of Orphanet:{orphacode}")
            if text is not None:
                synonyms.append(text)
        records.append((orphacode, name, synonyms))
    return records


def pull_orphanet_labels_and_synonyms(infile, labelfile, synonymfile):
    """Write the labels and synonyms of the Orphanet nomenclature in the pack ``infile``.

    Every code is written; ``disease_orphanet_ids`` then types each one in the labels file as a
    biolink:Disease.
    """
    with ZipFile(infile, "r") as myzip:
        xml_bytes = myzip.read(find_nomenclature_xml(myzip.namelist()))
    records = parse_nomenclature(xml_bytes)
    with open(labelfile, "w") as labels, open(synonymfile, "w") as syns:
        for orphacode, name, synonyms in records:
            curie = f"{ORPHANET}:{orphacode}"
            labels.write(f"{curie}\t{name}\n")
            syns.write(f"{curie}\t{OIO}:hasExactSynonym\t{name}\n")
            for synonym in synonyms:
                syns.write(f"{curie}\t{OIO}:hasExactSynonym\t{synonym}\n")
