import re
from collections import Counter, defaultdict

import src.datahandlers.mesh as mesh
import src.datahandlers.ncbitaxon as ncbitaxon
import src.datahandlers.umls as umls
from src.babel_utils import glom, read_identifier_file, unique_prefixes_from_config, write_compendium
from src.categories import ORGANISM_TAXON
from src.metadata.provenance import write_concord_metadata
from src.model.intermediates import read_concord_pairs, read_concords
from src.prefixes import MESH, NCBITAXON
from src.util import get_logger

logger = get_logger(__name__)

NCBI_TAXONOMY_SOURCE = {
    "type": "NCBITaxon",
    "name": "NCBI Taxonomy merged.dmp and delnodes.dmp",
    "url": "https://ftp.ncbi.nlm.nih.gov/pub/taxonomy/taxdump.tar.gz",
}


def write_mesh_ids(outfile, mesh_registry):
    """Write the taxon ids/MESH: MeSH trees B01-B05, the SCR_Organism records (both declared in taxon's section
    of src/datahandlers/mesh/tree_numbers.py), and every record with an NCBI Taxon registry number in
    mesh_registry (rule get_mesh_registry's TSV).

    NLM gives a handful of virus SCRs the record class SCR_Chemical but also an NCBI Taxon registry number,
    e.g. MESH:C000626778 "maize chlorotic mottle virus" (txid12138). The registry number is the more specific
    statement, so mesh.write_ids() adds them here and leaves them out of every other pipeline's ids/MESH; with
    their MeSH ID here, rule umls_mesh_ownership gives their UMLS CUIs to taxon as well (#1240).
    """
    mesh.write_pipeline_ids("taxon", outfile, mesh_registry)


def write_umls_ids(mrsty, outfile, *, umls_labels, mesh_ownership=None):
    """Select the UMLS CUIs the taxon pipeline claims by semantic type.

    ``mesh_ownership`` (the umls_mesh_ownership rule's output) makes a CUI follow its MeSH descriptor
    (umls.apply_mesh_ownership): a CUI another pipeline owns is dropped here and a CUI this pipeline owns is added.
    A plant or virus CUI whose descriptor is an anatomy A-tree or SCR_Chemical record leaves taxon this way
    (https://github.com/NCATSTranslator/Babel/issues/1123).
    """
    # UMLS categories that should be classified as taxa:
    # - A1.1.3: Eukaryote (https://uts.nlm.nih.gov/uts/umls/semantic-network/T204)
    # - A1.1.2: Bacterium (https://uts.nlm.nih.gov/uts/umls/semantic-network/T007)
    # - A1.1.3.3: Plant (https://uts.nlm.nih.gov/uts/umls/semantic-network/T002)
    # - A1.1.3.2: Fungus (https://uts.nlm.nih.gov/uts/umls/semantic-network/T004)
    # - A1.1.3.1.1.3: Fish (https://uts.nlm.nih.gov/uts/umls/semantic-network/T013)
    # - A1.1.3.1.1.2: Bird (https://uts.nlm.nih.gov/uts/umls/semantic-network/T012)
    # - A1.1.4: Virus (https://uts.nlm.nih.gov/uts/umls/semantic-network/T005)
    # - A1.1.3.1.1.4: Mammal (https://uts.nlm.nih.gov/uts/umls/semantic-network/T015)
    # - A1.1.3.1.1.5: Reptile (https://uts.nlm.nih.gov/uts/umls/semantic-network/T014)
    # - A1.1.3.1.1.1: Amphibian (https://uts.nlm.nih.gov/uts/umls/semantic-network/T011)
    # - A1.1.1: Archaeon (https://uts.nlm.nih.gov/uts/umls/semantic-network/T194)
    # - A1.1.3.1: Animal (https://uts.nlm.nih.gov/uts/umls/semantic-network/T008)
    # - A1.1: Organism (https://uts.nlm.nih.gov/uts/umls/semantic-network/T001)
    # - A1.1.3.1.1: Vertebrate (https://uts.nlm.nih.gov/uts/umls/semantic-network/T010)
    #
    # Not clear if these should be included, so left out for now:
    # - A1.1.3.1.1.4.1: Human (https://uts.nlm.nih.gov/uts/umls/semantic-network/T016)
    #   (presumably the human taxon is represented as _Homo sapiens_, which is http://id.nlm.nih.gov/mesh/D006801)

    umlsmap = {
        x: ORGANISM_TAXON
        for x in [
            "A1.1.3",
            "A1.1.2",
            "A1.1.3.3",
            "A1.1.3.2",
            "A1.1.3.1.1.3",
            "A1.1.3.1.1.2",
            "A1.1.4",
            "A1.1.3.1.1.4",
            "A1.1.3.1.1.5",
            "A1.1.3.1.1.1",
            "A1.1.1",
            "A1.1.3.1",
            "A1.1",
            "A1.1.3.1.1",
        ]
    }
    umls.write_umls_ids(
        mrsty,
        umlsmap,
        outfile,
        umls_labels=umls_labels,
        mesh_ownership=mesh_ownership,
        pipeline="taxon",
    )


# Name classes in NCBI Taxonomy's names.dmp that say a name is only part of a taxon, not the taxon itself:
# "includes" names a group the taxon contains, and "in-part" one that overlaps it. When NCBI merges a taxon
# into a broader one, the old name is usually kept under one of these (Pancrustacea "includes" Crustacea).
#
# A record matching one of these is not linked to the taxon even if another of its names matches one of
# the taxon's synonyms. Those mixed matches are almost always a group sunk into a broader one, whose old
# name NCBI keeps as a nomenclatural synonym: UMLS "Emex" has both "Emex" and "Rumex subgen. Emex" as
# names, and NCBI lists the first as a synonym of Rumex and the second as a name Rumex "includes", but the
# record is the subgenus, not all of Rumex.
NCBITAXON_PARTIAL_NAME_CLASSES = {"includes", "in-part"}

