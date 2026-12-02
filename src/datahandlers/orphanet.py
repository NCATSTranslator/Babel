"""Orphanet: the rare-disease nomenclature ingest, and the one place Babel's Orphanet CURIE form is decided.

Babel writes Orphanet as the Biolink Model (v4.4.5 and later) does, ``ORDO:Orphanet_<n>``; sources spell it four other
ways (see normalize_orphanet_curie()). docs/sources/Orphanet/README.md has the history.
"""

import re
import xml.etree.ElementTree as ET
from collections import Counter
from zipfile import ZipFile

from src.babel_utils import pull_via_urllib
from src.prefixes import OIO, ORPHANET
from src.util import get_logger

logger = get_logger(__name__)

# Every upper-cased prefix a source writes Orphanet under: ORPHANET for MONDO and HP's "Orphanet:558" (and the
# "Orphanet:558" Text.opt_to_curie() makes of an orpha.net IRI), ORDO for DOID's "ORDO:2822" and Biolink's own form.
ORPHANET_SOURCE_PREFIXES = ("ORPHANET", ORPHANET)
# The local-id prefix Biolink's ORDO namespace (http://www.orpha.net/ORDO/) leaves on the code.
_LOCAL_ID_PREFIX = "Orphanet_"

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

# Every <Disorder> in the nomenclature XML has a <Totalstatus>. These three mark a code Orphanet no longer uses, so
# the ingest leaves it out of the labels and synonyms files, and so out of ids/ORDO (an awk copy of the labels file).
# Ingested, most such codes became singleton cliques (2026jul22 counts):
# - "Inactive: Obsolete" (1,058 in the 2026 pack; 1,005 singletons): names start "OBSOLETE: ", which became the
#   clique's name (#1039).
# - "Inactive: Deprecated" (337; 322): each has a "Moved to" association naming the code that now carries the
#   concept, so it was a second clique beside that code's.
# - "Inactive: Non rare disease in Europe" (149; 145): real diseases outside Orphanet's rare-disease scope, such as
#   206 "Crohn disease", whose name and synonyms start "NON RARE IN EUROPE: ". MONDO doesn't cross-reference them,
#   so they were singletons duplicating MONDO's cliques for the same diseases.
# A MONDO, HP or DOID xref can still bring one of these codes into a clique, unlabelled. Keeping retired codes as
# secondary identifiers of their replacements is #913. The filter is on the status, never the name, because a name
# containing "obsolete" can be a real one (NCIT's "Germ Cell Tumor by Obsolete Classification").
# docs/sources/Orphanet/README.md ("Disorder status") counts each status.
RETIRED_STATUSES = frozenset({"Inactive: Obsolete", "Inactive: Deprecated", "Inactive: Non rare disease in Europe"})

# Every status in the 2026 pack. An unknown one stops the build in pull_orphanet_labels_and_synonyms(), since
# neither keeping nor dropping a status nobody has looked at is safe.
KNOWN_STATUSES = RETIRED_STATUSES | {"Active", "Active: Historical Entity"}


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
        ORPHANET_PACK_BASE_URL,
        "Orphanet_Nomenclature_Pack_EN.zip",
        subpath=ORPHANET,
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
    """Write each current disorder in the Orphanet nomenclature pack as a labels row, plus its name and synonyms as
    exact synonyms, under Babel's ORDO:Orphanet_<n> CURIE.

    Disorders with a status in RETIRED_STATUSES are left out; see that constant for why. Raises ValueError on a status
    not in KNOWN_STATUSES.
    """
    with ZipFile(infile, "r") as myzip:
        xml = myzip.read(find_nomenclature_xml(myzip.namelist()))
    root = ET.fromstring(xml)
    status_counts = Counter()
    with open(labelfile, "w") as labels, open(synonymfile, "w") as syns:
        for dl in root:
            if dl.tag == "DisorderList":
                for disorder in dl:
                    oc = disorder.find("OrphaCode").text
                    status = disorder.findtext("Totalstatus")
                    if status not in KNOWN_STATUSES:
                        raise ValueError(
                            f"Orphanet disorder {oc} has Totalstatus {status!r}, which is not in KNOWN_STATUSES; "
                            "decide whether it is retired and add it to src/datahandlers/orphanet.py."
                        )
                    status_counts[status] += 1
                    if status in RETIRED_STATUSES:
                        continue
                    curie = normalize_orphanet_curie(f"{ORPHANET}:{oc}")
                    name = disorder.find("Name").text
                    labels.write(f"{curie}\t{name}\n")
                    syns.write(f"{curie}\t{OIO}:hasExactSynonym\t{name}\n")
                    allsyns = disorder.find("SynonymList")
                    if allsyns is None:
                        continue
                    for syn in allsyns:
                        syns.write(f"{curie}\t{OIO}:hasExactSynonym\t{syn.text}\n")
    logger.info(
        "Orphanet disorders by Totalstatus (%s left out): %s",
        sorted(RETIRED_STATUSES),
        dict(status_counts.most_common()),
    )
