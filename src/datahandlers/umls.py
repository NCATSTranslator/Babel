import os
import re
import shutil
from collections import Counter, defaultdict
from types import MappingProxyType
from zipfile import ZipFile

import requests

from src.categories import CHEMICAL_ENTITY, DRUG, MOLECULAR_MIXTURE, ORGANISM_TAXON
from src.datahandlers import mesh
from src.metadata.provenance import write_concord_metadata, write_download_metadata
from src.predicates import HAS_EXACT_SYNONYM
from src.prefixes import DRUGBANK, MEDDRA, MESH, RXCUI, UMLS
from src.util import get_logger, get_repo_root
from src.utils.download import HTTP_TIMEOUT_SECS

logger = get_logger(__name__)


def check_mrconso_line(line):
    """
    This function can be used to filter lines from MRCONSO.RRF with a
    standard set of criteria that we apply across all of Babel:
    1. We only use English terms (this skips terms that don't have any English labels).
    2. We skip obsolete content on the basis of the SUPPRESS flag.

    :param line: A line from MRCONSO.RRF.
    :return: True if the line passes checks and should be tested, false if the line fails checks and should be skipped.
    """

    x = line.strip().split("|")
    lang = x[1]

    # Note that this skips terms that don't have any English labels.
    # Only keep english terms
    if lang != "ENG":
        return False

    # Use the SUPPRESS flag (https://www.ncbi.nlm.nih.gov/books/NBK9685/table/ch03.T.concept_names_and_sources_file_mr/)
    # - O:  All obsolete content, whether they are obsolesced by the source or by NLM. These will include all atoms
    #       having obsolete TTYs, and other atoms becoming obsolete that have not acquired an obsolete TTY (e.g. RxNorm
    #       SCDs no longer associated with current drugs, LNC atoms derived from obsolete LNC concepts).
    # - E:  Non-obsolete content marked suppressible by an editor. These do not have a suppressible SAB/TTY combination.
    # only keep unsuppressed rows
    suppress = x[16]
    if suppress == "O" or suppress == "E":
        return False

    return True


# The MeSH term types build_sets() concords a CUI to: every MeSH descriptor or supplementary record has exactly
# one of these "main heading" atoms per CUI, so they identify *the* descriptor a CUI stands for, unlike the
# entry-term (ET), permuted (PM) and pharmacological-entry (PEP) atoms. read_cui_to_mesh_descriptors() uses
# the same set so that MeSH ownership (below) moves a CUI exactly when build_sets() would drag its descriptor.
MESH_CONCORD_TTYS = frozenset({"MH", "NM", "HT", "QAB"})


# The DrugBank term types build_sets() concords a CUI to: DrugBank IDs are active ingredients, so only an
# ingredient atom identifies *the* DrugBank entry a CUI stands for; a synonym atom (SY, FSY) maps one DrugBank ID
# to several CUIs loosely. read_cui_to_drugbank_ingredients() uses the same set so that DrugBank ownership (below)
# moves a CUI exactly when build_sets() would drag its DrugBank ID.
DRUGBANK_CONCORD_TTYS = frozenset({"IN", "PIN", "MIN"})


def read_cui_to_source_ids(mrconso, sources, prefix=UMLS):
    """Map every CUI to the identifiers build_sets() would concord it to, for several sources in one MRCONSO pass.

    :param mrconso: The file path of MRCONSO.RRF.
    :param sources: MRCONSO ``SAB`` -> ``(CURIE prefix, term types)``; only English, unsuppressed atoms of that
        source with one of those term types count.
    :param prefix: The prefix for the CUIs (defaults to UMLS).
    :return: A dict of ``SAB`` -> {``UMLS:C...`` -> set of CURIEs}.
    """
    found = {sab: defaultdict(set) for sab in sources}
    with open(mrconso) as inf:
        for line in inf:
            x = line.split("|")
            # The SAB/TTY test first: only a few percent of MRCONSO is one of these sources, so
            # check_mrconso_line()'s second split runs on those lines alone.
            source = sources.get(x[11])
            if source is None or x[12] not in source[1] or not check_mrconso_line(line):
                continue
            found[x[11]][f"{prefix}:{x[0]}"].add(f"{source[0]}:{x[13]}")
    return {sab: dict(cui_to_ids) for sab, cui_to_ids in found.items()}


def read_cui_to_mesh_descriptors(mrconso, prefix=UMLS):
    """Map every CUI to the MeSH descriptors it stands for, using the same MRCONSO atoms as build_sets().

    :param mrconso: The file path of MRCONSO.RRF.
    :param prefix: The prefix for the CUIs (defaults to UMLS).
    :return: A dict of ``UMLS:C...`` -> set of ``MESH:D...``/``MESH:C...`` CURIEs. Only English, unsuppressed
        ``SAB=MSH`` atoms with a term type in MESH_CONCORD_TTYS count; a CUI with only entry-term atoms (e.g.
        ``C0000005`` -> ``D012711`` via PEP/ET) is absent, just as build_sets() never concords it.
    """
    return read_cui_to_source_ids(mrconso, {"MSH": (MESH, MESH_CONCORD_TTYS)}, prefix)["MSH"]


def read_cui_to_drugbank_ingredients(mrconso, prefix=UMLS):
    """Map every CUI to the DrugBank IDs it stands for, using the same MRCONSO atoms as build_sets().

    :param mrconso: The file path of MRCONSO.RRF.
    :param prefix: The prefix for the CUIs (defaults to UMLS).
    :return: A dict of ``UMLS:C...`` -> set of ``DRUGBANK:DB...`` CURIEs. Only English, unsuppressed
        ``SAB=DRUGBANK`` atoms with a term type in DRUGBANK_CONCORD_TTYS count.
    """
    return read_cui_to_source_ids(mrconso, {"DRUGBANK": (DRUGBANK, DRUGBANK_CONCORD_TTYS)}, prefix)["DRUGBANK"]


def read_mesh_ids_types(mesh_ids_files):
    """Read one or more ``ids/MESH`` files (``CURIE<tab>biolink:Type``) into a dict of CURIE -> type.

    :param mesh_ids_files: An iterable of ids-file paths.
    :return: A dict mapping each MeSH CURIE to the Biolink type its ids file assigns it (the last file wins if
        a CURIE appears in several).
    :raises ValueError: for a row with no type. mesh.write_ids() always writes one, and an owned CUI takes its
        descriptor's type, so an untyped row means the file did not come from it.
    """
    types = {}
    for mesh_ids_file in mesh_ids_files:
        with open(mesh_ids_file) as inf:
            for line in inf:
                parts = line.rstrip("\n").split("\t")
                if not parts[0]:
                    continue
                if len(parts) < 2 or not parts[1]:
                    raise ValueError(f"{mesh_ids_file}: {parts[0]} has no Biolink type")
                types[parts[0]] = parts[1]
    return types


def read_cui_blocklist(path):
    """Read a CUI blocklist such as input_data/badumls (first token of each non-``#`` line) into a set of bare
    CUIs (``C0000000``), the form write_umls_ids()'s ``blocklist_umls_ids`` takes."""
    with open(path) as inf:
        return {line.split()[0] for line in inf if line.strip() and not line.startswith("#")}


def read_umls_ids(path):
    """Read the CUIs of an ``ids/UMLS`` file into a set of ``UMLS:C...`` CURIEs."""
    with open(path) as inf:
        return {line.split("\t")[0].strip() for line in inf if line.strip()}


def _descriptor_first(mesh_curie):
    """Sort key putting MeSH descriptors (``MESH:D...``) before supplementary concept records (``MESH:C...``)."""
    return (not mesh_curie.startswith(f"{MESH}:D"), mesh_curie)