# Name classes in names.dmp that name the taxon itself: its scientific name, and alternative forms of it
# ("Ebolavirus" for NCBITaxon:3044781 "Orthoebolavirus"). A "synonym" is not one, as it can be the old
# name of a group sunk into the taxon, like "Emex" above. A record whose own label is one of these names is
# "named after" the taxon, and follows a merge into it even if another of its names is a partial name:
# UMLS and MeSH "Ebolavirus" are also called "Ebola-like viruses", which NCBI files under "includes".
NCBITAXON_OWN_NAME_CLASSES = {"scientific name", "equivalent name"}

# How UMLS decorates the name of a taxon in a label: a leading rank ("Genus Eptesicus"), SNOMED CT's semantic tag
# ("Molossus rufus (organism)") and the "<...>" NCBI adds to tell homonyms apart ("Lotus <Loteae>"), casefolded as
# labels are here. The ranks are those from genus up among the labels of the taxon concords' records
# (docs/sources/NCBITaxon/umls-and-obsolete-ids/label-decorations.md). "Subgenus X" and "X <subgenus>" stay as they
# are, because a subgenus can share its genus's name.
#
# Removing "<...>" can't pick the wrong homonym: a record only competes over taxa its source links it to, and if two
# of those share the name, they tie. The text isn't matched to the "unique name" column of names.dmp instead because
# UMLS often keeps one that NCBI has since changed ("Ctenophora <Eumetazoa>" is now "Ctenophora <comb jellies>"), and
# doing so changed no link in the 2026-12-19 concords.
LABEL_RANK_PREFIX = re.compile(
    r"^(?:(?:sub|super)?family|(?:sub|super|infra)?order|(?:sub|super|infra)?class|(?:sub)?phylum|tribe|genus)\s+(?=\S)"
)
LABEL_ORGANISM_TAG = re.compile(r"\s+\(organism\)$")
LABEL_HOMONYM_TAG = re.compile(r"\s+<(?![^<>]*\bsubgenus\b)[^<>]*>$")

# What update_obsolete_ncbitaxon_ids() decided about each row it changed or dropped (see
# resolve_obsolete_ncbitaxon_ids() for what each means). These are also the keys of the counts recorded
# under "ncbitaxon_links" in the concord metadata YAMLs.
REMAPPED_MERGED = "remapped_merged"
DROPPED_MERGED_ALREADY_LINKED = "dropped_merged_already_linked"
DROPPED_MERGED_CONFLICTS_WITH_DIRECT = "dropped_merged_conflicts_with_direct"
DROPPED_MERGED_INTO_BROADER_TAXON = "dropped_merged_into_broader_taxon"
DROPPED_MERGED_SUPERSEDED_BY_DIRECT = "dropped_merged_superseded_by_direct"
DROPPED_MERGED_AMBIGUOUS = "dropped_merged_ambiguous"
DROPPED_DELETED = "dropped_deleted"
DROPPED_UNKNOWN = "dropped_unknown"
DROPPED_CURRENT_AMBIGUOUS = "dropped_current_ambiguous"
DROPPED_PARTNER_CONFLICT = "dropped_partner_conflict"
NCBITAXON_LINK_DECISIONS = [
    REMAPPED_MERGED,
    DROPPED_MERGED_ALREADY_LINKED,
    DROPPED_MERGED_CONFLICTS_WITH_DIRECT,
    DROPPED_MERGED_INTO_BROADER_TAXON,
    DROPPED_MERGED_SUPERSEDED_BY_DIRECT,
    DROPPED_MERGED_AMBIGUOUS,
    DROPPED_DELETED,
    DROPPED_UNKNOWN,
    DROPPED_CURRENT_AMBIGUOUS,
    DROPPED_PARTNER_CONFLICT,
]

# How each taxon concord is described in its metadata YAML.
TAXON_CONCORD_METADATA = {
    "UMLS": {
        "name": "build_taxon_umls_relationships()",
        "description": "umls.build_sets() using UMLS MRCONSO to link taxon CUIs to MeSH (MSH) and NCBI Taxonomy "
        "(NCBI), then update_obsolete_ncbitaxon_ids() to update merged IDs, remove deleted and unknown ones, and "
        "resolve conflicting NCBITaxon links.",
        "sources": [{"type": "UMLS", "name": "MRCONSO"}, NCBI_TAXONOMY_SOURCE],
    },
    "NCBI_MESH": {
        "name": "build_relationships()",
        "description": "Links MeSH to NCBI Taxonomy through txid registry numbers in the MeSH registry, then "
        "update_obsolete_ncbitaxon_ids() to update merged IDs, remove deleted and unknown ones, and resolve "
        "conflicting NCBITaxon links.",
        # Plus the MeSH downloads the registry came from: see write_taxon_concords().
        "sources": [NCBI_TAXONOMY_SOURCE],
    },
}


def ncbitaxon_link(row):
    """Return (other CURIE, NCBITaxon CURIE) for a row linking a non-NCBITaxon CURIE to NCBITaxon, else None."""
    subject, _, obj = row
    subject_is_taxon = subject.startswith(f"{NCBITAXON}:")
    obj_is_taxon = obj.startswith(f"{NCBITAXON}:")
    if obj_is_taxon and not subject_is_taxon:
        return subject, obj
    if subject_is_taxon and not obj_is_taxon:
        return obj, subject
    return None


