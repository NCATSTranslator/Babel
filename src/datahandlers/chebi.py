"""Download ChEBI, and read the files that say which entries it has, how they are classified and what replaced what."""

import csv
from collections import defaultdict
from dataclasses import dataclass

from src.babel_utils import make_local_name, pull_via_ftp
from src.metadata.provenance import write_download_metadata
from src.prefixes import CHEBI
from src.sdfreader import normalize_sdf_tag
from src.util import get_logger, open_maybe_gzipped
from src.utils.http_download import download_url

logger = get_logger(__name__)

# Always the current release. ChEBI moves earlier ones to archive/relNNN/ under this address.
CHEBI_DOWNLOAD_URL = "https://ftp.ebi.ac.uk/pub/databases/chebi/"

# The smallest of ChEBI's three OBO files (8 MB, against 34 MB for chebi_core and 46 MB for chebi). It has every entry, its
# name, its is_a parents and its secondary IDs, which is all read_chebi_ontology() reads. What it leaves out is synonyms,
# cross-references and structures, SMILES among them.
CHEBI_ONTOLOGY_FILENAME = "chebi_lite.obo.gz"
CHEBI_ONTOLOGY_URL = f"{CHEBI_DOWNLOAD_URL}ontology/{CHEBI_ONTOLOGY_FILENAME}"

# The header of ChEBI's flat_files/secondary_ids.tsv: one row per secondary ID, both columns bare
# ChEBI numbers (`176783  21241` makes CHEBI:21241 a secondary ID of CHEBI:176783 "vitamin C"). It
# covers every ChEBI entry, with or without a structure, where the SDF's SECONDARY_ID tag covers only
# the entries with one: in the 2026-12 release the two agree on every entry in the SDF, and the flat
# file adds 2,401 secondary IDs on 1,185 structureless entries (#621;
# docs/sources/CHEBI/scripts/compare_secondary_ids.py recounts this).
CHEBI_SECONDARY_IDS_HEADER = ["compound_id", "secondary_id"]


def pull_chebi(metadata_yaml):
    """Download ChEBI's files to babel_downloads/CHEBI, check that they are one release, and record which.

    Everything but the ontology still comes over FTP (https://github.com/NCATSTranslator/Babel/issues/1410).

    :param metadata_yaml: Where to write the release and where each file came from.
    :raises ValueError: if the files are from different releases (check_chebi_release()). ChEBI replaces them over a few
        hours on release day, so downloading them again later mends it.
    """
    ontology_file = make_local_name(CHEBI_ONTOLOGY_FILENAME, subpath="CHEBI")
    download_url(CHEBI_ONTOLOGY_URL, ontology_file)
    pull_via_ftp(
        "ftp.ebi.ac.uk",
        "/pub/databases/chebi/SDF",
        "chebi.sdf.gz",
        decompress_data=True,
        outfilename="CHEBI/ChEBI_complete.sdf",
    )
    pull_via_ftp(
        "ftp.ebi.ac.uk",
        "/pub/databases/chebi/flat_files",
        "database_accession.tsv.gz",
        decompress_data=True,
        outfilename="CHEBI/database_accession.tsv",
    )
    # database_accession.tsv names its source and curation status by number only; source.tsv and
    # status.tsv are the lookup tables that turn those into "KEGG COMPOUND" / "PubChem Compound" and
    # "CHECKED" / "OK" / "SUBMITTED". Resolving by name rather than hardcoding the ids means a
    # renumbering fails loudly instead of silently changing which rows the ingest accepts.
    pull_via_ftp(
        "ftp.ebi.ac.uk",
        "/pub/databases/chebi/flat_files",
        "source.tsv.gz",
        decompress_data=True,
        outfilename="CHEBI/source.tsv",
    )
    pull_via_ftp(
        "ftp.ebi.ac.uk",
        "/pub/databases/chebi/flat_files",
        "status.tsv.gz",
        decompress_data=True,
        outfilename="CHEBI/status.tsv",
    )
    # Secondary IDs for every ChEBI entry. The SDF's SECONDARY_ID tag has the same values but only for
    # entries with a structure, which leaves out roles and classes such as CHEBI:176783 "vitamin C".
    pull_via_ftp(
        "ftp.ebi.ac.uk",
        "/pub/databases/chebi/flat_files",
        "secondary_ids.tsv.gz",
        decompress_data=True,
        outfilename="CHEBI/secondary_ids.tsv",
    )
    # Every entry ChEBI publishes. secondary_ids.tsv also merges IDs into entries that ChEBI has withdrawn, and
    # chemicals.read_chebi_replacements() uses this list to leave those out.
    pull_via_ftp(
        "ftp.ebi.ac.uk",
        "/pub/databases/chebi/flat_files",
        "compounds.tsv.gz",
        decompress_data=True,
        outfilename="CHEBI/compounds.tsv",
    )

    ontology = read_chebi_ontology(ontology_file)
    check_chebi_release(
        ontology,
        make_local_name("compounds.tsv", subpath="CHEBI"),
        make_local_name("secondary_ids.tsv", subpath="CHEBI"),
        make_local_name("ChEBI_complete.sdf", subpath="CHEBI"),
    )
    write_download_metadata(
        metadata_yaml,
        name="ChEBI downloads",
        url=CHEBI_DOWNLOAD_URL,
        description="ChEBI's ontology, SDF and flat files, checked to be from one release (check_chebi_release()).",
        sources=[{"type": "download", "name": "ChEBI", "version": ontology.version, "url": CHEBI_DOWNLOAD_URL}],
        counts={"entries": len(ontology.names), "secondary_ids": len(ontology.secondary_ids)},
    )