def compute_mesh_owners(cui_to_mesh, mesh_types_by_pipeline, never_add=None, unownable=frozenset()):
    """Decide, once for every pipeline, which pipeline owns each CUI -- "a CUI follows its MeSH descriptor".

    Each pipeline types CUIs by UMLS semantic type (``write_umls_ids``'s category_map) and MeSH descriptors by
    tree number (``mesh.write_ids``), independently. When the two disagree about a CUI -- say a CUI typed T116
    "Amino Acid, Peptide, or Protein" whose descriptor sits in a chemical D-tree -- the pipeline that claims the
    CUI would concord it to the descriptor (``build_sets``) and drag the other pipeline's descriptor and its
    DrugBank partners into its own clique, so the same identifiers ended up in two compendia
    (https://github.com/NCATSTranslator/Babel/issues/276, #308, #1123). MeSH placement is the tie-breaker: a
    CUI is *owned* by a pipeline when that pipeline is the only one whose ``ids/MESH`` claims any of the CUI's
    descriptors, and that pipeline does not refuse the CUI (``never_add``). apply_mesh_ownership() then adds an
    owned CUI to its owner and drops it from every other MeSH-owning pipeline.

    A CUI with no owner -- its descriptors claimed by nobody, or by two or more pipelines (a descriptor
    cross-listed in two trees, e.g. ``MESH:D013171`` "Spores, Bacterial" in B05 and A11, or one descriptor on
    each side), or by a single pipeline that refuses it, or the CUI is ``unownable`` -- is left wherever its
    semantic types put it. Deciding ownership here, in one place, is what makes "drop" safe: a pipeline only
    drops a CUI that this map hands to an owner that will add it. An earlier version let each pipeline decide
    from its own ``ids/MESH`` and the union of the others', so a CUI whose descriptors two *other* pipelines
    claimed was dropped by the pipeline that selected it and added by neither, and a CUI the owner refused
    (disease's badumls) was dropped and never added; both fell to the leftover compendium, cut off from their
    descriptor's clique.

    :param cui_to_mesh: The output of read_cui_to_mesh_descriptors().
    :param mesh_types_by_pipeline: pipeline -> {MeSH CURIE -> Biolink type}, one entry per pipeline in
        config.yaml's ``umls_mesh_owning_pipelines`` (each the output of read_mesh_ids_types()).
    :param never_add: pipeline -> set of CUIs (``UMLS:C...``) that pipeline must not be given, because its
        ``write_umls_ids`` blocks them (disease's badumls). A CUI whose only claimant refuses it has no owner.
    :param unownable: CUIs (``UMLS:C...``) that a pipeline outside ``umls_mesh_owning_pipelines`` (gene,
        process) selects by semantic type. Those pipelines concord UMLS only to HGNC and GO, never to MeSH, so
        they drag no descriptor; an owner would only *create* a duplicate by adding the CUI, and would move a
        gene concept such as ``UMLS:C1413234`` "CD68 gene" (also given ``MESH:D000097382`` "CD68 Molecule")
        into Protein. An earlier version had gene and process drop such CUIs for the owner to add, which did
        exactly that to 30 CUIs.
    :return: A dict of CUI -> ``(pipeline, descriptor, biolink_type)``: the owner, and the owner's claimed
        descriptor whose type the CUI takes when it is added -- a descriptor before a supplementary concept
        record, since the descriptor is the heading the CUI stands for (``UMLS:C0020388`` "hydroxyproline" has
        both: ``MESH:D006909``, typed Polypeptide, and ``MESH:C000716210``, typed ChemicalEntity), then the first
        in sorted order.
    """
    never_add = never_add or {}
    owners = {}
    for cui, descriptors in cui_to_mesh.items():
        if cui in unownable:
            continue
        claims = {}
        for pipeline, mesh_types in mesh_types_by_pipeline.items():
            claimed = sorted((d for d in descriptors if d in mesh_types), key=_descriptor_first)
            if claimed:
                claims[pipeline] = claimed
        if len(claims) != 1:
            continue
        ((pipeline, claimed),) = claims.items()
        if cui in never_add.get(pipeline, ()):
            continue
        owners[cui] = (pipeline, claimed[0], mesh_types_by_pipeline[pipeline][claimed[0]])
    return owners


def compute_drugbank_owners(
    cui_to_drugbank,
    drugbank_types_by_pipeline,
    cui_to_mesh,
    mesh_types_by_pipeline,
    never_add=None,
    unownable=frozenset(),
):
    """Decide which pipeline owns each CUI that MeSH placement says nothing about -- "a CUI follows its DrugBank
    ingredient".

    The same disagreement compute_mesh_owners() settles for MeSH exists for DrugBank: the chemical pipeline
    claims a DrugBank ID in its ``ids/DRUGBANK``, but selects CUIs by semantic type, and it blocks T116 "Amino
    Acid, Peptide, or Protein" and does not map T121 "Pharmacologic Substance" on its own. So a CUI such as
    ``UMLS:C4279623`` "elamipretide" (T116 + T121, no MeSH descriptor, DrugBank ingredient ``DB11981``) was
    claimed by protein, whose UMLS concord dragged the DrugBank ID into ``Protein.txt`` as well, while the
    chemical clique holding that DrugBank ID never got the CUI. A CUI typed only T121 fell to the leftover
    compendium instead, cut off from the same clique.

    A CUI is owned here when no pipeline's ``ids/MESH`` claims any of its descriptors (MeSH placement wins
    wherever it has anything to say, including when it is undecided between two pipelines), exactly one
    pipeline's ``ids/DRUGBANK`` claims any of its DrugBank ingredients, that pipeline does not refuse the CUI,
    and the CUI is not ``unownable``. Only a DrugBank ID an ids file claims counts: protein keeps the DrugBank
    IDs of structureless biologics (antibodies) that chemicals' ``ids/DRUGBANK`` never lists, and those CUIs
    stay where their semantic types put them.

    :param cui_to_drugbank: The output of read_cui_to_drugbank_ingredients().
    :param drugbank_types_by_pipeline: pipeline -> {DrugBank CURIE -> Biolink type}, one entry per pipeline in
        config.yaml's ``umls_drugbank_owning_pipelines`` (each the output of read_mesh_ids_types()).
    :param cui_to_mesh: The output of read_cui_to_mesh_descriptors().
    :param mesh_types_by_pipeline: As for compute_mesh_owners().
    :param never_add: As for compute_mesh_owners().
    :param unownable: As for compute_mesh_owners().
    :return: A dict of CUI -> ``(pipeline, drugbank_id, biolink_type)``, the shape compute_mesh_owners()
        returns; the DrugBank ID is the first the owner claims, in sorted order.
    """
    never_add = never_add or {}
    owners = {}
    for cui, ingredients in cui_to_drugbank.items():
        if cui in unownable:
            continue
        descriptors = cui_to_mesh.get(cui, ())
        if any(d in mesh_types for mesh_types in mesh_types_by_pipeline.values() for d in descriptors):
            continue
        claims = {}
        for pipeline, drugbank_types in drugbank_types_by_pipeline.items():
            claimed = sorted(d for d in ingredients if d in drugbank_types)
            if claimed:
                claims[pipeline] = claimed
        if len(claims) != 1:
            continue
        ((pipeline, claimed),) = claims.items()
        if cui in never_add.get(pipeline, ()):
            continue
        owners[cui] = (pipeline, claimed[0], drugbank_types_by_pipeline[pipeline][claimed[0]])
    return owners


def mesh_records_owned_by_taxon(mesh_registry, mesh_ids_files_by_pipeline):
    """Return the ownership rows for the MeSH records that mesh.write_ids() gives to mesh.MESH_NCBITAXON_OWNER.

    Those are the records with an NCBI Taxon registry number (#1240). Leaving them out of every other pipeline's
    ``ids/MESH`` is not enough on its own: a concord can still name one -- chemicals' PUBCHEM_MESH matches MeSH
    labels without consulting ``chemicals/ids/MESH`` -- and glom() would then put it in that pipeline's
    compendium as well as taxon's, where the duplicate-leader check cannot see it. As rows of the ownership file,
    they reach read_cuis_owned_elsewhere(), so every other pipeline's compendium build skips a concord pair that
    names one, exactly as it does for a CUI another pipeline owns.

    Each row is keyed by the MeSH ID itself: ``MESH:C000626778 -> (taxon, MESH:C000626778, OrganismTaxon)``.

    :param mesh_registry: rule get_mesh_registry's TSV.
    :param mesh_ids_files_by_pipeline: pipeline -> its ``ids/MESH``, as for write_mesh_ownership().
    :raises ValueError: if another pipeline's ``ids/MESH`` claims one of these records, or the owner's lacks
        one. mesh.write_ids() makes both impossible, so either means an ids file was not written by it (or by an
        older version); building on it would put a MeSH ID in two compendia.
    """
    owner = mesh.MESH_NCBITAXON_OWNER
    with_ncbitaxon = mesh.read_mesh_ids_with_ncbitaxon(mesh_registry)
    problems = []
    for pipeline, path in sorted(mesh_ids_files_by_pipeline.items()):
        claimed = with_ncbitaxon & read_mesh_ids_types([path]).keys()
        if pipeline == owner and claimed != with_ncbitaxon:
            missing = sorted(with_ncbitaxon - claimed)
            problems.append(f"{pipeline}'s {path} lacks {len(missing)} (e.g. {', '.join(missing[:10])})")
        elif pipeline != owner and claimed:
            problems.append(f"{pipeline}'s {path} claims {len(claimed)} (e.g. {', '.join(sorted(claimed)[:10])})")
    if problems:
        raise ValueError(
            f"MeSH records with an NCBI Taxon registry number in {mesh_registry} belong to {owner} alone, but "
            + "; ".join(problems)
            + ". mesh.write_ids() decides this; rerun the *_mesh_ids rules (#1240)."
        )
    return {meshid: (owner, meshid, ORGANISM_TAXON) for meshid in with_ncbitaxon}


