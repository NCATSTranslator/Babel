"""Orphanet: the rare-disease nomenclature ingest, and the one place Babel's Orphanet CURIE form is decided.

Downloads Orphanet's nomenclature pack and writes the labels and synonyms of its active disorders. Babel writes Orphanet
as the Biolink Model (v4.4.5 and later) does, ``ORDO:Orphanet_<n>``; sources spell it four other ways (see
normalize_orphanet_curie()). docs/sources/Orphanet/README.md has the history.
"""

import gzip
import re
import xml.etree.ElementTree as ET
from collections import Counter
from pathlib import Path
from typing import NamedTuple
from zipfile import ZipFile

from src.babel_utils import pull_via_urllib
from src.metadata.provenance import write_metadata
from src.predicates import OWL_DEPRECATED
from src.prefixes import OIO, ORPHANET, ORPHANET_LEGACY
from src.properties import Property
from src.util import get_logger

logger = get_logger(__name__)

# Every upper-cased prefix a source writes Orphanet under: ORPHANET for MONDO and HP's "Orphanet:558", which
# Text.opt_to_curie() recases to prefixes.ORPHANET_LEGACY's "orphanet:558" (as it does an orpha.net IRI), and ORDO for
# DOID's "ORDO:2822" and Biolink's own form.
ORPHANET_SOURCE_PREFIXES = ("ORPHANET", ORPHANET)
# The local-id prefix Biolink's ORDO namespace (http://www.orpha.net/ORDO/) leaves on the code.
_LOCAL_ID_PREFIX = "Orphanet_"

# Orphanet has moved the nomenclature packs from orphadata.org/data/RD-CODE/Packs/ to orphacode.org;
# the old host timed out on 2026-11-30. Download page: https://www.orphacode.org/pack-nomenclature/
ORPHANET_PACK_BASE_URL = "https://www.orphacode.org/data/packs/"

# The pack at that URL is always the current release; Orphanet replaces it yearly and moves the old
# one to previous_versions/Orphanet_Nomenclature_Pack_EN_<year>.zip. Babel takes the current one, as
# it does for most sources, and records which it read: the XML's name (which carries the year) and
# its JDBOR ExtractionDate and version go in babel_downloads/ORDO/metadata.yaml and from there
# into the disease compendia's metadata. Pinning a year in config.yaml instead would mean finding
# the pack under one of two URLs depending on whether it had been superseded yet.
ORPHANET_PACK_FILENAME = "Orphanet_Nomenclature_Pack_EN.zip"

# The nomenclature XML inside the pack. The pack Babel used to fetch from orphadata.org held
# "Orphanet_Nomenclature_Pack_en/ORPHAnomenclature_en.xml"; orphacode.org's packs (the 2025 and 2026
# releases checked) hold "Orphanet_Nomenclature_Pack_EN/ORPHAnomenclature_en_<year>.xml". Matched rather
# than hard-coded so the yearly rename doesn't break the build; find_nomenclature_xml() raises unless
# exactly one member matches.
NOMENCLATURE_XML_PATTERN = re.compile(
    r"^Orphanet_Nomenclature_Pack_EN/ORPHAnomenclature_en(?:_\d{4})?\.xml$", re.IGNORECASE
)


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


def legacy_orphanet_curie(curie):
    """Return the ``orphanet:<n>`` spelling Babel shipped before Biolink v4.4.5 for Babel's ``ORDO:Orphanet_<n>``.

    Raises ValueError for anything else, including another spelling of an Orphanet CURIE: the alias is written only
    beside an identifier the ingest wrote, so a CURIE not in Babel's form means the caller read the wrong file.
    """
    prefix, _, local_id = curie.partition(":")
    code = local_id.removeprefix(_LOCAL_ID_PREFIX)
    if prefix != ORPHANET or code == local_id or not code.isdigit():
        raise ValueError(f"{curie!r} is not an Orphanet CURIE in Babel's form, {ORPHANET}:{_LOCAL_ID_PREFIX}<n>")
    return f"{ORPHANET_LEGACY}:{code}"