def partner_map(concords):
    """Map each non-NCBITaxon CURIE to the non-NCBITaxon CURIEs it is linked to (e.g. UMLS <-> MeSH)."""
    partners = defaultdict(set)
    for rows in concords.values():
        for subject, _, obj in rows:
            if not subject.startswith(f"{NCBITAXON}:") and not obj.startswith(f"{NCBITAXON}:"):
                partners[subject].add(obj)
                partners[obj].add(subject)
    return partners


def read_record_names(identifiers, label_files, synonym_files):
    """
    Read the labels and synonyms of the given MeSH/UMLS identifiers, casefolded for matching.

    :param identifiers: The CURIEs to read names for; all others are skipped.
    :param label_files: Label files (CURIE\tlabel).
    :param synonym_files: Synonym files (CURIE\tpredicate\tsynonym).
    :return: A tuple (labels, names) of dicts mapping each CURIE to a set of casefolded names: `labels` holds
        only its labels, and `names` its labels and synonyms.
    :raises ValueError: if a line for one of the identifiers is missing its name column.
    """
    labels = defaultdict(set)
    names = defaultdict(set)
    files = [(f, 1, True) for f in label_files] + [(f, 2, False) for f in synonym_files]
    for filename, name_column, is_label in files:
        with open(filename) as inf:
            for line_number, line in enumerate(inf, start=1):
                parts = line.rstrip("\n").split("\t")
                if parts[0] not in identifiers:
                    continue
                if len(parts) <= name_column:
                    raise ValueError(f"{filename}:{line_number} has no name in column {name_column + 1}: {line!r}")
                name = parts[name_column].strip().casefold()
                names[parts[0]].add(name)
                if is_label:
                    labels[parts[0]].add(name)
    return labels, names


def undecorated_label(label):
    """Return a casefolded label without its leading rank (genus or above), SNOMED CT's "(organism)" or NCBI's "<...>"."""
    for decoration in (LABEL_ORGANISM_TAG, LABEL_HOMONYM_TAG, LABEL_RANK_PREFIX):
        label = decoration.sub("", label)
    return label


def pick_named(options, matchers):
    """Return the one option that the first matcher to match any of them matches, or None if it matches several.

    `matchers` go from the best evidence to the weakest. A tie on better evidence is not broken by weaker evidence.
    That also means an option that wins keeps winning when other options are taken away, which step 3 of
    resolve_obsolete_ncbitaxon_ids() relies on when it repeats a choice with fewer records.
    """
    for matches in matchers:
        hits = [option for option in options if matches(option)]
        if hits:
            return hits[0] if len(hits) == 1 else None
    return None


