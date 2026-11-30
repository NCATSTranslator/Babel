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


def write_umls_ids(mrsty, outfile, *, mesh_ownership=None):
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


def pick_named(options, label_matches, name_matches):
    """Return the only option for which label_matches() is true, else the only one for which name_matches() is,
    else None."""
    for matches in (label_matches, name_matches):
        hits = [option for option in options if matches(option)]
        if len(hits) == 1:
            return hits[0]
    return None


def resolve_obsolete_ncbitaxon_ids(concords, merged, deleted, record_labels, record_names, taxon_names):
    """
    Decide what to do with every row in the taxon concords whose NCBITaxon link is obsolete, unknown or in conflict.

    This is the logic behind update_obsolete_ncbitaxon_ids(); see its docstring for why each rule exists. It
    looks at all the concords together, because the taxon cliques are built from all of them: a MeSH
    record can reach a taxon through its UMLS partner, and the other way around.

    A record's names are its own labels and synonyms and those of its partners (the non-NCBITaxon CURIEs it
    shares a concord row with): a MeSH record's entry terms are synonyms of its UMLS CUI. A record is "named
    after" a taxon if its own label is one of the taxon's own names (NCBITAXON_OWN_NAME_CLASSES) or, failing
    that for every competitor, one of its names is (pick_named()).

    Rows are checked in this order:

    1. DROPPED_DELETED: the row's NCBITaxon ID was deleted.
    2. DROPPED_UNKNOWN: the row's NCBITaxon ID, or the ID it was merged into, isn't a current taxon (it is not
       in `taxon_names`).
    3. DROPPED_CURRENT_AMBIGUOUS: rows linking current IDs directly, where a record links to several taxa or
       several records of one prefix link to a taxon. Only the one row named after the other side is kept
       (records first, then taxa); if there isn't exactly one, all of them are dropped.

    A record "reaches" a taxon directly if a row left by these steps links it or one of its partners to
    that taxon. A row with a merged NCBITaxon ID is then checked in this order:

    4. DROPPED_MERGED_ALREADY_LINKED: the record already reaches the current taxon directly, so the
       remapped row adds nothing.
    5. DROPPED_MERGED_CONFLICTS_WITH_DIRECT: the record already reaches a different taxon directly.
    6. DROPPED_MERGED_INTO_BROADER_TAXON: NCBI lists one of the record's names under the current taxon with a
       class in NCBITAXON_PARTIAL_NAME_CLASSES, i.e. the merge made the record part of a broader taxon --
       unless the record's own label is one of the current taxon's own names.
    7. DROPPED_MERGED_SUPERSEDED_BY_DIRECT: a different record with the same prefix as the record or one of
       its partners reaches the current taxon directly, and only one of each prefix can join its clique.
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
        per row changed or dropped, with keys concord, identifier, obsolete, current and decision
        (`obsolete` is empty for a current ID and `current` for an ID with no current replacement).
    """
    decisions = []
    dropped = set()  # (concord name, row index) of the rows not to write

    def decide(key, identifier, obsolete, current, decision):
        decisions.append(
            {
                "concord": key[0],
                "identifier": identifier,
                "obsolete": obsolete,
                "current": current,
                "decision": decision,
            }
        )
        if decision != REMAPPED_MERGED:
            dropped.add(key)

    partners = partner_map(concords)

    def with_partners(identifier):
        return {identifier} | partners[identifier]

    def prefix(curie):
        return curie.split(":")[0]

    def labels_of(curie):
        return record_labels.get(curie, set())

    def names_of(curie):
        return set().union(*(record_names.get(c, set()) for c in with_partners(curie)))

    def name_classes(taxon):
        result = defaultdict(set)
        for taxon_name, classes in taxon_names.get(taxon, {}).items():
            result[taxon_name.strip().casefold()] |= classes
        return result

    def own_names(taxon):
        return {n for n, classes in name_classes(taxon).items() if classes & NCBITAXON_OWN_NAME_CLASSES}

    def named_taxon(record, taxa):
        """The one taxon in `taxa` named after `record` (pick_named()), or None."""
        return pick_named(taxa, lambda t: labels_of(record) & own_names(t), lambda t: names_of(record) & own_names(t))

    def named_record(records, taxon):
        """The one record in `records` named after `taxon` (pick_named()), or None."""
        wanted = own_names(taxon)
        return pick_named(records, lambda r: labels_of(r) & wanted, lambda r: names_of(r) & wanted)

    # 1-2. Deleted and unknown IDs.
    links = {}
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

    # 3. Conflicts between rows linking current IDs: first a record linking to several taxa...
    direct_links = {key: link for key, link in links.items() if link[1] not in merged}
    taxa_of = defaultdict(set)
    for identifier, taxon in direct_links.values():
        taxa_of[identifier].add(taxon)
    kept_taxon = {identifier: named_taxon(identifier, taxa) for identifier, taxa in taxa_of.items() if len(taxa) > 1}
    for key, (identifier, taxon) in list(direct_links.items()):
        if identifier in kept_taxon and kept_taxon[identifier] != taxon:
            decide(key, identifier, "", taxon, DROPPED_CURRENT_AMBIGUOUS)
            del direct_links[key]
    # ...then a taxon linked to several records of one prefix.
    records_of = defaultdict(set)
    for identifier, taxon in direct_links.values():
        records_of[(prefix(identifier), taxon)].add(identifier)
    kept_record = {group: named_record(records, group[1]) for group, records in records_of.items() if len(records) > 1}
    for key, (identifier, taxon) in list(direct_links.items()):
        group = (prefix(identifier), taxon)
        if group in kept_record and kept_record[group] != identifier:
            decide(key, identifier, "", taxon, DROPPED_CURRENT_AMBIGUOUS)
            del direct_links[key]

    # Who reaches each current taxon directly, and which current taxa each record reaches directly.
    direct = defaultdict(set)
    reaches = defaultdict(set)
    for identifier, taxon in direct_links.values():
        for curie in with_partners(identifier):
            direct[taxon].add(curie)
            reaches[curie].add(taxon)

    # 4-7. Merged IDs that can be decided one row at a time.
    candidates = []
    for key, (identifier, obsolete) in links.items():
        if obsolete not in merged:
            continue
        current = merged[obsolete]
        target_names = name_classes(current)
        matched_classes = set().union(*(target_names.get(n, set()) for n in names_of(identifier)))
        if current in reaches[identifier]:
            decision = DROPPED_MERGED_ALREADY_LINKED
        elif reaches[identifier]:
            decision = DROPPED_MERGED_CONFLICTS_WITH_DIRECT
        elif matched_classes & NCBITAXON_PARTIAL_NAME_CLASSES and not labels_of(identifier) & own_names(current):
            decision = DROPPED_MERGED_INTO_BROADER_TAXON
        elif any(prefix(r) == prefix(d) and r != d for r in with_partners(identifier) for d in direct[current]):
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

    Following a merge is not always right either, and resolve_obsolete_ncbitaxon_ids() drops a remapped row
    when:

    - The record already links directly to a different taxon. The direct link is the better evidence, and
      keeping both would make the two taxa compete for the record.
    - NCBI says the current taxon only includes the record: "Crustacea" (NCBITaxon:6657) was merged into
      NCBITaxon:197562 "Pancrustacea", which also contains insects, and Pancrustacea lists "Crustacea" as a
      name it "includes". Following the merge would make UMLS and MeSH "Crustacea" mean Pancrustacea. A
      record whose own label is the current taxon's scientific or equivalent name is followed anyway.
    - Another record of the same prefix links to the current taxon directly. NCBI often merges two species
      names into one taxon while MeSH and UMLS keep a record for each, so a remapped row can point at a
      taxon another record already links to (MESH:C000668355 "Collybia dryophila" -> merged NCBITaxon:71877
      -> NCBITaxon:206318, which MESH:C000672803 "Gymnopus dryophilus" links to directly). Only one of them
      can join that clique, and the direct link is the better evidence. This is checked across both
      concords, since a MeSH record can link to a taxon through its UMLS CUI and vice versa.
    - Several records would reach the current taxon only through merged IDs, or one record would reach
      several taxa. Unless exactly one of them is named after the taxon, we can't tell which is right, so
      none of them are linked to it.

    In each case, leaving both rows in would let concord row order decide which record joins the taxon.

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
    # We need to use extra_prefixes since UMLS is not listed as an identifier prefix at
    # https://biolink.github.io/biolink-model/docs/OrganismTaxon.html
    write_compendium(metadata_yamls, gene_sets, f"{baretype}.txt", ORGANISM_TAXON, {}, icrdf_filename=icrdf_filename)