def write_mesh_ownership(
    mrconso,
    mesh_ids_files_by_pipeline,
    outfile,
    *,
    blocklist_files_by_pipeline=None,
    non_mesh_umls_ids_files=(),
    drugbank_ids_files_by_pipeline=None,
    mesh_registry=None,
):
    """Write the identifier -> owning pipeline map that every MeSH-owning pipeline reads.

    Its rows are the CUIs compute_mesh_owners() gives an owner, then those compute_drugbank_owners() gives one
    where MeSH placement says nothing, and, given ``mesh_registry``, the MeSH records
    mesh_records_owned_by_taxon() returns. MRCONSO is parsed once here rather than once per pipeline, and every
    pipeline reads the same decision, so no CUI can be dropped by one pipeline and not added by another.

    :param mrconso: The file path of MRCONSO.RRF.
    :param mesh_ids_files_by_pipeline: pipeline -> that pipeline's ``ids/MESH`` file, for every pipeline in
        config.yaml's ``umls_mesh_owning_pipelines``.
    :param outfile: The TSV to write: ``CUI<tab>pipeline<tab>anchor<tab>biolink_type``, sorted by CUI. The
        anchor is the MeSH descriptor or DrugBank ID that decided the owner, and whose type the CUI takes.
    :param blocklist_files_by_pipeline: pipeline -> a CUI blocklist file (read_cui_blocklist()) that pipeline's
        ``write_umls_ids`` applies, i.e. ``{"disease": "input_data/badumls"}``; compute_mesh_owners()'s
        ``never_add``.
    :param non_mesh_umls_ids_files: The ``ids/UMLS`` files of the pipelines that write no ``ids/MESH`` (gene,
        process); their CUIs are compute_mesh_owners()'s ``unownable``.
    :param drugbank_ids_files_by_pipeline: pipeline -> that pipeline's ``ids/DRUGBANK`` file, for every pipeline
        in config.yaml's ``umls_drugbank_owning_pipelines``. None or empty: MeSH ownership alone.
    :param mesh_registry: rule get_mesh_registry's TSV, for mesh_records_owned_by_taxon(). Rule
        umls_mesh_ownership always passes it; None writes CUI rows only.
    :raises ValueError: if a DrugBank-owning pipeline is not also MeSH-owning. Only the MeSH-owning pipelines
        read this file, so such a pipeline would be given CUIs it never adds while the others drop them.
    """
    drugbank_ids_files_by_pipeline = drugbank_ids_files_by_pipeline or {}
    not_mesh_owning = sorted(set(drugbank_ids_files_by_pipeline) - set(mesh_ids_files_by_pipeline))
    if not_mesh_owning:
        raise ValueError(f"DrugBank-owning pipelines {not_mesh_owning} are not MeSH-owning pipelines")
    never_add = {
        pipeline: {f"{UMLS}:{cui}" for cui in read_cui_blocklist(path)}
        for pipeline, path in (blocklist_files_by_pipeline or {}).items()
    }
    unownable = set()
    for path in non_mesh_umls_ids_files:
        unownable |= read_umls_ids(path)
    atoms = read_cui_to_source_ids(
        mrconso, {"MSH": (MESH, MESH_CONCORD_TTYS), "DRUGBANK": (DRUGBANK, DRUGBANK_CONCORD_TTYS)}
    )
    mesh_types = {pipeline: read_mesh_ids_types([path]) for pipeline, path in mesh_ids_files_by_pipeline.items()}
    owners = compute_mesh_owners(atoms["MSH"], mesh_types, never_add, unownable)
    drugbank_owners = compute_drugbank_owners(
        atoms["DRUGBANK"],
        {pipeline: read_mesh_ids_types([path]) for pipeline, path in drugbank_ids_files_by_pipeline.items()},
        atoms["MSH"],
        mesh_types,
        never_add,
        unownable,
    )
    # compute_drugbank_owners() skips every CUI with a claimed descriptor, so the two maps cannot overlap.
    owners.update(drugbank_owners)
    mesh_rows = {}
    if mesh_registry is not None:
        mesh_rows = mesh_records_owned_by_taxon(mesh_registry, mesh_ids_files_by_pipeline)
    rows = owners | mesh_rows
    with open(outfile, "w") as outf:
        for curie in sorted(rows):
            outf.write("\t".join((curie,) + rows[curie]) + "\n")
    counts = defaultdict(int)
    for pipeline, _, _ in owners.values():
        counts[pipeline] += 1
    logger.info(
        f"UMLS ownership: {len(owners)} CUIs have an owning pipeline ({dict(sorted(counts.items()))}), "
        f"{len(drugbank_owners)} of them through a DrugBank ingredient, and {len(mesh_rows)} MeSH records with an "
        "NCBI Taxon registry number are owned by taxon."
    )


def read_mesh_ownership(path):
    """Read a write_mesh_ownership() file back into compute_mesh_owners()'s dict.

    The keys are CUIs and, from mesh_records_owned_by_taxon(), MeSH IDs; apply_mesh_ownership() ignores the
    MeSH rows, and read_cuis_owned_elsewhere() returns both."""
    owners = {}
    with open(path) as inf:
        for line in inf:
            cui, pipeline, descriptor, biolink_type = line.rstrip("\n").split("\t")
            owners[cui] = (pipeline, descriptor, biolink_type)
    return owners


def read_cuis_owned_elsewhere(mesh_ownership, pipeline):
    """The identifiers a write_mesh_ownership() file gives to a pipeline other than ``pipeline``: CUIs and, for
    every pipeline but taxon, the MeSH records with an NCBI Taxon registry number (mesh_records_owned_by_taxon()).

    A MeSH-owning pipeline's compendium build skips every concord pair that names one of these.
    apply_mesh_ownership() takes such a CUI out of the pipeline's ``ids/UMLS``, and so out of every concord
    built from that file, but a concord built from something else still names it -- MONDO, HP and DOID xrefs in
    disease, DrugCentral in chemicals, the downloaded UMLS_UniProtKB mapping in protein -- and glom() would then
    put the CUI into this pipeline's compendium as well as its owner's.

    :param mesh_ownership: The write_mesh_ownership() file, or None (no MeSH ownership: an empty set).
    :param pipeline: This pipeline's entry in ``umls_mesh_owning_pipelines``.
    """
    if mesh_ownership is None:
        return frozenset()
    return frozenset(cui for cui, (owner, _, _) in read_mesh_ownership(mesh_ownership).items() if owner != pipeline)


def names_cui_owned_elsewhere(subject, obj, owned_elsewhere):
    """True if a concord pair names a CUI in ``owned_elsewhere`` (read_cuis_owned_elsewhere()), so must be skipped.

    Every MeSH-owning pipeline's compendium build decides this through here or skip_pairs_owned_elsewhere(), so
    a change to the rule -- counting or logging what it drops, say -- is made once and every pipeline agrees.
    """
    return subject in owned_elsewhere or obj in owned_elsewhere