def resolve_obsolete_ncbitaxon_ids(concords, merged, deleted, record_labels, record_names, taxon_names):
    """
    Decide what to do with every row in the taxon concords whose NCBITaxon link is obsolete, unknown or in conflict.

    This is the logic behind update_obsolete_ncbitaxon_ids(); see its docstring for why each rule exists. It
    looks at all the concords together, because the taxon cliques are built from all of them: a MeSH
    record can reach a taxon through its UMLS partner, and the other way around.

    A record's names are its own labels and synonyms and those of its partners (the non-NCBITaxon CURIEs it
    shares a concord row with, even one step 3 cuts): a MeSH record's entry terms are synonyms of its UMLS
    CUI. A record is "named after" a taxon if its own label is the taxon's scientific name or, failing that for
    every competitor, another of its own names (NCBITAXON_OWN_NAME_CLASSES) or, failing that, if any of the
    record's names is one of them (pick_named()). A label counts without its decoration ("Genus Eptesicus") when
    no competitor's matches as it stands (undecorated_label()).

    Rows are checked in this order:

    1. DROPPED_DELETED: the row's NCBITaxon ID was deleted.
    2. DROPPED_UNKNOWN: the row's NCBITaxon ID, or the ID it was merged into, isn't a current taxon (it is not
       in `taxon_names`).
    3. Conflicts between rows linking current IDs, which would leave glom() to choose by row order:
       a. DROPPED_CURRENT_AMBIGUOUS: a record links directly to several taxa, or several records of one
          prefix link directly to a taxon. Only the one row named after the other side is kept (taxa for
          a record first, then records for a taxon); if there isn't exactly one, all of them are dropped.
       What is left can still conflict across a partner row, since glom() follows those too. Such a
       conflict is settled by cutting the links of the record where it is, never its partner's links:
       b. DROPPED_CURRENT_AMBIGUOUS: a record linking directly to one taxon while a partner links directly
          to another loses its own link if it is named after the partner's taxon (named_taxon()), unless
          that partner is losing its own link here too. Two partners each named after the other's taxon
          are left to step 3c, which keeps both links and cuts the row between them. A record that loses its
          link here doesn't count as a rival for that taxon in 3a, which is decided again without it.
       c. DROPPED_PARTNER_CONFLICT: a record still reaching several taxa that way keeps its own direct
          link, or else the one taxon it is named after, and loses its partner rows to the others.
       d. DROPPED_PARTNER_CONFLICT: a taxon reached by several records of one prefix, some only through
          partners. The record linking to it directly wins (after step 3a there is at most one), or else
          the one named after it; the others lose their partner rows to it. If neither settles it, all
          of them do.

    A record "reaches" a taxon directly if a row left by these steps links it or one of its partners to
    that taxon. A row with a merged NCBITaxon ID is then checked in this order:

    4. DROPPED_MERGED_ALREADY_LINKED: the record already reaches the current taxon directly, so the
       remapped row adds nothing.
    5. DROPPED_MERGED_CONFLICTS_WITH_DIRECT: the record reached a different taxon directly before step 3,
       whether or not step 3 kept that link or the partner row it went through. A record whose direct links
       step 3 dropped as ambiguous, or that lost its partner to another record, is no better known through
       a merged ID. The same goes if one of its partners reaches a different taxon after step 3, even
       through a record that isn't the record's own partner: the remapped row would give that partner two.
    6. DROPPED_MERGED_INTO_BROADER_TAXON: NCBI lists one of the record's names under the current taxon with a
       class in NCBITAXON_PARTIAL_NAME_CLASSES, i.e. the merge made the record part of a broader taxon --
       unless the record's own label is one of the current taxon's own names.
    7. DROPPED_MERGED_SUPERSEDED_BY_DIRECT: a different record with the same prefix as the record or one of
       its partners reaches the current taxon directly, and only one of each prefix can join its clique; or
       step 3 dropped every direct link from records of that prefix to the taxon because it couldn't tell
       which was right, and a merged ID can't settle that either.
    8. DROPPED_MERGED_AMBIGUOUS: after the rules above, the record would reach several taxa through
       remapped rows, or several records of one prefix would reach the current taxon only through remapped
       rows and it isn't the one named after the taxon.
    9. REMAPPED_MERGED: otherwise, the row is kept with the merged ID replaced.

    :param concords: A dict mapping each concord name to its (subject, predicate, object) rows.
    :param merged: A dict mapping merged NCBITaxon CURIEs to their replacements (read_obsolete_taxa()).
    :param deleted: A set of deleted NCBITaxon CURIEs (read_obsolete_taxa()).
    :param record_labels: A dict mapping MeSH/UMLS CURIEs to casefolded labels (read_record_names()).
    :param record_names: A dict mapping MeSH/UMLS CURIEs to casefolded labels and synonyms (read_record_names()).
        Both must cover every record in the concords.
    :param taxon_names: A dict mapping each current NCBITaxon CURIE to {name: set of name classes}
        (read_taxon_names()). It must cover every NCBITaxon ID in the concords and every merge target of one:
        a taxon missing from it is taken not to exist.
    :return: A tuple (rows, decisions). `rows` maps each concord name to the rows to write, in their
        original order with merged IDs replaced and duplicates removed. `decisions` is a list of dicts, one
        per row changed or dropped, with keys concord, identifier, obsolete, current, decision and partner
        (`obsolete` is empty for a current ID and `current` for an ID with no current replacement). A
        DROPPED_PARTNER_CONFLICT row links `identifier` to `partner`, and `current` is the taxon it led to;
        `partner` is empty for every other decision.
    """
    decisions = []
    dropped = set()  # (concord name, row index) of the rows not to write

    def decide(key, identifier, obsolete, current, decision, partner=""):
        decisions.append(
            {
                "concord": key[0],
                "identifier": identifier,
                "obsolete": obsolete,
                "current": current,
                "decision": decision,
                "partner": partner,
            }
        )
        if decision != REMAPPED_MERGED:
            dropped.add(key)

    # Step 3 cuts some partner rows, and a cut partner no longer reaches anything through the record. But a
    # record's names stay its partners' too: a MeSH heading's entry terms are still its CUI's synonyms.
    partners = partner_map(concords)
    name_partners = partner_map(concords)

    def with_partners(identifier):
        return {identifier} | partners[identifier]

    def prefix(curie):
        return curie.split(":")[0]

    def labels_of(curie):
        return record_labels.get(curie, set())

    def undecorated_labels_of(curie):
        return {undecorated_label(label) for label in labels_of(curie)}

    def names_of(curie):
        names = (record_names.get(c, set()) | undecorated_labels_of(c) for c in {curie} | name_partners[curie])
        return set().union(*names)

    def name_classes(taxon):
        result = defaultdict(set)
        for taxon_name, classes in taxon_names.get(taxon, {}).items():
            result[taxon_name.strip().casefold()] |= classes
        return result

    def own_names(taxon, classes=NCBITAXON_OWN_NAME_CLASSES):
        return {n for n, name_class in name_classes(taxon).items() if name_class & classes}

    # The ways a record can be named after a taxon, best first, as functions of (record, taxon). A scientific name
    # comes before an equivalent name because NCBI keeps a renamed virus's old name as an equivalent name, and UMLS
    # has a CUI for each: "Gammapolyomavirus avis" and "Budgerigar fledgling disease polyomavirus". An exact label
    # comes before an undecorated one so that "Genus X" can't tie with "X".
    scientific = {"scientific name"}
    naming_evidence = [
        lambda record, taxon: labels_of(record) & own_names(taxon, scientific),
        lambda record, taxon: undecorated_labels_of(record) & own_names(taxon, scientific),
        lambda record, taxon: labels_of(record) & own_names(taxon),
        lambda record, taxon: undecorated_labels_of(record) & own_names(taxon),
        lambda record, taxon: names_of(record) & own_names(taxon),
    ]

    def named_taxon(record, taxa):
        """The one taxon in `taxa` named after `record` (pick_named()), or None."""
        return pick_named(taxa, [lambda t, m=matches: m(record, t) for matches in naming_evidence])

    def named_record(records, taxon):
        """The one record in `records` named after `taxon` (pick_named()), or None."""
        return pick_named(records, [lambda r, m=matches: m(r, taxon) for matches in naming_evidence])

    # 1-2. Deleted and unknown IDs.
    links = {}
    partner_rows = defaultdict(list)  # frozenset of the two records -> (concord name, row index) of their rows
    for name, rows in concords.items():
        for index, row in enumerate(rows):
            link = ncbitaxon_link(row)
            if any(curie in deleted for curie in row):
                identifier, taxon = link if link else (row[0], row[2])
                decide((name, index), identifier, taxon, "", DROPPED_DELETED)
            elif link and merged.get(link[1], link[1]) not in taxon_names:
                decide((name, index), link[0], link[1], "", DROPPED_UNKNOWN)
            elif link:
                links[(name, index)] = link
            elif not any(curie.startswith(f"{NCBITAXON}:") for curie in row[0::2]):
                partner_rows[frozenset(row[0::2])].append((name, index))

    def reach_maps(direct_links):
        """Who reaches each current taxon directly, and which current taxa each record reaches directly."""
        direct = defaultdict(set)
        reaches = defaultdict(set)
        for identifier, taxon in direct_links.values():
            for curie in with_partners(identifier):
                direct[taxon].add(curie)
                reaches[curie].add(taxon)
        return direct, reaches

    # 3a. Conflicts between rows linking current IDs, first among each record's own rows: a record linking to
    # several taxa, then a taxon linked to several records of one prefix.
    direct_links = {key: link for key, link in links.items() if link[1] not in merged}
    # A merged ID is weaker evidence than any direct link, even one dropped here (rule 5). This is taken before
    # step 3 cuts any partner rows too, and a cut partner's link still counts: the cut settles which record
    # joins the partner's taxon, not that the record is something else. A CUI giving way in 3d to another
    # CUI with NCBI's atom is usually a second CUI for that organism, and its merged ID would move it to a
    # different taxon its MeSH heading contradicts. Its partners' names stay its own for the same reason.
    _, reached_before_step_3 = reach_maps(direct_links)

    def drop_direct(rejected):
        """Drop every direct link for which rejected(identifier, taxon) is true."""
        for key, (identifier, taxon) in list(direct_links.items()):
            if rejected(identifier, taxon):
                decide(key, identifier, "", taxon, DROPPED_CURRENT_AMBIGUOUS)
                del direct_links[key]

    taxa_of = defaultdict(set)
    for identifier, taxon in direct_links.values():
        taxa_of[identifier].add(taxon)
    kept_taxon = {identifier: named_taxon(identifier, taxa) for identifier, taxa in taxa_of.items() if len(taxa) > 1}
    drop_direct(lambda identifier, taxon: identifier in kept_taxon and kept_taxon[identifier] != taxon)

    # Every record now links directly to at most one taxon, but several records of one prefix can still link to the
    # same taxon (the rest of 3a), and conflicts across a partner row remain, which glom() follows like any other:
    # a record can reach one taxon directly and another through its partner (3b, 3c), or compete for a taxon with
    # a record that reaches it through a partner (3d). These are settled by cutting the links of the record where
    # the conflict is, never its partner's: when two UMLS CUIs compete for a taxon that one of them reaches
    # through a MeSH heading, the MeSH txid still links that heading to the taxon.
    def own_taxon():
        return {identifier: taxon for identifier, taxon in direct_links.values()}

    def choose_records(taxon_of):
        """Choose the record of each prefix that keeps each taxon: {(prefix, taxon): record, or None if unsettled}."""
        records_of = defaultdict(set)
        for identifier, taxon in taxon_of.items():
            records_of[(prefix(identifier), taxon)].add(identifier)
        return {
            group: next(iter(records)) if len(records) == 1 else named_record(records, group[1])
            for group, records in records_of.items()
        }

    # 3b. A record whose direct link reaches a different taxon from its partner's loses that link if it is
    # named after the partner's taxon instead: UMLS and MeSH "Daboia" are both named after the genus, which
    # the CUI's NCBI atom names, so the MeSH heading's txid for the species Daboia russelii is dropped.
    # A record is only dropped if the taxon it is named after is linked by a partner that is sure to keep that
    # link, because it won that taxon in 3a and isn't named after another taxon itself. Two partners each named
    # after the other's taxon would otherwise both lose their links, leaving the row between them joining two
    # records with no taxon; 3c settles that crossed pair instead, keeping each record's own link and cutting the
    # row. Deciding a whole round from one pass, rather than dropping one link at a time and looking again, keeps
    # the result independent of the order the records come in.
    def named_after_partners_taxon(taxon_of, kept):
        """The records in `taxon_of` that give up their link, given the links that survive 3a (`kept`)."""
        named_elsewhere = {}
        for record, taxon in taxon_of.items():
            reached = {taxon} | {kept[p] for p in partners[record] if p in kept}
            named = named_taxon(record, reached) if len(reached) > 1 else None
            if named not in (None, taxon):
                named_elsewhere[record] = named
        return {
            record
            for record, named in named_elsewhere.items()
            if any(kept.get(p) == named and p not in named_elsewhere for p in partners[record])
        }

    # The rest of 3a and 3b are repeated together until 3b finds nothing more. A record that 3b moves to its
    # partner's taxon was never a rival for its own, so 3a has to choose again without it: settling 3a once and for
    # all first would drop the other record that links to the taxon, and leave the taxon with none. That holds for a
    # record that lost or tied in 3a too, so 3b looks at every record's link and not only at the winners'. Each
    # round takes at least one record out, so this ends.
    taxon_of = own_taxon()
    while True:
        kept_record = choose_records(taxon_of)
        kept = {record: taxon for (_, taxon), record in kept_record.items() if record is not None}
        losing = named_after_partners_taxon(taxon_of, kept)
        if not losing:
            break
        taxon_of = {record: taxon for record, taxon in taxon_of.items() if record not in losing}
    # After the first part of 3a each record links directly to at most one taxon, so this drops exactly the links
    # of the records that lost a taxon in 3a or gave it up in 3b.
    drop_direct(lambda identifier, taxon: identifier not in kept)
    # The (prefix, taxon) pairs step 3 couldn't settle (here or in 3d): no record of that prefix may join the
    # taxon through a merged ID either (rule 7).
    unsettled = {group for group, record in kept_record.items() if record is None}

    def cut_partner_rows(cuts):
        """Drop the partner rows between each (record, partner) in `cuts`, recording the taxon they led to."""
        for record, partner, taxon in cuts:
            for key in partner_rows[frozenset((record, partner))]:
                if key not in dropped:
                    decide(key, record, "", taxon, DROPPED_PARTNER_CONFLICT, partner=partner)
            partners[record].discard(partner)
            partners[partner].discard(record)

    # 3c. A record still reaching several taxa keeps its own direct link, or else the one taxon it is named
    # after, and loses its partner rows to the others; if neither settles it, it loses all of them.
    taxon_of = own_taxon()
    cuts = []
    for record in list(partners):
        taxa = {taxon_of[c] for c in with_partners(record) if c in taxon_of}
        if len(taxa) < 2:
            continue
        keep = taxon_of.get(record) or named_taxon(record, taxa)
        cuts += [(record, p, taxon_of[p]) for p in sorted(partners[record]) if p in taxon_of and taxon_of[p] != keep]
    cut_partner_rows(cuts)

    # 3d. Records of one prefix reaching the same taxon, some through partners. At most one of them links to
    # it directly by now, and that one wins: the direct link is the better evidence. Names only decide among
    # records that all reach it through partners, as a name can't outweigh a source's own link: UMLS "Pupa"
    # (the insect stage) carries NCBI's atom for the gastropod genus Pupa, and its MeSH heading "Pupa" would
    # otherwise beat MeSH "Pupa, gastropods", whose txid names that genus. The others, which reach it only
    # through partners, lose their partner rows to it; if nothing settles it, all of them do.
    taxon_of = own_taxon()
    groups = defaultdict(set)
    for identifier, taxon in taxon_of.items():
        for curie in with_partners(identifier):
            groups[(prefix(curie), taxon)].add(curie)
    cuts = []
    # Sorted, so that the decisions come out in the same order whatever the hash seed.
    for (group_prefix, taxon), curies in sorted(groups.items()):
        if len(curies) < 2:
            continue
        linked = [c for c in curies if taxon_of.get(c) == taxon]
        winner = linked[0] if linked else named_record(curies, taxon)
        if winner is None:
            unsettled.add((group_prefix, taxon))
        for curie in sorted(curies - {winner}):
            cuts += [(curie, p, taxon) for p in sorted(partners[curie]) if taxon_of.get(p) == taxon]
    cut_partner_rows(cuts)

    direct, reaches = reach_maps(direct_links)

    # 4-7. Merged IDs that can be decided one row at a time.
    candidates = []
    for key, (identifier, obsolete) in links.items():
        if obsolete not in merged:
            continue
        current = merged[obsolete]
        target_names = name_classes(current)
        matched_classes = set().union(*(target_names.get(n, set()) for n in names_of(identifier)))
        # A partner can reach a taxon that the record doesn't, through another partner of its own: a MeSH heading
        # two CUIs share, say. Remapping the record would then give the partner two taxa.
        reached_by_partners = set().union(*(reaches[partner] for partner in partners[identifier]))
        if current in reaches[identifier]:
            decision = DROPPED_MERGED_ALREADY_LINKED
        elif (reached_before_step_3[identifier] | reached_by_partners) - {current}:
            decision = DROPPED_MERGED_CONFLICTS_WITH_DIRECT
        elif matched_classes & NCBITAXON_PARTIAL_NAME_CLASSES and not (
            undecorated_labels_of(identifier) & own_names(current)
        ):
            decision = DROPPED_MERGED_INTO_BROADER_TAXON
        elif any(prefix(r) == prefix(d) and r != d for r in with_partners(identifier) for d in direct[current]) or any(
            (prefix(r), current) in unsettled for r in with_partners(identifier)
        ):
            decision = DROPPED_MERGED_SUPERSEDED_BY_DIRECT
        else:
            candidates.append((key, identifier, obsolete, current))
            continue
        decide(key, identifier, obsolete, current, decision)

    # 8-9. Merged IDs competing with each other: records reaching several taxa only through remapped rows, and
    # records of one prefix reaching the same taxon only through remapped rows.
    claimants = defaultdict(set)
    targets = defaultdict(set)
    for _, identifier, _, current in candidates:
        for curie in with_partners(identifier):
            claimants[(prefix(curie), current)].add(curie)
            targets[curie].add(current)
    losers = {(curie, current) for curie, currents in targets.items() if len(currents) > 1 for current in currents}
    for (_, current), curies in claimants.items():
        if len(curies) < 2:
            continue
        winner = named_record(curies, current)
        losers |= {(curie, current) for curie in curies if curie != winner}
    for key, identifier, obsolete, current in candidates:
        ambiguous = any((curie, current) in losers for curie in with_partners(identifier))
        decide(key, identifier, obsolete, current, DROPPED_MERGED_AMBIGUOUS if ambiguous else REMAPPED_MERGED)

    output = {}
    for name, rows in concords.items():
        output[name] = []
        seen = set()
        for index, row in enumerate(rows):
            if (name, index) in dropped:
                continue
            new_row = tuple(merged.get(curie, curie) for curie in row)
            # Two merged IDs can be remapped to the same current ID, so dedupe after remapping.
            if new_row in seen:
                continue
            seen.add(new_row)
            output[name].append(new_row)
    return output, decisions