@dataclass(frozen=True)
class ChebiOntology:
    """One release of ChEBI's ontology, as read_chebi_ontology() reads it.

    :param version: The release, as the file gives it: "chebi/258".
    :param names: {CURIE: name} for every entry ChEBI publishes.
    :param secondary_ids: (primary CURIE, secondary CURIE) pairs, as read_chebi_secondary_ids() yields them.
    :param children: {CURIE: the CURIEs that are directly is_a it}.
    """

    version: str
    names: dict[str, str]
    secondary_ids: frozenset[tuple[str, str]]
    children: dict[str, set[str]]

    def descendants(self, root):
        """Return `root` and every entry below it, following is_a.

        :raises ValueError: if nothing is below `root`. Every caller asks for a class with many descendants, so that
            means ChEBI has renumbered or reorganized it, and an empty answer would lose or mistype them all.
        """
        found, to_visit = {root}, [root]
        while to_visit:
            new = self.children.get(to_visit.pop(), set()) - found
            found |= new
            to_visit.extend(new)
        if len(found) == 1:
            raise ValueError(f"ChEBI's ontology ({self.version}) has nothing under {root}.")
        return found


def read_chebi_ontology(obo):
    """Read ChEBI's OBO file into a ChebiOntology.

    ChEBI also lists entries it has withdrawn, if other IDs had been merged into them: 288 in release 258, each with no
    name and no parent, only its alt_ids. They are left out of `names`, as compounds.tsv leaves them out, but their
    secondary IDs are read, as secondary_ids.tsv has those.

    :param obo: The path to chebi_lite.obo (or another of ChEBI's OBO files), gzipped or not.
    :raises ValueError: if the file doesn't give its release, or has no terms.
    """
    version, term = None, None
    names, secondary_ids, children = {}, set(), defaultdict(set)
    with open_maybe_gzipped(obo) as inf:
        for line in inf:
            tag, _, value = line.rstrip("\n").partition(": ")
            if line.startswith("["):  # A new stanza. A [Typedef]'s id is not a ChEBI one, so it sets no term.
                term = None
            elif tag == "data-version":
                version = value
            elif tag == "id" and value.startswith(f"{CHEBI}:"):
                term = value
            elif term is None:
                continue
            elif tag == "name":
                names[term] = value
            elif tag == "alt_id":
                secondary_ids.add((term, value))
            elif tag == "is_a":
                children[value.split()[0]].add(term)  # "CHEBI:16114 ! medicarpin"
    if version is None:
        raise ValueError(f"ChEBI ontology file {obo} has no data-version, so its release is unknown.")
    if not names:
        raise ValueError(f"ChEBI ontology file {obo} ({version}) has no terms.")
    return ChebiOntology(version, names, frozenset(secondary_ids), dict(children))


def read_chebi_sdf_ids(sdf):
    """Return the CURIE of every entry in ChEBI's SDF, without holding the file (almost 1 GB) in memory."""
    curies, is_id = set(), False
    with open_maybe_gzipped(sdf) as inf:
        for line in inf:
            if is_id:
                curies.add(line.strip())
            is_id = line.startswith(">") and normalize_sdf_tag(line) == "chebiid"
    return curies


