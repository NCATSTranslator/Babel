"""Orphanet: the rare-disease nomenclature ingest, and the one place Babel's Orphanet CURIE form is decided.

Babel writes Orphanet as the Biolink Model (v4.4.5 and later) does, ``ORDO:Orphanet_<n>``; sources spell it four other
ways (see normalize_orphanet_curie()). docs/sources/Orphanet/README.md has the history.
"""

import xml.etree.ElementTree as ET
from zipfile import ZipFile

from src.babel_utils import pull_via_urllib
from src.prefixes import OIO, ORPHANET

# Every upper-cased prefix a source writes Orphanet under: ORPHANET for MONDO and HP's "Orphanet:558" (and the
# "Orphanet:558" Text.opt_to_curie() makes of an orpha.net IRI), ORDO for DOID's "ORDO:2822" and Biolink's own form.
ORPHANET_SOURCE_PREFIXES = ("ORPHANET", ORPHANET)
# The local-id prefix Biolink's ORDO namespace (http://www.orpha.net/ORDO/) leaves on the code.
_LOCAL_ID_PREFIX = "Orphanet_"


def normalize_orphanet_curie(curie):
    """Rewrite any spelling of an Orphanet CURIE to Babel's ``ORDO:Orphanet_<n>``, leaving other CURIEs untouched.

    ``orphanet:558``, ``Orphanet:558``, ``ORDO:558`` and ``ORDO:Orphanet_558`` all become ``ORDO:Orphanet_558``.
    The prefix is matched case-insensitively, as norm() dispatches on the upper-cased prefix. Used as the ORPHANET
    entry of diseasephenotype.LOCAL_ID_DEPENDENT_RENAMES, because a plain prefix rename would leave ``ORDO:558``,
    which matches nothing the ingest writes.
    """
    prefix, _, local_id = curie.partition(":")
    if prefix.upper() not in ORPHANET_SOURCE_PREFIXES or not local_id:
        return curie
    return f"{ORPHANET}:{_LOCAL_ID_PREFIX}{local_id.removeprefix(_LOCAL_ID_PREFIX)}"


def is_orphanet_curie(text):
    """True if ``text`` names an Orphanet term under any spelling in ORPHANET_SOURCE_PREFIXES.

    A raw prefix test, so a colonless string (EFO and CLO pass through a term they could not make a CURIE of) is
    tested too rather than raising.
    """
    return text.upper().startswith(ORPHANET_SOURCE_PREFIXES)


def pull_orphanet():
    pull_via_urllib(
        "http://www.orphadata.org/data/RD-CODE/Packs/",
        "Orphanet_Nomenclature_Pack_EN.zip",
        subpath=ORPHANET,
        decompress=False,
    )


def pull_orphanet_labels_and_synonyms(infile, labelfile, synonymfile):
    """Write every disorder in the Orphanet nomenclature pack as a labels row, plus its name and synonyms as exact
    synonyms, under Babel's ORDO:Orphanet_<n> CURIE."""
    with ZipFile(infile, "r") as myzip:
        xml = myzip.read("Orphanet_Nomenclature_Pack_en/ORPHAnomenclature_en.xml")
    root = ET.fromstring(xml)
    with open(labelfile, "w") as labels, open(synonymfile, "w") as syns:
        for dl in root:
            if dl.tag == "DisorderList":
                for disorder in dl:
                    oc = disorder.find("OrphaCode").text
                    curie = normalize_orphanet_curie(f"{ORPHANET}:{oc}")
                    name = disorder.find("Name").text
                    labels.write(f"{curie}\t{name}\n")
                    syns.write(f"{curie}\t{OIO}:hasExactSynonym\t{name}\n")
                    allsyns = disorder.find("SynonymList")
                    if allsyns is None:
                        continue
                    for syn in allsyns:
                        syns.write(f"{curie}\t{OIO}:hasExactSynonym\t{syn.text}\n")