def skip_pairs_owned_elsewhere(pairs, owned_elsewhere):
    """Yield the ``(subject, object)`` pairs that name no CUI in ``owned_elsewhere``, in order, as they are.

    Lazy, so it can sit between read_concord_pairs() and glom() without holding the file: ``owned_elsewhere``
    is fixed before any concord is read, so filtering while glom() runs is safe.
    """
    for pair in pairs:
        if not names_cui_owned_elsewhere(pair[0], pair[1], owned_elsewhere):
            yield pair


def apply_mesh_ownership(output_lines, mesh_owners, pipeline, blocklist=frozenset()):
    """Make one MeSH-owning pipeline's UMLS ids follow the owners compute_mesh_owners() chose.

    Every CUI this pipeline owns is **added** (typed as its owned descriptor) if the semantic types did not
    already select it, whether they put it elsewhere or nowhere, so the CUI, its descriptor and its DrugBank
    partners stay together. Every CUI another pipeline owns is **dropped** here. A CUI with no owner is left
    as the semantic types decided.

    :param output_lines: The dict of CURIE -> [types] about to be written; mutated in place.
    :param mesh_owners: The output of compute_mesh_owners() or read_mesh_ownership().
    :param pipeline: This pipeline's directory name, an entry of ``umls_mesh_owning_pipelines``. Gene and process
        do not call this: their CUIs have no owner (compute_mesh_owners()'s ``unownable``).
    :param blocklist: CUIs this pipeline must never claim. The ownership map was computed with them in
        ``never_add``, so being handed one means it was built from a different blocklist: raise rather than
        quietly add a CUI the pipeline refuses.
    :return: ``(dropped, added)``: dropped maps each removed CUI to ``(owner, descriptor)``; added maps each new
        CUI to ``(descriptor, type)``.
    """
    refused = sorted(cui for cui in blocklist if mesh_owners.get(cui, (None,))[0] == pipeline)
    if refused:
        raise ValueError(
            f"The MeSH ownership map gives {pipeline} {len(refused)} CUIs it blocks (e.g. {refused[:5]}); it was "
            f"computed without {pipeline}'s blocklist in never_add."
        )
    dropped = {}
    added = {}
    for cui, (owner, descriptor, biolink_type) in mesh_owners.items():
        if cui.startswith(f"{MESH}:"):
            # A MeSH record's own row (mesh_records_owned_by_taxon()): it is in its owner's ids/MESH already, and
            # never in an ids/UMLS.
            continue
        if owner == pipeline:
            if cui not in output_lines:
                output_lines[cui] = [biolink_type]
                added[cui] = (descriptor, biolink_type)
        elif cui in output_lines:
            dropped[cui] = (owner, descriptor)
            del output_lines[cui]
    logger.info(
        f"MeSH ownership for {pipeline}: dropped {len(dropped)} CUIs another pipeline owns "
        f"(e.g. {dict(list(dropped.items())[:5])}) and added {len(added)} CUIs this pipeline owns "
        f"(e.g. {dict(list(added.items())[:5])})."
    )
    return dropped, added


def drop_cuis_without_label(selected, umls_labels):
    """Remove from ``selected`` (a dict keyed by ``UMLS:C...`` CURIE) every CUI with no row in ``umls_labels``.

    pull_umls() writes a label for exactly the CUIs that have at least one atom check_mrconso_line() accepts, so a
    CUI without a label is one whose English atoms are all suppressed (mostly ``SUPPRESS=O``, obsolete) or that has
    no English atom at all. MRSTY still gives such a CUI semantic types, so selecting by semantic type alone
    served it as a clique with no name: in UMLS 2026AA, about 189,000 CUIs had a semantic type but no usable
    atom, and 2026jul22 had about 144,000 of them as unnamed singleton cliques
    (https://github.com/NCATSTranslator/Babel/issues/70). Leftover UMLS already drops these CUIs, so leaving
    them out here keeps the pipelines in line with it.

    The CUI stays out of the ids file only: a concord from another source can still put it in a clique, which
    then takes its name from another member.

    Keeping these CUIs and naming them from their suppressed atoms, so that an outdated name still finds its
    concept in NameRes, is https://github.com/NCATSTranslator/Babel/issues/1503.

    :param selected: The dict of selected CURIEs, changed in place.
    :param umls_labels: The UMLS labels file written by pull_umls().
    """
    labelled = set()
    with open(umls_labels) as inf:
        for line in inf:
            curie = line.split("\t", 1)[0]
            if curie in selected:
                labelled.add(curie)
    unlabelled = [curie for curie in selected if curie not in labelled]
    for curie in unlabelled:
        del selected[curie]
    logger.info(
        "Dropped %d of %d selected UMLS CUIs that have no English, unsuppressed atom (no row in %s).",
        len(unlabelled),
        len(unlabelled) + len(selected),
        umls_labels,
    )


def write_umls_ids(
    mrsty,
    category_map,
    umls_output,
    prefix=UMLS,
    blocklist_umls_ids=None,
    blocklist_umls_semantic_type_tree=None,
    *,
    umls_labels,
    mesh_ownership=None,
    pipeline=None,
):
    """
    Write out UMLS IDs and categories (as per a category map) to a file.

    A CUI is selected by its semantic types in MRSTY, but written only if it has a row in ``umls_labels``
    (see drop_cuis_without_label()).

    :param mrsty: The file path of the MRSTY.RRF file from the UMLS download.
    :param category_map: A dictionary mapping UMLS semantic types to Biolink types.
    :param umls_output: The file path of the output file.
    :param prefix: The prefix to use for the UMLS IDs. Defaults to UMLS.
    :param blocklist_umls_ids: A set of individual UMLS IDs to block. Defaults to None.
    :param blocklist_umls_semantic_type_tree: A set of UMLS semantic type trees to block. Defaults to None.
        Note that we strictly filter out the semantic type trees listed here: if e.g. A1.2.3 is on the blocklist,
        UMLS IDs with a semantic type tree of A1.2.3.4 will be allowed -- only UMLS IDs with a type of A1.2.3 will
        be blocked.
    :param umls_labels: The UMLS labels file pull_umls() writes (``UMLS:C...<tab>label``).
    :param mesh_ownership: The write_mesh_ownership() file. Given (with ``pipeline``), the selected CUIs
        are adjusted by apply_mesh_ownership() -- "a CUI follows its MeSH descriptor" -- after the semantic
        type blocklist, so a CUI the blocklist removed can re-enter through a descriptor this pipeline owns.
        See ``umls_mesh_owning_pipelines`` in config.yaml.
    :param pipeline: This pipeline's directory name under intermediate_directory, as the ownership file names it.
    :return: None.
    """

    if blocklist_umls_ids is None:
        blocklist_umls_ids = set()
    if blocklist_umls_semantic_type_tree is None:
        blocklist_umls_semantic_type_tree = set()
    if mesh_ownership is not None and pipeline is None:
        raise ValueError("mesh_ownership needs the pipeline it is being applied to")

    # Fun fact: MRSTY has duplicate records for entities that have multiple types, e.g.
    #   CUI | TUI | STN | STY | ATUI | CVF
    #   C0000005|T116|A1.4.1.2.1.7|Amino Acid, Peptide, or Protein|AT17648347|256|
    #   C0000005|T121|A1.4.1.1.1|Pharmacologic Substance|AT17575038|256|
    #   C0000005|T130|A1.4.1.1.4|Indicator, Reagent, or Diagnostic Aid|AT17634323|256|
    #   C0000039|T109|A1.4.1.2.1|Organic Chemical|AT45562015|256|
    # (see https://github.com/NCATSTranslator/Babel/issues/200#issuecomment-1789550364 for another example and
    #  https://www.ncbi.nlm.nih.gov/books/NBK9685/table/ch03.Tf/ for column information.)
    #
    # This means that we can't blacklist UMLS types by just skipping those lines: instead, we will need to load
    # the type information on the selected CUI, and later filter out the blacklisted UMLS type trees.

    output_lines = defaultdict(list)
    semantic_type_trees = defaultdict(set)
    tree_names = defaultdict(set)
    with open(mrsty) as inf, open(umls_output, "w") as outf:
        for line in inf:
            x = line.strip().split("|")
            cat = x[2]
            cat_name = x[3]

            # Is this on the UMLS ID blocklist? If so, skip it!
            if x[0] in blocklist_umls_ids:
                continue

            curie = f"{prefix}:{x[0]}"

            tree_names[cat].add(cat_name)
            semantic_type_trees[curie].add(cat)

            # Do we know what Biolink type (i.e. category) to assign this to?
            if cat in category_map:
                output_lines[curie].append(category_map[cat])

        if blocklist_umls_semantic_type_tree:
            # If we need to blacklist by UMLS semantic type trees, delete CURIEs whose semantic type trees overlap
            # with the blocklist.
            selected_curies = list(output_lines.keys())
            for curie in selected_curies:
                if semantic_type_trees[curie] & blocklist_umls_semantic_type_tree:
                    # Note that this only works if the UMLS semantic tree type is exactly identical to the semantic
                    # tree type on the blocklist: so if you try to block "A1.2.3", then UMLS IDs with a semantic tree
                    # type of "A1.2.3.4" will NOT be blocked.

                    # Write out a log message.
                    sty_trees_with_names = ", ".join(
                        map(lambda sty_tree: f"{sty_tree}={tree_names[sty_tree]}", semantic_type_trees[curie])
                    )
                    blocklist_sty_trees_with_names = ", ".join(
                        map(lambda sty_tree: f"{sty_tree}={tree_names[sty_tree]}", blocklist_umls_semantic_type_tree)
                    )
                    logger.info(
                        f"Deleted {curie} from UMLS IDs because its types ({sty_trees_with_names}) overlapped with the blocklist ({blocklist_sty_trees_with_names})."
                    )

                    # Delete this CURIE from the output.
                    del output_lines[curie]

        if mesh_ownership is not None:
            apply_mesh_ownership(
                output_lines,
                read_mesh_ownership(mesh_ownership),
                pipeline,
                blocklist={f"{prefix}:{cui}" for cui in blocklist_umls_ids},
            )

        drop_cuis_without_label(output_lines, umls_labels)

        for curie in output_lines:
            # We only write out the first type we found for this UMLS ID.
            types = output_lines[curie]
            outf.write(f"{curie}\t{types[0]}\n")