def write_legacy_concord(idsfile, outfile):
    """Write a concord pairing every Orphanet identifier in ``idsfile`` with its pre-v4.4.5 spelling; return the count.

    Each row is ``ORDO:Orphanet_<n>\\toio:exactMatch\\torphanet:<n>``, one per row of ``idsfile`` (``ids/ORDO``), so
    each Orphanet clique gains its old CURIE as a second identifier and a client sending ``orphanet:<n>`` still
    normalizes to it (#1185). norm() respells every source's Orphanet CURIE as ``ORDO:Orphanet_<n>``, so no
    other concord names an ``orphanet:`` CURIE, and these rows can only add the alias to the clique its ``ORDO``
    identifier is already in. config.yaml's disease_extra_prefixes_by_biolink_class lets write_compendium()
    keep the alias, and since an extra prefix ranks after every registered one, it never leads a clique.

    Only identifiers in ``ids/ORDO``, Orphanet's active codes, get the alias. A retired code that MONDO or DOID
    still cross-references joins a clique without being in that file, and ships only as ``ORDO:Orphanet_<n>``.
    """
    count = 0
    with open(idsfile) as inf, open(outfile, "w") as outf:
        for line in inf:
            curie = line.rstrip("\n").split("\t", 1)[0]
            outf.write(f"{curie}\toio:exactMatch\t{legacy_orphanet_curie(curie)}\n")
            count += 1
    return count


def is_orphanet_curie(text):
    """True if ``text`` names an Orphanet term under any spelling in ORPHANET_SOURCE_PREFIXES.

    A raw prefix test, so a colonless string (EFO and CLO pass through a term they could not make a CURIE of) is
    tested too rather than raising.
    """
    return text.upper().startswith(ORPHANET_SOURCE_PREFIXES)


# Each Disorder's Totalstatus. Only codes with an active status are written to the labels file, and
# so to ids/ORDO. Orphanet keeps retired codes in the nomenclature, named "OBSOLETE: ..." or
# "NON RARE IN EUROPE: ...", and typing them all as biolink:Disease made each its own clique in the
# disease compendium: 1,472 of the 2026 pack's 1,544 inactive codes were singletons in the released
# build (docs/sources/Orphanet/README.md, with the script that counts them). A deprecated code was
# "Moved to" an active one, which is ingested in its place; a "non rare in Europe" code is one
# Orphanet no longer curates as a rare disease (ORDO:Orphanet_206 "NON RARE IN EUROPE: Crohn disease"). "Historical Entity"
# codes are still active, and 342 of 344 share a MONDO clique. A code MONDO or another source still
# maps to keeps its clique through that concord; it only loses its Orphanet label and synonyms.
ACTIVE_STATUSES = frozenset({"Active", "Active: Historical Entity"})
INACTIVE_STATUSES = frozenset({"Inactive: Obsolete", "Inactive: Deprecated", "Inactive: Non rare disease in Europe"})