def update_obsolete_ncbitaxon_ids(concords, taxdump, label_files, synonym_files):
    """
    Write the taxon concords so that they only refer to current NCBITaxon IDs, and so that concord row order
    never decides which record joins a taxon.

    MeSH and UMLS both cross-reference NCBI Taxonomy IDs that have since been merged into another taxon or
    deleted. Left alone, these become unlabeled NCBITaxon identifiers that compete with the current ID for
    the same MeSH or UMLS identifier (we only allow one of each prefix per clique), and whichever concord
    row glom() sees first wins. So we replace merged IDs with the ID they were merged into, and drop rows
    pointing at deleted IDs, or at IDs NCBI doesn't list at all (a typo in a MeSH txid, say).

    The same competition happens between current IDs: UMLS gives some CUIs NCBI atoms for two taxa (a genus
    and its type species, or two homonyms), and gives some taxa to two CUIs (a species and a strain). Only
    the link whose record is named after the taxon is kept; if none or several are, all are dropped. Before
    UMLS's NCBI atoms were read at all, none of these CUIs had an NCBITaxon link.

    It also happens across a partner row (a CUI's MeSH heading), which glom() follows like any other:

    - A CUI's NCBI atom names one taxon and its MeSH heading's txid another. A record named after its
      partner's taxon gives up its own link: MeSH and UMLS "Daboia" are both named after the genus, which
      the CUI's atom names, so the MeSH txid for the species Daboia russelii is dropped. If each is named
      after its own taxon, the two records are different taxa, and the row linking them is dropped instead
      (UMLS "Lentinus" and MeSH "Lentinula").
    - Two CUIs compete for a taxon, one through its NCBI atom and one through its MeSH heading. The atom is
      the better evidence, so the other CUI loses the row to its MeSH heading, which keeps its txid: UMLS
      "Mesomycoplasma molare" keeps NCBITaxon:171288, which UMLS "Mycoplasma molare" reached only through
      MeSH "Mycoplasma molare". Dropping the MeSH txid instead would lose a correct link.

    Conflicts are only looked for one partner row away. That is enough for these concords: following every
    row as glom() does finds no component with two CURIEs of one prefix, which
    test_taxon_concords_leave_glom_no_choice() in tests/pipeline/test_taxon.py checks on a build and
    docs/sources/NCBITaxon/umls-and-obsolete-ids/scripts/glom_replay.py counts.

    Following a merge is not always right either, and resolve_obsolete_ncbitaxon_ids() drops a remapped row
    when:

    - The record already links directly to a different taxon. The direct link is the better evidence, and
      keeping both would make the two taxa compete for the record. This holds even if the direct links
      were dropped as ambiguous: a merged ID would otherwise link a record we couldn't place to a taxon no
      name check has approved.
    - NCBI says the current taxon only includes the record: "Crustacea" (NCBITaxon:6657) was merged into
      NCBITaxon:197562 "Pancrustacea", which also contains insects, and Pancrustacea lists "Crustacea" as a
      name it "includes". Following the merge would make UMLS and MeSH "Crustacea" mean Pancrustacea. A
      record whose own label is the current taxon's scientific or equivalent name is followed anyway.
    - Another record of the same prefix links to the current taxon directly. NCBI often merges two species
      names into one taxon while MeSH and UMLS keep a record for each, so a remapped row can point at a
      taxon another record already links to (MESH:C000668355 "Collybia dryophila" -> merged NCBITaxon:71877
      -> NCBITaxon:206318, which MESH:C000672803 "Gymnopus dryophilus" links to directly). Only one of them
      can join that clique, and the direct link is the better evidence. This is checked across both
      concords, since a MeSH record can link to a taxon through its UMLS CUI and vice versa. If several
      records of the prefix linked to the taxon directly and all were dropped as ambiguous, a merged ID
      doesn't get to pick a winner among them either.
    - Several records would reach the current taxon only through merged IDs, or one record would reach
      several taxa. Unless exactly one of them is named after the taxon, we can't tell which is right, so
      none of them are linked to it.

    In each case, leaving both rows in would let concord row order decide which record joins the taxon. The
    same reasoning applies when step 3 dropped the direct links as ambiguous: a merged ID would otherwise
    settle what the direct links couldn't, with no name check.

    :param concords: A dict mapping each concord name (a key of TAXON_CONCORD_METADATA) to a tuple of
        (input concord file, output concord file).
    :param taxdump: taxdump.tar, from which merged.dmp, delnodes.dmp and names.dmp are read.
    :param label_files: Label files (CURIE\tlabel) for the MeSH and UMLS records in the concords.
    :param synonym_files: Synonym files (CURIE\tpredicate\tsynonym) for the same records.
    :return: A tuple (counts, decisions): `counts` maps each concord name to its counts for the concord
        metadata, and `decisions` lists every row that was changed or dropped (see
        resolve_obsolete_ncbitaxon_ids()).
    """
    merged, deleted = ncbitaxon.read_obsolete_taxa(taxdump)
    rows = {name: list(read_concords(infile)) for name, (infile, _) in concords.items()}

    records = set()
    taxa = set()
    for concord_rows in rows.values():
        for row in concord_rows:
            for curie in row[0::2]:
                if curie.startswith(f"{NCBITAXON}:"):
                    taxa |= {curie, merged.get(curie, curie)}
                else:
                    records.add(curie)
    record_labels, record_names = read_record_names(records, label_files, synonym_files)
    taxon_names = ncbitaxon.read_taxon_names(taxdump, taxa)

    output, decisions = resolve_obsolete_ncbitaxon_ids(rows, merged, deleted, record_labels, record_names, taxon_names)

    counts = {}
    for name, (_, outfile) in concords.items():
        with open(outfile, "w") as outf:
            for row in output[name]:
                outf.write("\t".join(row) + "\n")
        decided = Counter(d["decision"] for d in decisions if d["concord"] == name)
        counts[name] = {"ncbitaxon_links": {key: decided[key] for key in NCBITAXON_LINK_DECISIONS}}
        logger.info(f"Resolved NCBITaxon links in {outfile}: {counts[name]['ncbitaxon_links']}")
    return counts, decisions