def write_rxnorm_ids(
    category_map, bad_categories, infile, outfile, prefix=RXCUI, styfile="RXNSTY.RRF", blacklist=set()
):
    """It's surprising, but not everything in here has an RXCUI.
    Just because there's a row and it has an id in the first column, it doesn't mean pretty much anything.
    It's only ones that have an RXNORM in their row somewhere that count.   They are the ones that show up
    in MRCONSO.RRF.  It's not yet clear if there are relations that go through them though. So first we gotta
    go through RXNCONSO to find the ones that have an RXNORM, then back through STY to get the categories.

    Here is a response from the RXNORM folks about this (slightly reformatted):
    ---
    You are correct that some RXCUIs do not appear in the UMLS MRCONSO file.
    If there isn't a SAB='RXNORM' row in RxNorm for a particular RXCUI, there won't be one in the UMLS MRCONSO file.
    But you can still link RxNorm to the UMLS Metathesaurus in this case.
    Join RXNCONSO and MRCONSO on the the SAB fields (12th column in both RXNCONSO and MRCONSO) and CODE fields (14th column in both).
    So for your example of RXCUI 3, you can link RXNCONSO and MRCONSO on the SNOMEDCT_US code.

    Or you can also look up the RXCUI in the UMLS MRSAT file.
    For example, if you want to look up RXCUI 3, find rows where ATN (9th column) = 'RXCUI' and ATV (11th column) = '3'.

    Note that the UMLS is only updated twice a year, so new content in RxNorm will not appear in the UMLS until it is updated in May and November.

    Many RXCUIs do not have a SAB='RXNORM' row. There are a few reasons why an RXCUI would not have an associated RxNorm normalized name.
    Out of scope – Some information provided by source vocabularies is out of scope for RxNorm. While this information is grouped into concepts and given RXCUIs, RxNorm normalized names are not created for this information.
    Ambiguous – Some information provided by source vocabularies are too vague and for a specific RxNorm normalized name to be assigned.
    Base atom – A Base atom often lacks an RxNorm normalized name because a Base atom contains NDCs representing several different drug products. For more information about Base atoms, see Section 9: Duplicating Source Asserted Atoms (with NDC conflicts) of the RxNorm Technical Documentation.
    See our FAQ for more information: https://www.nlm.nih.gov/research/umls/rxnorm/faq.html
    ---
    Based on this response, I think that there are probably good reasons to leave out the RXCUIs without an RXNORM row.
    From what I can tell, RxNav also leaves these out.  So I'll leave them out for the moment.  If we find that we need
    them later, we can add them back in following the instructions above.

    After gorking around with STY for a while, I've realized that the best way to get the types is from RXNCONSO.
    If there is an IN or PIN TTY, then it's a ChemicalEntity, otherwise a Drug.
    """
    rxnconso = infile  # os.path.join('input_data', 'private', "RXNCONSO.RRF")
    with open(rxnconso) as inf, open(outfile, "w") as outf:
        current_id = None
        current_ttys = set()
        has_rxnorm = False
        for line in inf:
            # THis will remove obsolete and non-english lines
            if not check_mrconso_line(line):
                continue
            x = line.strip().split("|")
            if x[0] in blacklist:
                continue
            if x[0] != current_id:
                if (current_id is not None) and has_rxnorm:
                    if "DF" in current_ttys:
                        # These are dose forms.  Things like "Bottle" and "Tablet". Leads to all sorts of overglomming.
                        # Following is a hard pass.
                        pass
                    elif "IN" in current_ttys or "PIN" in current_ttys:
                        outf.write(f"{prefix}:{current_id}\t{CHEMICAL_ENTITY}\n")
                    elif "MIN" in current_ttys:
                        outf.write(f"{prefix}:{current_id}\t{MOLECULAR_MIXTURE}\n")
                    else:
                        outf.write(f"{prefix}:{current_id}\t{DRUG}\n")
                current_id = x[0]
                current_ttys = set()
                has_rxnorm = False
            if x[11] == "RXNORM":
                has_rxnorm = True
                current_ttys.add(x[12])
        if has_rxnorm:
            if "DF" in current_ttys:
                # These are dose forms.  Things like "Bottle" and "Tablet". Leads to all sorts of overglomming.
                # Following is a hard pass.
                pass
            elif "IN" in current_ttys or "PIN" in current_ttys:
                outf.write(f"{prefix}:{current_id}\t{CHEMICAL_ENTITY}\n")
            elif "MIN" in current_ttys:
                outf.write(f"{prefix}:{current_id}\t{MOLECULAR_MIXTURE}\n")
            else:
                outf.write(f"{prefix}:{current_id}\t{DRUG}\n")


# MRCONSO term types (TTY, column 12) that build_sets() takes from a source, for sources whose other atoms link a CUI
# too loosely to count as equivalence. A source not listed here contributes every (non-suppressed, English) atom.
# - MSH: MESH_CONCORD_TTYS, the one "main" name or heading every MeSH entry has. Taking every MeSH atom led to clear
#   mistakes and logical impossibilities such as cyclical subclasses.
# - DRUGBANK: DrugBank IDs are for active ingredients, so only take the ingredient term types. Otherwise the same
#   DrugBank ID maps loosely to several CUIs.
# OMIM is not restricted yet, though it should be (#1545): its ET atoms are an entry's included titles, other
# conditions the entry covers, which UMLS files under those conditions' own CUIs ("Glioblastoma multiforme", code
# 137800, is under C1621958, not under "Glioma susceptibility 1"'s C2750850). Its alternative titles are ETAL atoms.
# Read-only (a mappingproxy of frozensets) because build_sets() uses it as its default: a caller that changed it in
# place would change every later build_sets() call in the process. Build a variant with {**DEFAULT_ACCEPTABLE_TTYS, ...}.
DEFAULT_ACCEPTABLE_TTYS = MappingProxyType(
    {
        "MSH": MESH_CONCORD_TTYS,
        "DRUGBANK": DRUGBANK_CONCORD_TTYS,
    }
)