def check_chebi_release(ontology, compounds_tsv, secondary_ids_tsv, sdf):
    """Raise unless ChEBI's ontology, flat files and SDF are from the same release.

    Only the ontology gives its release, so this compares what the files list. The ontology's published entries and
    secondary IDs are exactly those of compounds.tsv and secondary_ids.tsv in each of releases 254 to 258
    (docs/sources/CHEBI/README.md, "Checking that the files are one release"). The SDF has only entries with a structure,
    so its check is weaker: one release older passes unless ChEBI has since withdrawn one of its entries.

    The ids files are written from the ontology, and write_compendium() adds secondary IDs from secondary_ids.tsv
    after glom(), so a retired ID that the ontology still published would be in two cliques (#1125). That is also
    checked here, which is why the functions that write the ids files don't look for retired IDs.

    :param ontology: A ChebiOntology.
    :raises ValueError: naming some of the IDs that differ.
    """

    def check_same(what, in_ontology, in_file, path):
        if in_ontology != in_file:
            raise ValueError(
                f"ChEBI's ontology ({ontology.version}) and {path} are not from the same release. {what} only in the "
                f"ontology: {sorted(in_ontology - in_file)[:10]}; only in the file: {sorted(in_file - in_ontology)[:10]}."
            )

    published = set(ontology.names)
    check_same("Entries", published, set(read_chebi_compound_names(compounds_tsv)), compounds_tsv)
    check_same(
        "Secondary IDs",
        set(ontology.secondary_ids),
        set(read_chebi_secondary_ids(secondary_ids_tsv)),
        secondary_ids_tsv,
    )
    still_published = published & {secondary for _, secondary in ontology.secondary_ids}
    if still_published:
        raise ValueError(
            f"ChEBI ({ontology.version}) publishes {len(still_published)} IDs that are also secondary IDs of another "
            f"entry: {sorted(still_published)[:10]}."
        )
    sdf_ids = read_chebi_sdf_ids(sdf)
    if not sdf_ids:
        raise ValueError(f"Found no 'ChEBI ID' tag in ChEBI SDF file {sdf}; ChEBI has probably renamed it.")
    if not sdf_ids <= published:
        raise ValueError(
            f"ChEBI SDF file {sdf} has {len(sdf_ids - published)} entries that the ontology ({ontology.version}) doesn't, "
            f"so they are not from the same release: {sorted(sdf_ids - published)[:10]}."
        )
    logger.info("ChEBI's ontology, flat files and SDF are all from one release: %s", ontology.version)


def read_chebi_secondary_ids(secondary_ids_tsv):
    """
    Yield (primary CURIE, secondary CURIE) pairs from ChEBI's secondary_ids.tsv.

    Raises rather than skipping a row it can't read: the file is small (~19,000 rows) and every row in
    the 2026-12 release is two bare integers, so anything else means ChEBI changed the format, and a
    skipped row is a secondary ID that silently stops normalizing.

    :param secondary_ids_tsv: The path to secondary_ids.tsv, gzipped or not.
    :raise ValueError: If the header isn't CHEBI_SECONDARY_IDS_HEADER, or a row isn't two integers.
    """
    with open_maybe_gzipped(secondary_ids_tsv) as inf:
        header = inf.readline().rstrip("\n").split("\t")
        if header != CHEBI_SECONDARY_IDS_HEADER:
            raise ValueError(
                f"ChEBI secondary ID file {secondary_ids_tsv} has header {header}, not "
                f"{CHEBI_SECONDARY_IDS_HEADER}. ChEBI has probably changed its layout; update "
                f"read_chebi_secondary_ids() to match."
            )
        for line_number, line in enumerate(inf, start=2):
            line = line.rstrip("\n")
            if not line:
                continue
            columns = line.split("\t")
            if len(columns) != 2 or not all(column.isdigit() for column in columns):
                raise ValueError(
                    f"ChEBI secondary ID file {secondary_ids_tsv} line {line_number} is {line!r}, not "
                    f"two tab-separated ChEBI numbers."
                )
            yield f"{CHEBI}:{columns[0]}", f"{CHEBI}:{columns[1]}"


def read_chebi_compound_names(compounds_tsv):
    """
    Return {CURIE: name} for every entry in ChEBI's compounds.tsv, which lists all the entries ChEBI publishes, with
    or without a structure, and no retired ones.

    The name is the ascii_name column, which is the text UberGraph has as the label (the same for all but 19 of the
    218,531 entries in both, December 2026 against UberGraph in November). The name column has HTML markup.

    :param compounds_tsv: The path to compounds.tsv, gzipped or not.
    :raise ValueError: If the file isn't in the layout this expects, or lists nothing. chemicals.read_chebi_replacements()
        would otherwise take every replacement for unpublished.
    """
    with open_maybe_gzipped(compounds_tsv) as inf:
        # csv, not split("\t"): a quoted definition can hold a line break.
        reader = csv.reader(inf, delimiter="\t")
        header = next(reader, [])
        if header[:1] != ["id"] or "ascii_name" not in header:
            raise ValueError(
                f"ChEBI compounds file {compounds_tsv} has header {header}, which doesn't start with id or has no "
                f"ascii_name."
            )
        name_column = header.index("ascii_name")
        names = {}
        for row in reader:
            if not row:
                continue
            if not row[0].isdigit():
                raise ValueError(
                    f"ChEBI compounds file {compounds_tsv} line {reader.line_num} has ID {row[0]!r}, not a ChEBI number."
                )
            names[f"{CHEBI}:{row[0]}"] = row[name_column].strip()
    if not names:
        raise ValueError(f"ChEBI compounds file {compounds_tsv} lists no compounds.")
    return names