def write_taxon_concords(concords, taxdump, label_files, synonym_files, *, mesh_rdf_source, mesh_xml_sources):
    """
    Write the final taxon concords and their metadata from the raw concords.

    The raw concords come from build_taxon_umls_relationships() and build_relationships(); this replaces
    or drops their obsolete NCBITaxon IDs (update_obsolete_ncbitaxon_ids()) and records what it did in each
    concord's metadata YAML.

    :param concords: A dict mapping each concord name (a key of TAXON_CONCORD_METADATA) to a tuple of
        (raw concord file, output concord file, output metadata YAML).
    :param taxdump: taxdump.tar.
    :param label_files: Label files for the MeSH and UMLS records in the concords.
    :param synonym_files: Synonym files for the same records.
    :param mesh_rdf_source: The MeSH RDF download record (rule get_mesh_registry's input), for NCBI_MESH's sources.
    :param mesh_xml_sources: The MeSH XML download records, likewise.
    """
    # The MeSH registry's sources are only known from its download records (mesh.mesh_registry_sources()).
    mesh_sources = mesh.mesh_registry_sources(mesh_rdf_source, mesh_xml_sources)
    counts, _ = update_obsolete_ncbitaxon_ids(
        {name: (raw, outfile) for name, (raw, outfile, _) in concords.items()}, taxdump, label_files, synonym_files
    )
    for name, (_, outfile, metadata_yaml) in concords.items():
        metadata = dict(TAXON_CONCORD_METADATA[name])
        if name == "NCBI_MESH":
            metadata["sources"] = mesh_sources + metadata["sources"]
        write_concord_metadata(metadata_yaml, concord_filename=outfile, counts=counts[name], **metadata)