# GO's preferred term (PT), plus MTH_PT where NLM has altered the preferred name. UMLS keeps GO synonym atoms (SY,
# ET, ...) with the GO code of the term they came from, but often places them in different CUIs (e.g. "activation
# of X" for "positive regulation of X"). Taking all of them maps one GO term to several CUIs, and the downstream
# overused-xref filter then drops every pair for that GO term. pull_umls() uses the same set to decide which GO
# term a CUI's GO atoms belong to.
#
# Only the process/activity concord restricts GO to these (see build_process_umls_relationships()). In anatomy
# (cellular component), CUIs also link to MESH, SNOMEDCT, NCIT and FMA, and the extra GO mappings this produces
# join existing cliques that have not been reviewed yet; see docs/sources/UMLS/GO.md.
#
# Considered and rejected: falling back to a GO term's SY/ET atoms when none of its PT/MTH_PT atoms is in an
# in-scope CUI. Against the 2026jul22 build that restores only 61 process joins: about a dozen close synonyms, but
# mostly narrow entry terms ("inhibition of X" for "negative regulation of X") and some plainly wrong ones ("growth
# cone collapse" for GO:0070571 "negative regulation of neuron projection regeneration"), which a rule by term type
# can't tell apart. docs/sources/UMLS/GO.md has the numbers, GO/fallback_joins.tsv the full list.
GO_PREFERRED_TTYS = frozenset({"PT", "MTH_PT"})


# I've made this more complicated than it ought to be for 2 reasons:
# One is to keep from having to pass through the umls file more than once, but that's a bad reason
# The second is because I want to use the UMLS as a source for some terminologies (SNOMED) even if there's another
#  way.  I'm going to modify this to do one thing at a time, and if it takes a little longer, then so be it.
def build_sets(
    mrconso,
    umls_input,
    umls_output,
    other_prefixes,
    bad_mappings=None,
    acceptable_identifiers=None,
    cui_prefix=UMLS,
    provenance_metadata_yaml=None,
    acceptable_ttys=None,
):
    """Given a list of umls identifiers we want to generate all the concordances
    between UMLS and that other entity.

    :param other_prefixes: maps an MRCONSO source abbreviation (SAB, e.g. "MSH") to the Babel prefix to write.
    :param bad_mappings: optional dict of UMLS CURIE -> set of other CURIEs never to pair it with.
    :param acceptable_identifiers: optional dict of prefix -> set of CURIEs; a prefix listed here only pairs with
        those CURIEs.
    :param acceptable_ttys: dict of source abbreviation -> set of MRCONSO term types to take from that source;
        sources not listed contribute every atom. Defaults to DEFAULT_ACCEPTABLE_TTYS. To restrict GO as well, pass
        ``{**DEFAULT_ACCEPTABLE_TTYS, "GO": GO_PREFERRED_TTYS}``.
    """
    if bad_mappings is None:
        bad_mappings = {}
    if acceptable_identifiers is None:
        acceptable_identifiers = {}
    if acceptable_ttys is None:
        acceptable_ttys = DEFAULT_ACCEPTABLE_TTYS
    umls_ids = set()
    with open(umls_input) as inf:
        for line in inf:
            # Not Text.curie_suffix(): this raises on a row whose first column isn't a CURIE, which that would let
            # through.
            u = line.strip().split("\t")[0].split(":")[1]
            umls_ids.add(u)
    lookfor = set(other_prefixes.keys())
    pairs = set()
    # test_cui = 'C0026827'
    with open(mrconso) as inf, open(umls_output, "w") as concordfile:
        for line in inf:
            if not check_mrconso_line(line):
                continue

            x = line.strip().split("|")
            cui = x[0]
            if cui not in umls_ids:
                continue

            # only keep sources we're looking for
            source = x[11]
            if source not in lookfor:
                continue
            tty = x[12]
            if (source in acceptable_ttys) and (tty not in acceptable_ttys[source]):
                continue
            # For some dippy reason, in the id column they say "HGNC:76"
            pref = other_prefixes[source]
            if ":" in x[13]:
                other_id = f"{pref}:{x[13].split(':')[-1]}"
            else:
                other_id = f"{pref}:{x[13]}"
            # I don't know why this is in here, but it is not an identifier equivalent to anything
            if other_id == "NCIT:TCGA":
                continue
            tup = (f"{cui_prefix}:{cui}", other_id)
            # Don't include bad mappings or bad ids
            if tup[1] in bad_mappings.get(tup[0], ()):
                continue
            if (pref in acceptable_identifiers) and (tup[1] not in acceptable_identifiers[pref]):
                continue
            if tup not in pairs:
                concordfile.write(f"{tup[0]}\teq\t{tup[1]}\n")
                pairs.add(tup)

    # Write provenance for this build_sets() call. Only term-type restrictions that differ from DEFAULT_ACCEPTABLE_TTYS
    # are named, so a pipeline using the defaults keeps the same description from build to build.
    if provenance_metadata_yaml is not None:
        description = (
            f"umls.build_sets() using UMLS MRCONSO with prefixes: {other_prefixes} with cui_prefix set to {cui_prefix}"
        )
        tty_overrides = {
            k: sorted(v) for k, v in acceptable_ttys.items() if DEFAULT_ACCEPTABLE_TTYS.get(k) != frozenset(v)
        }
        dropped_defaults = sorted(DEFAULT_ACCEPTABLE_TTYS.keys() - acceptable_ttys.keys())
        if tty_overrides:
            description += f", taking only these term types from these sources: {tty_overrides}"
        if dropped_defaults:
            description += f", taking every term type from these sources: {dropped_defaults}"
        write_concord_metadata(
            provenance_metadata_yaml,
            name="umls.build_sets()",
            sources=[{"type": "UMLS", "name": "MRCONSO"}],
            description=description,
            concord_filename=umls_output,
        )


# The MRCONSO sources (SAB -> Babel prefix) whose codes follow their CUI wherever Babel puts it (#1169). A code of
# one of these sources joins the clique its CUI ends up in, even when no pipeline claimed the CUI by semantic type:
# the disease pipeline adds it to the disease clique holding the CUI (diseasephenotype.attach_followers), and leftover
# UMLS adds it to the CUI's own clique (leftover_umls.write_leftover_umls). Neither step ever merges two cliques.
#
# Only MedDRA is here because it is safe to follow this way: in UMLS 2026AA, none of MedDRA's 83,476 English,
# unsuppressed codes is on more than one CUI, so a code can never pull two cliques together. 1,835 SNOMEDCT_US codes
# are on two or more CUIs, so adding SNOMED CT would need a rule for those first. read_follower_codes() skips any
# code that ends up on two CUIs, should a later UMLS release add one.
#
# Leftover UMLS lists these prefixes in its extra_prefixes, since Biolink registers MEDDRA for none of the types its
# MedDRA-bearing CUIs are given, mostly biolink:Phenomenon and biolink:Procedure (#1510) and biolink:ClinicalFinding
# (#1419).
FOLLOWER_SOURCES = MappingProxyType({"MDR": MEDDRA})


def read_follower_codes(mrconso, sources=FOLLOWER_SOURCES, prefix=UMLS):
    """Map each code of ``sources`` (an SAB -> Babel prefix mapping) to the one CUI MRCONSO puts it on.

    Reads the same rows as build_sets() (check_mrconso_line(): English and unsuppressed). A code MRCONSO puts on two
    or more CUIs is left out, and logged, because following one of its CUIs would be a guess and following both would
    merge their cliques.

    :returns: ``{code CURIE: CUI CURIE}``, e.g. ``{"MEDDRA:10013709": "UMLS:C0852908"}``
    """
    cuis_by_code = defaultdict(set)
    with open(mrconso) as inf:
        for line in inf:
            if not check_mrconso_line(line):
                continue
            x = line.strip().split("|")
            if x[11] in sources:
                cuis_by_code[f"{sources[x[11]]}:{x[13]}"].add(f"{prefix}:{x[0]}")
    ambiguous = sorted(code for code, cuis in cuis_by_code.items() if len(cuis) > 1)
    if ambiguous:
        logger.warning(
            "read_follower_codes(): %d codes are on more than one CUI and follow none of them, e.g. %s",
            len(ambiguous),
            ambiguous[:10],
        )
    return {code: next(iter(cuis)) for code, cuis in cuis_by_code.items() if len(cuis) == 1}