def pull_orphanet():
    pull_via_urllib(
        ORPHANET_PACK_BASE_URL,
        ORPHANET_PACK_FILENAME,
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


def _clean_text(text, what):
    """Return ``text`` stripped of surrounding whitespace, or None if it is missing or blank.

    Raises ValueError on a tab or line break inside the text: either would split or shift the row of
    the tab-separated labels or synonyms file it is written to. The 2026 pack has none of these, and
    no blank or padded names or synonyms either (docs/sources/Orphanet/nomenclature-2026.md), so this
    guards future releases rather than cleaning the current one.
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

    The parser reads ``JDBOR/DisorderList/Disorder``. This raises ValueError rather than reading whatever
    it finds, because a release that renamed or re-nested any of those would otherwise yield no records:
    the labels and synonyms files would be written empty without complaint, emptying ``ids/ORDO`` and
    dropping every Orphanet CURIE from the disease compendium. It raises unless the root is JDBOR, it
    holds exactly one DisorderList, and that list holds exactly as many Disorder elements as its
    ``count`` attribute says (and nothing else).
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


class OrphanetDisorder(NamedTuple):
    """One Disorder record of the nomenclature."""

    orphacode: str
    status: str
    name: str
    synonyms: list[str]


def parse_nomenclature(root):
    """Parse the nomenclature XML's root element into a list of OrphanetDisorder, one per Disorder, in file order.

    Raises ValueError on a structure read_disorders() doesn't recognize, on a Disorder without an
    OrphaCode, Totalstatus or Name, on an OrphaCode that isn't a number, and on a Totalstatus in
    neither ACTIVE_STATUSES nor INACTIVE_STATUSES: whether a new status means a live code is a
    decision for whoever updates those sets, not one to default. A Disorder without a name is an
    error rather than skipped because ``ids/ORDO`` is made from the labels file, so skipping the
    name would silently drop the code from the disease compendium. Blank synonyms are skipped.
    """
    records = []
    for disorder in read_disorders(root):
        orphacode = _required_text(disorder, "OrphaCode")
        if not orphacode.isdigit():
            raise ValueError(f"Orphanet OrphaCode is not a number: {orphacode!r}")
        status = _required_text(disorder, "Totalstatus", orphacode)
        if status not in ACTIVE_STATUSES | INACTIVE_STATUSES:
            raise ValueError(f"Orphanet:{orphacode} has an unrecognized Totalstatus {status!r}")
        name = _required_text(disorder, "Name", orphacode)
        synonyms = []
        for synonym in disorder.findall("SynonymList/Synonym"):
            text = _clean_text(synonym.text, f"synonym of Orphanet:{orphacode}")
            if text is not None:
                synonyms.append(text)
        records.append(OrphanetDisorder(orphacode, status, name, synonyms))
    return records


def pull_orphanet_labels_and_synonyms(infile, labelfile, synonymfile, metadata_yaml):
    """Write the labels and synonyms of the active codes of the Orphanet nomenclature in the pack ``infile``.

    Each code is written under Babel's ``ORDO:Orphanet_<n>`` CURIE (normalize_orphanet_curie()).

    Inactive codes are left out (see ACTIVE_STATUSES). ``disease_orphanet_ids`` then types every code
    in the labels file as a biolink:Disease. ``metadata_yaml`` records which release was read (see
    ORPHANET_PACK_FILENAME) and how many codes of each status it held.
    """
    with ZipFile(infile, "r") as myzip:
        member = find_nomenclature_xml(myzip.namelist())
        root = ET.fromstring(myzip.read(member))
    records = parse_nomenclature(root)
    label_count = synonym_count = 0
    with open(labelfile, "w") as labels, open(synonymfile, "w") as syns:
        for orphacode, status, name, synonyms in records:
            if status not in ACTIVE_STATUSES:
                continue
            curie = normalize_orphanet_curie(f"{ORPHANET}:{orphacode}")
            labels.write(f"{curie}\t{name}\n")
            label_count += 1
            for synonym in [name] + synonyms:
                syns.write(f"{curie}\t{OIO}:hasExactSynonym\t{synonym}\n")
                synonym_count += 1

    release = {
        "file": member,
        "extraction_date": root.get("ExtractionDate"),
        "version": root.get("version"),
    }
    logger.info("Read Orphanet nomenclature %s: %d labels, %d synonyms", release, label_count, synonym_count)
    write_metadata(
        metadata_yaml,
        typ="transform",
        name="Orphanet nomenclature",
        description="Labels and synonyms of the active codes in the Orphanet nomenclature pack",
        sources=[
            {
                "type": "download",
                "name": "Orphanet nomenclature pack",
                "url": ORPHANET_PACK_BASE_URL + ORPHANET_PACK_FILENAME,
                **release,
            }
        ],
        counts={
            "disorders_by_status": dict(sorted(Counter(r.status for r in records).items())),
            "labels": label_count,
            "synonyms": synonym_count,
        },
    )


def write_orphanet_deprecated_properties(infile, outfile):
    """Write OWL_DEPRECATED properties for every inactive Orphanet code in the nomenclature pack ``infile``.

    Each inactive code (status in INACTIVE_STATUSES) is written under Babel's ``ORDO:Orphanet_<n>`` CURIE
    (normalize_orphanet_curie()), with the Totalstatus as the property value and source="Orphanet".
    Written as gzipped JSONL, matching the properties file ChEBI writes
    (src/createcompendia/chemicals.py, get_chebi_concord.jsonl.gz).
    """
    with ZipFile(infile, "r") as myzip:
        member = find_nomenclature_xml(myzip.namelist())
        root = ET.fromstring(myzip.read(member))
    records = parse_nomenclature(root)
    Path(outfile).parent.mkdir(parents=True, exist_ok=True)
    count = 0
    with gzip.open(outfile, "wt") as f:
        for orphacode, status, _name, _synonyms in records:
            if status not in INACTIVE_STATUSES:
                continue
            curie = normalize_orphanet_curie(f"{ORPHANET}:{orphacode}")
            prop = Property(
                curie=curie,
                predicate=OWL_DEPRECATED,
                value=status,
                source="Orphanet",
            )
            f.write(prop.to_json_line() + "\n")
            count += 1
    logger.info("Wrote %d OWL_DEPRECATED properties for inactive Orphanet codes to %s", count, outfile)