def build_taxon_umls_relationships(mrconso, idfile, outfile):
    """
    Write the raw UMLS taxon concord: taxon CUIs linked to MeSH and NCBI Taxonomy through MRCONSO.

    The NCBITaxon IDs in it are as UMLS has them, including merged and deleted ones; write_taxon_concords()
    turns it into the concord the compendium is built from.

    :param mrconso: MRCONSO.RRF.
    :param idfile: The UMLS taxon IDs file (write_umls_ids()); CUIs not in it are skipped.
    :param outfile: The raw concord file to write.
    """
    # The keys are UMLS source abbreviations (the MRCONSO SAB column): NCBI Taxonomy is "NCBI" in UMLS, not "NCBITaxon".
    other_prefixes = {"MSH": MESH, "NCBI": NCBITAXON}
    umls.build_sets(mrconso, idfile, outfile, other_prefixes)


def build_relationships(outfile, *, mesh_registry):
    """
    Write the raw MeSH -> NCBI Taxonomy concord from the registry numbers that are NCBI Taxon IDs ("txid...").

    The NCBITaxon IDs in it are as MeSH has them, including merged and deleted ones; write_taxon_concords()
    turns it into the concord the compendium is built from.

    The registry is not filtered by the taxon ids/MESH: mesh.write_ids() puts every record with a txid there and
    in no other pipeline's ids/MESH, so the two agree. Rule umls_mesh_ownership checks that they still do
    (umls.mesh_records_owned_by_taxon()) before any compendium is built, and records these MeSH IDs as taxon's,
    so another pipeline's compendium build skips a concord pair that names one (#1240).

    :param outfile: The raw concord file to write.
    :param mesh_registry: Rule get_mesh_registry's TSV.
    """
    regis = mesh.read_mesh_registry(mesh_registry)
    with open(outfile, "w") as outf:
        for meshid, reg in regis:
            # The mesh->ncbi are in mesh as registration numbers that start with a "tx"
            if reg.startswith("txid"):
                ncbi_id = f"{NCBITAXON}:{reg[4:]}"
                outf.write(f"{meshid}\txref\t{ncbi_id}\n")
        # June 7, 2021.  We have previously found that not all mesh/ncbi links are in the mesh.nt
        # but as of today, it appears that they ARE all in there, so we are not hitting eutil any more (thank goodness)
        # left = list(all_mesh_taxa.difference( set([x[0] for x in regis]) ))
        # eutil.lookup(left)