def read_hpo_preferred_cuis(mrconso, prefix=UMLS):
    """Map each HP term to the one CUI MRCONSO files its preferred term (HPO ``PT`` atom) under.

    Only the PT atom: UMLS files an HP term's synonyms and entry terms under whatever concept they mean, often another
    one, so they would tie one HP term to several CUIs (PR #1446 proposes the same rule for the CUIs a pipeline claims).
    Every HP term has one PT atom, but a CUI can hold the PT atoms of two HP terms (15 in UMLS 2026AA, such as C0029883
    "Otitis media with effusion" and "Glue ear"); such a CUI is left out, and logged, since following one of its HP
    terms would be a guess and following both would merge their cliques. So is an HP term whose PT atom is on two
    CUIs, should a later release file one so.

    :returns: ``{HP CURIE: CUI CURIE}``, e.g. ``{"HP:0002527": "UMLS:C0085639"}``
    """
    cuis_by_term = defaultdict(set)
    terms_by_cui = defaultdict(set)
    with open(mrconso) as inf:
        for line in inf:
            if not check_mrconso_line(line):
                continue
            x = line.strip().split("|")
            if x[11] == "HPO" and x[12] == "PT":
                cuis_by_term[x[13]].add(f"{prefix}:{x[0]}")
                terms_by_cui[f"{prefix}:{x[0]}"].add(x[13])
    ambiguous_cuis = sorted(cui for cui, terms in terms_by_cui.items() if len(terms) > 1)
    ambiguous_terms = sorted(term for term, cuis in cuis_by_term.items() if len(cuis) > 1)
    if ambiguous_cuis or ambiguous_terms:
        logger.warning(
            "read_hpo_preferred_cuis(): left out %d CUIs holding more than one HP term's PT atom (e.g. %s) and %d HP "
            "terms whose PT atom is on more than one CUI (e.g. %s)",
            len(ambiguous_cuis),
            ambiguous_cuis[:10],
            len(ambiguous_terms),
            ambiguous_terms[:10],
        )
    return {
        term: next(iter(cuis))
        for term, cuis in cuis_by_term.items()
        if len(cuis) == 1 and len(terms_by_cui[next(iter(cuis))]) == 1
    }


def read_cuis_with_only_semantic_types(mrsty, tuis, prefix=UMLS):
    """Return the CUIs (as ``UMLS:`` CURIEs) whose every semantic type in MRSTY is one of ``tuis`` (e.g. ``{"T033"}``)."""
    types_by_cui = defaultdict(set)
    with open(mrsty) as inf:
        for line in inf:
            x = line.split("|")
            types_by_cui[x[0]].add(x[1])
    return {f"{prefix}:{cui}" for cui, types in types_by_cui.items() if types <= set(tuis)}


def write_follower_concord(mrconso, claimed_umls_ids_file, outfile, provenance_metadata_yaml=None, cuis_to_attach=None):
    """Write the rows that attach_followers() (src/createcompendia/diseasephenotype.py) uses to place identifiers in
    the cliques a pipeline built from its other concords, without merging any.

    Two blocks, in this order:

    1. ``<anchor> eq UMLS:<cui>`` for each ``{anchor: CUI}`` of ``cuis_to_attach``: a CUI the pipeline doesn't claim,
       to be added to its anchor's clique (an HP term's, for the disease pipeline; #1493).
    2. ``UMLS:<cui> eq <code>`` for each FOLLOWER_SOURCES code whose CUI is *not* in ``claimed_umls_ids_file``.
       build_sets() already concords the codes of the CUIs a pipeline claims; these follow the rest into whichever
       clique their CUI reaches (#1169).

    The order is load-bearing: attach_followers() applies rows in file order and skips one whose anchor is in no
    clique yet, so a CUI must be placed by block 1 before its codes can follow it in block 2. Each block is sorted, so
    the file is the same from run to run.
    """
    claimed = read_umls_ids(claimed_umls_ids_file)
    cui_rows = sorted((cuis_to_attach or {}).items())
    code_rows = sorted((cui, code) for code, cui in read_follower_codes(mrconso).items() if cui not in claimed)
    with open(outfile, "w") as outf:
        for anchor, follower in [*cui_rows, *code_rows]:
            outf.write(f"{anchor}\teq\t{follower}\n")
    logger.info(
        "write_follower_concord(): wrote %d CUI rows and %d code rows to %s", len(cui_rows), len(code_rows), outfile
    )
    if provenance_metadata_yaml is not None:
        write_concord_metadata(
            provenance_metadata_yaml,
            name="umls.write_follower_concord()",
            sources=[{"type": "UMLS", "name": "MRCONSO"}],
            description=f"{len(cui_rows)} CUIs not in {claimed_umls_ids_file} paired with the identifier whose clique "
            f"they join, then MRCONSO codes from {dict(FOLLOWER_SOURCES)} on CUIs not in that file, each code on "
            "exactly one CUI; attached to their anchor's clique in that order, never used to merge cliques",
            concord_filename=outfile,
        )


def read_umls_priority():
    # Resolved from the repo root, not the working directory, so pull_umls() works (and is testable) from anywhere.
    mrp = get_repo_root() / "input_data" / "umls_precedence.txt"
    pris = []
    with open(mrp) as inf:
        _header = inf.readline()
        for line in inf:
            x = line.strip().split()
            if x[2] == "No":
                pris.append((x[0], x[1], "N"))
            elif x[2] == "Yes":
                pris.append((x[0], x[1], "Y"))
            else:
                pass
    prid = {x: i for i, x in enumerate(pris)}
    return prid


def download_umls(umls_version, umls_subset, download_dir):
    """
    Download the latest UMLS into the specified download directory. In addition to downloading
    and unzipping UMLS, this will move the files we use into the main directory.

    :param umls_version: The version of UMLS to download (e.g. `2023AA`).
    :param umls_subset: The subset of UMLS to download (e.g. `full`, `level-0`).
    :param download_dir: The directory to download UMLS to (e.g. `babel_downloads/UMLS`)
    """
    umls_api_key = os.environ.get("UMLS_API_KEY")
    if not umls_api_key:
        raise RuntimeError(
            "The environment variable UMLS_API_KEY needs to be set to a valid UMLS API key.\nSee instructions at https://documentation.uts.nlm.nih.gov/rest/authentication.html"
        )

    # Check umls_subset.
    if umls_subset not in ["full", "level-0"]:
        raise ValueError(f"The umls_subset parameter must be one of 'full' or 'level-0', but got: {umls_subset}.")

    # Download umls-{umls_version}-metathesaurus-full.zip
    # As described at https://documentation.uts.nlm.nih.gov/automating-downloads.html
    umls_url = "https://uts-ws.nlm.nih.gov/download"
    filename = f"umls-{umls_version}-metathesaurus-{umls_subset}.zip"
    umls_full_url = f"https://download.nlm.nih.gov/umls/kss/{umls_version}/{filename}"
    req = requests.get(
        umls_url,
        {"url": umls_full_url, "apiKey": umls_api_key},
        stream=True,
        timeout=HTTP_TIMEOUT_SECS,
    )
    if not req.ok:
        raise RuntimeError(f"Unable to download UMLS from {umls_full_url}: {req}")

    # Write file to {download_dir}/umls-{umls_version}-metathesaurus-full.zip
    logger.info("Downloading %s to %s", filename, download_dir)
    os.makedirs(download_dir, exist_ok=True)
    umls_download_zip = os.path.join(download_dir, filename)
    with open(umls_download_zip, "wb") as fd:
        for chunk in req.iter_content(chunk_size=128):
            fd.write(chunk)

    # Unzip file.
    logger.info("Uncompressing %s", umls_download_zip)
    with ZipFile(umls_download_zip, "r") as zipObj:
        zipObj.extractall(download_dir)

    # Move files we use to the main download directory.
    # - MRCONSO.RRF
    shutil.copy2(os.path.join(download_dir, umls_version, "META", "MRCONSO.RRF"), download_dir)
    # - MRSTY.RRF
    shutil.copy2(os.path.join(download_dir, umls_version, "META", "MRSTY.RRF"), download_dir)
    # - MRREL.RRF
    shutil.copy2(os.path.join(download_dir, umls_version, "META", "MRREL.RRF"), download_dir)

    # Create a metadata.yaml file for UMLS.
    metadata_yaml = os.path.join(download_dir, "UMLS.metadata.yaml")
    write_download_metadata(
        metadata_yaml,
        name="UMLS Metathesaurus",
        url=umls_full_url,
        description=f"UMLS Metathesaurus {umls_version} ({umls_subset} subset), downloaded via the UTS download API.",
        sources=[
            {
                "name": "UMLS Metathesaurus MRCONSO.RRF, MRSTY.RRF and MRREL.RRF",
                "version": umls_version,
                "subset": umls_subset,
                "url": umls_full_url,
            }
        ],
    )


