# ugh XML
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


def pull_orphanet_labels_and_synonyms(infile, labelfile, synonymfile):
    # Everything in Orphanet's nomenclature is a disease.
    with ZipFile(infile, "r") as myzip:
        xml_bytes = myzip.read(find_nomenclature_xml(myzip.namelist()))
    root = ET.fromstring(xml_bytes)
    with open(labelfile, "w") as labels, open(synonymfile, "w") as syns:
        for dl in root:
            if dl.tag == "DisorderList":
                for disorder in dl:
                    oc = disorder.find("OrphaCode").text
                    curie = f"{ORPHANET}:{oc}"
                    name = disorder.find("Name").text
                    labels.write(f"{curie}\t{name}\n")
                    syns.write(f"{curie}\t{OIO}:hasExactSynonym\t{name}\n")
                    allsyns = disorder.find("SynonymList")
                    if allsyns is None:
                        continue
                    for syn in allsyns:
                        syns.write(f"{curie}\t{OIO}:hasExactSynonym\t{syn.text}\n")