def build_compendia(concordances, metadata_yamls, identifiers, icrdf_filename, mesh_ownership=None):
    """:concordances: a list of files from which to read relationships
    :identifiers: a list of files from which to read identifiers and optional categories
    :mesh_ownership: the umls_mesh_ownership rule's file; concord pairs naming a CUI another pipeline owns are
        skipped (umls.read_cuis_owned_elsewhere). None skips nothing."""
    owned_elsewhere = umls.read_cuis_owned_elsewhere(mesh_ownership, "taxon")
    dicts = {}
    types = {}
    unique_prefixes = unique_prefixes_from_config("taxon_unique_prefixes")
    for ifile in identifiers:
        print("loading", ifile)
        new_identifiers, new_types = read_identifier_file(ifile)
        glom(dicts, new_identifiers, unique_prefixes=unique_prefixes)
        types.update(new_types)
    for infile in concordances:
        print(infile)
        print("loading", infile)
        # Streamed straight into glom(), without holding the file's pairs: see read_concord_pairs().
        glom(
            dicts,
            umls.skip_pairs_owned_elsewhere(read_concord_pairs(infile), owned_elsewhere),
            unique_prefixes=unique_prefixes,
        )
    gene_sets = set([frozenset(x) for x in dicts.values()])
    baretype = ORGANISM_TAXON.split(":")[-1]
    write_compendium(metadata_yamls, gene_sets, f"{baretype}.txt", ORGANISM_TAXON, {}, icrdf_filename=icrdf_filename)