def download_rxnorm(rxnorm_version, download_dir):
    """
    Download the specified RxNorm version into the specified download directory. In addition to
    downloading and unzipping RxNorm, this will move the files we use into the main directory.

    :param rxnorm_version: The version of RxNorm to download (e.g. `07032023`).
        Look for the latest download at https://www.nlm.nih.gov/research/umls/rxnorm/docs/rxnormfiles.html
    :param download_dir: The directory to download UMLS to (e.g. `babel_downloads/RxNORM`)
    """
    umls_api_key = os.environ.get("UMLS_API_KEY")
    if not umls_api_key:
        raise RuntimeError(
            "The environment variable UMLS_API_KEY needs to be set to a valid UMLS API key.\nSee instructions at https://documentation.uts.nlm.nih.gov/rest/authentication.html"
        )

    # Download RxNorm_full_{rxnorm_version}.zip
    # As described at https://documentation.uts.nlm.nih.gov/automating-downloads.html
    rxnorm_url = "https://uts-ws.nlm.nih.gov/download"
    req = requests.get(
        rxnorm_url,
        {
            "url": f"https://download.nlm.nih.gov/umls/kss/rxnorm/RxNorm_full_{rxnorm_version}.zip",
            "apiKey": umls_api_key,
        },
        stream=True,
        timeout=HTTP_TIMEOUT_SECS,
    )
    if not req.ok:
        raise RuntimeError(f"Unable to download RxNorm from {rxnorm_url}: {req}")

    # Write file to {download_dir}/RxNorm_full_{rxnorm_version}.zip
    logger.info("Downloading RxNorm_full_%s.zip to %s", rxnorm_version, download_dir)
    os.makedirs(download_dir, exist_ok=True)
    rxnorm_download_zip = os.path.join(download_dir, f"RxNorm_full_{rxnorm_version}.zip")
    with open(rxnorm_download_zip, "wb") as fd:
        for chunk in req.iter_content(chunk_size=128):
            fd.write(chunk)

    # Unzip file.
    logger.info("Uncompressing %s", rxnorm_download_zip)
    with ZipFile(rxnorm_download_zip, "r") as zipObj:
        zipObj.extractall(download_dir)

    # Move files we use to the main download directory.
    # - RXNCONSO.RRF
    shutil.copy2(os.path.join(download_dir, "rrf", "RXNCONSO.RRF"), download_dir)
    # - RXNREL.RRF
    shutil.copy2(os.path.join(download_dir, "rrf", "RXNREL.RRF"), download_dir)


def is_other_go_term_atom(go_code, own_go_codes):
    """Return True for a GO atom that UMLS attributes to a different GO term than the CUI's own, which pull_umls()
    leaves out of the CUI's synonyms.

    UMLS often files another GO term's entry terms under a CUI: C1152464 "cardiolipin synthase activity"
    (GO:0008808) carries ET "cardiolipin synthase" from GO:0043337. As synonyms, they would name the wrong clique.
    A CUI's own GO terms are the codes of its GO_PREFERRED_TTYS atoms; a CUI with none keeps all its GO atoms, since
    those are its own names.

    This assumes the CUI joins a GO term it holds a preferred-term atom for. The process concord makes that so
    (build_process_umls_relationships() takes GO_PREFERRED_TTYS atoms only), but anatomy's still takes every GO atom
    (#1137), so an anatomy CUI could join a GO term through an entry term alone; it would then lose that term's names
    and keep its preferred term's. Against the 2026jul22 build no CUI does; the report script
    docs/sources/UMLS/GO/scripts/go_atoms_report.py lists any under "CUIs in a GO clique with none of their GO
    preferred terms". Rerun it before switching anatomy over.

    Considered and rejected: dropping every GO atom, on the grounds that GO's own synonyms reach the clique from
    UberGraph. That only holds for CUIs that end up in a GO clique; against the 2026jul22 build it removed ~40,000
    strings from CUIs that never do (leftover CUIs, CUIs whose GO term is obsolete), to remove ~200 wrong-term
    strings. See docs/sources/UMLS/GO.md.

    Labels need no such check: input_data/umls_precedence.txt ranks GO's PT above every other GO term type, so a CUI
    with a GO preferred term never takes its label from one of these atoms.

    :param go_code: the atom's GO code, or "" for an atom from another source.
    :param own_go_codes: the GO codes of the CUI's GO_PREFERRED_TTYS atoms (may be empty).
    """
    return bool(go_code and own_go_codes and go_code not in own_go_codes)


def pull_umls(mrconso, umls_labels, umls_synonyms, snomed_labels, snomed_synonyms):
    """Run through MRCONSO.RRF writing label and synonym files for UMLS and SNOMEDCT to the given paths."""
    rows = defaultdict(list)
    # CUI -> GO codes of its GO preferred-term atoms; see is_other_go_term_atom().
    go_preferred_codes = defaultdict(set)
    priority = read_umls_priority()
    # (SAB, TTY, SUPPRESS) keys missing from umls_precedence.txt -> number of atoms that defaulted to 1000000.
    missing_priority = Counter()
    with open(mrconso) as inf, open(snomed_labels, "w") as snolabels, open(snomed_synonyms, "w") as snosyns:
        for line in inf:
            if not check_mrconso_line(line):
                continue

            x = line.strip().split("|")
            cui = x[0]
            _lang = x[1]
            suppress = x[16]
            source = x[11]
            termtype = x[12]
            term = x[14]
            # While we're here, if this thing is snomed, lets get it
            if source == "SNOMEDCT_US":
                snomed_id = f"SNOMEDCT:{x[15]}"
                if termtype == "PT":
                    snolabels.write(f"{snomed_id}\t{term}\n")
                snosyns.write(f"{snomed_id}\t{HAS_EXACT_SYNONYM}\t{term}\n")
            # UMLS is a collection of sources. They pick one of the names from these sources for a concept,
            # and that's based on a priority that they define. Here we get the priority for terms so we
            # can get the right one for the label
            pkey = (source, termtype, suppress)
            try:
                pri = priority[pkey]
            except KeyError:
                # Counted and logged once per key after the loop: an unranked source can have millions of atoms.
                missing_priority[pkey] += 1
                pri = 1000000
            go_code = x[13] if source == "GO" else ""
            if go_code and termtype in GO_PREFERRED_TTYS:
                go_preferred_codes[cui].add(go_code)
            rows[cui].append((pri, term, go_code))
    for pkey, count in sorted(missing_priority.items()):
        logger.warning("Priority not found for key %s (%d atoms). Defaulting to high priority (1000000).", pkey, count)
    re_numerical = re.compile(r"^\s*[+-]*[\d\.]+\s*$")
    with open(umls_labels, "w") as labels, open(umls_synonyms, "w") as synonyms:
        for cui, crows in rows.items():
            crows.sort()
            labels.write(f"{UMLS}:{cui}\t{crows[0][1]}\n")
            own_go_codes = go_preferred_codes.get(cui)
            syns = set(term for _, term, go_code in crows if not is_other_go_term_atom(go_code, own_go_codes))
            # Sorted so that the synonyms file is the same from one run to the next (set order varies with hashing).
            for s in sorted(syns):
                # Skip any synonyms that are purely numerical, since those are unlikely to be useful.
                if re_numerical.fullmatch(s):
                    logger.debug("Found numerical synonym %r in UMLS, skipping", s)
                    continue
                synonyms.write(f"{UMLS}:{cui}\t{HAS_EXACT_SYNONYM}\t{s}\n")
