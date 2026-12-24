from collections import Counter, defaultdict

import src.datahandlers.ec as ec
import src.datahandlers.obo as obo
import src.datahandlers.reactome as reactome
import src.datahandlers.rhea as rhea
import src.datahandlers.umls as umls
from src.babel_utils import get_prefixes, remove_overused_xrefs, unique_prefixes_from_config
from src.categories import BIOLOGICAL_PROCESS, MOLECULAR_ACTIVITY, PATHWAY
from src.metadata.provenance import write_concord_metadata
from src.model.cliques import glom_from_files
from src.model.compendia import write_typed_compendia
from src.prefixes import GO, REACT, TCDB
from src.ubergraph import build_sets
from src.util import get_logger
from src.utils.extra_prefixes import extra_prefixes_from_config

logger = get_logger(__name__)


def write_obo_ids(irisandtypes, outfile, exclude=()):
    order = [PATHWAY, BIOLOGICAL_PROCESS, MOLECULAR_ACTIVITY]
    obo.write_obo_ids(irisandtypes, outfile, order, exclude=exclude)


def write_go_ids(outfile):
    # Disease
    pathway_id = "GO:0007165"
    process_id = "GO:0008150"
    activity_id = "GO:0003674"
    gos = [(pathway_id, PATHWAY), (process_id, BIOLOGICAL_PROCESS), (activity_id, MOLECULAR_ACTIVITY)]
    write_obo_ids(gos, outfile)


def write_react_ids(infile, outfile):
    reactome.write_ids(infile, outfile)


def write_ec_ids(infile, outfile):
    ec.make_ids(infile, outfile)


def write_umls_ids(mrsty, outfile, *, umls_labels):
    """Select the UMLS CUIs the process pipeline claims by semantic type.

    The umls_mesh_ownership rule reads this file: no MeSH-owning pipeline may take a CUI selected here
    (umls.compute_mesh_owners()'s ``unownable``).
    """
    umlsmap = {
        "B2.2.1.1.4": MOLECULAR_ACTIVITY,  # Molecular Function
        "B2.2.1.1": BIOLOGICAL_PROCESS,  # Physiologic Function
        "B2.2.1.1.1": BIOLOGICAL_PROCESS,  # Organism Function
        "B2.2.1.1.2": BIOLOGICAL_PROCESS,  # Organ or Tissue Function
        "B2.2.1.1.3": BIOLOGICAL_PROCESS,  #  Cell Function
        "B2.2.1.1.4.1": BIOLOGICAL_PROCESS,  # Genetic Function
    }
    umls.write_umls_ids(mrsty, umlsmap, outfile, umls_labels=umls_labels)


def build_process_umls_relationships(mrconso, idfile, outfile, metadata_yaml):
    umls.build_sets(
        mrconso,
        idfile,
        outfile,
        {"GO": GO},
        provenance_metadata_yaml=metadata_yaml,
        acceptable_ttys={**umls.DEFAULT_ACCEPTABLE_TTYS, "GO": umls.GO_PREFERRED_TTYS},
    )


# Renames norm() applies to GO's hasDbXref targets, keyed on GO's own spelling upper-cased, as norm() matches it:
# GO writes "Reactome:R-HSA-109581" and "TC:3.A.3". No key may be a prefix the Biolink Model registers for Pathway,
# BiologicalProcess or MolecularActivity unless it renames to itself, since renaming away from a registered prefix
# drops identifiers the model would ship; tests/createcompendia/test_processactivitypathway.py checks this against the
# configured Biolink version.
GO_XREF_PREFIX_RENAMES = {"REACTOME": REACT, "TC": TCDB}

# GO's hasDbXref targets that are never equivalences, and are not written to the concord. GO links a term to the
# Wikipedia article about it ("Wikipedia:Apoptosis" on GO:0006915 "apoptotic process"): an article title is neither a
# process nor a WikiPathways identifier, which is why it is dropped here rather than renamed. Dropping the rows also
# lets the overuse filter keep the term's other xref, such as its Reactome pathway: docs/sources/GO/xref-renames/.
# Upper-case, as build_sets() requires.
GO_XREF_IGNORE_PREFIXES = ["WIKIPEDIA"]


def build_process_obo_relationships(outdir, metadata_yaml):
    with open(f"{outdir}/{GO}", "w") as outfile:
        for root in (f"{GO}:0007165", f"{GO}:0008150", f"{GO}:0003674"):
            build_sets(
                root,
                {GO: outfile},
                set_type="xref",
                ignore_list=GO_XREF_IGNORE_PREFIXES,
                other_prefixes=GO_XREF_PREFIX_RENAMES,
            )

    write_concord_metadata(
        metadata_yaml,
        name="build_process_obo_relationships()",
        description=f"Extract GO-GO relationships from UberGraph with get_subclasses_and_xrefs() from {GO}:0007165, {GO}:0008150 and {GO}:0003674, "
        f"with other_prefixes {GO_XREF_PREFIX_RENAMES}, ignoring target prefixes {GO_XREF_IGNORE_PREFIXES}",
        sources=[
            {
                "type": "UberGraph",
                "name": "GO-GO relationships from UberGraph",
            }
        ],
        concord_filename=f"{outdir}/{GO}",
    )


def build_process_rhea_relationships(infile, outfile, metadata_yaml):
    rhea.make_concord(infile, outfile, metadata_yaml)


# Concord pairs that cause problems and are dropped before glom, each a frozenset of the two CURIEs so either order
# matches. A set *of* frozensets: set(frozenset([...])) would be a set of the two CURIE strings, which no pair matches.
#
# GO:0034227/EC:2.8.1.4 is a guard, not a live fix. In 2021 GO xref'd GO:0034227 "tRNA thio-modification", a
# biological process, to EC:2.8.1.4; EC is not a valid prefix for a process, so the merge lost the EC term (and its
# RHEA reaction) on output. GO has since moved that xref: in 2026jul22 no process concord names the pair (GO's concord
# takes EC:2.8.1.4 from GO:0140741, RHEA's from RHEA:24176, and GO:0034227 appears only in the UMLS concord), and
# EC:2.8.1.4 normalizes with RHEA:24176. The entry stays so the merge can't return if GO restores the xref (#1136).
# Before adding a pair, find it in a current build's intermediate/process/concords/: an entry for a pair no concord
# writes changes nothing.
#
# The rest are GO xrefs to something broader, narrower or other than the GO term, such as "HIV Infection" on "viral
# process". GO's Reactome xrefs mirror the GO annotation Reactome gives each pathway, which need not be an equivalence.
# Each term's Wikipedia xref used to hide its pair from glom, by way of the overuse filter; GO_XREF_IGNORE_PREFIXES now
# drops those. The verdict on every pair that change let through, kept or blocked, is in
# docs/sources/GO/xref-renames/reviewed_pairs.tsv, whose script fails if its blocked pairs and these differ. These pairs
# are dropped before the overuse filter counts rows, so blocking one can let a term's other xref through: rerun the
# script after adding one. Four were close calls, to be checked with the Translator community before they are reported to
# GO (#1568): blood coagulation, RNA splicing, glucuronate metabolic process and methylation.
BAD_CONCORDS = {
    frozenset(["GO:0034227", "EC:2.8.1.4"]),
    frozenset(["GO:0006898", "REACT:R-HSA-2173782"]),  # receptor-mediated endocytosis / ... by Scavenger Receptors
    frozenset(["GO:0006909", "REACT:R-HSA-9664417"]),  # phagocytosis / Leishmania phagocytosis
    frozenset(["GO:0006936", "REACT:R-HSA-445355"]),  # muscle contraction / Smooth Muscle Contraction
    frozenset(["GO:0007596", "REACT:R-HSA-109582"]),  # blood coagulation / Hemostasis
    frozenset(["GO:0008380", "REACT:R-HSA-72172"]),  # RNA splicing / mRNA Splicing
    frozenset(["GO:0009062", "REACT:R-HSA-390918"]),  # fatty acid catabolic process / Peroxisomal lipid metabolism
    frozenset(["GO:0009790", "REACT:R-HSA-5619507"]),  # embryo development / Activation of HOX genes ...
    frozenset(["GO:0016032", "REACT:R-HSA-162906"]),  # viral process / HIV Infection
    frozenset(["GO:0019585", "REACT:R-HSA-156588"]),  # glucuronate metabolic process / Glucuronidation
    frozenset(["GO:0032259", "REACT:R-HSA-156581"]),  # methylation / Methylation (phase II conjugation only)
    frozenset(["GO:0044238", "REACT:R-HSA-71291"]),  # primary metabolic process / Metabolism of amino acids ...
    frozenset(["GO:0160039", "TCDB:1.A.9"]),  # serotonin-gated chloride channel activity / the whole LIC family
}


def _process_concord_pair_drop_reason(parts, infile, dicts):
    """Return why a concord pair should be dropped before glom, or None to keep it.

    Drops BAD_CONCORDS pairs, and UMLS concord pairs unless both CURIEs are already in the clique state: UMLS includes
    GO terms that are obsolete, so the UMLS concord may only join identifiers that the ids files (or earlier concords)
    already contain. We trust the other concords to retrieve decent identifiers.
    """
    if frozenset([parts[0], parts[2]]) in BAD_CONCORDS:
        return "listed in BAD_CONCORDS"
    if infile.endswith("UMLS") and not (parts[0] in dicts and parts[2] in dicts):
        return "UMLS pair naming a CURIE not already in a clique"
    return None


def compute_cliques_for_impact_report(concordances, identifiers, excluded_sources=(), *, mesh_ownership=None):
    """Load process/activity/pathway identifier and concord files and return the clique state without writing
    compendia.

    Thin wrapper over :func:`src.model.cliques.glom_from_files`; ``build_compendia`` calls it too, so a replay over a
    build's intermediate files (the source-impact report's ``PIPELINE_CONFIG["process"]``) uses the same code path as
    the real build.

    :param mesh_ownership: accepted so the source-impact report can call every pipeline the same way, and ignored:
        process is not in ``config.yaml: umls_mesh_owning_pipelines`` (its UMLS concord has no MeSH), so the build
        skips no concord pair for naming a CUI another pipeline owns.
    :returns: (dicts, types) where dicts is the glom dict-of-sets and types maps CURIE to its declared biolink type
    """
    # One count per (file, reason), logged once the cliques are built: a change to GO_PREFERRED_TTYS or to an ids file
    # that makes the UMLS gate drop many more pairs should show up in the rule's log without a line per pair.
    dropped = Counter()

    def concord_pair_filter(parts, infile, dicts):
        reason = _process_concord_pair_drop_reason(parts, infile, dicts)
        if reason is not None:
            dropped[(infile, reason)] += 1
        return reason is None

    result = glom_from_files(
        concordances,
        identifiers,
        unique_prefixes=unique_prefixes_from_config("process_unique_prefixes"),
        concord_pair_filter=concord_pair_filter,
        # One kind of error is that GO->Reactome xrefs are frequently more like subclass relations: GO:0004674
        # (protein serine/threonine kinase) has over 400 Reactome xrefs. remove_overused_xrefs() drops pairs whose
        # second element is overused, but here it's the first, so we use bothways.
        overused_xref_remover=lambda pairs, infile: remove_overused_xrefs(pairs, bothways=True),
        excluded_sources=excluded_sources,
    )
    for (infile, reason), count in sorted(dropped.items()):
        logger.info("dropped %d concord pairs from %s: %s", count, infile, reason)
    return result


def build_compendia(concordances, metadata_yamls, identifiers, icrdf_filename):
    """:concordances: a list of files from which to read relationships
    :identifiers: a list of files from which to read identifiers and optional categories"""
    dicts, types = compute_cliques_for_impact_report(concordances, identifiers)
    typed_sets = create_typed_sets(set([frozenset(x) for x in dicts.values()]), types)
    # Prefixes Biolink does not register for a clique's class but that we ship anyway: UMLS for Pathway, since a CUI
    # that joins a GO term under "signal transduction" takes that term's Pathway type and would otherwise be dropped
    # on output. Looked up per class, so the exemption reaches Pathway.txt only. See config.yaml:
    # process_extra_prefixes_by_biolink_class.
    write_typed_compendia(
        metadata_yamls,
        typed_sets,
        icrdf_filename,
        extra_prefixes_for=extra_prefixes_from_config("process_extra_prefixes_by_biolink_class"),
    )


def classify_process_clique(equivalent_ids, types):
    """Pick a biolink type for one process/activity/pathway clique: trust the GO term's declared type, else take a
    majority vote over the declared types of the clique's members, breaking ties by the order Pathway,
    BiologicalProcess, MolecularActivity.

    Returns the biolink type string, or ``None`` if no member of the clique has a declared type. Used both by
    ``create_typed_sets`` (the real build) and by the source-impact report, via the ``clique_classifier`` hook in
    ``PIPELINE_CONFIG``, so the report labels each clique with the type the build would assign.

    :raises ValueError: for a clique whose GO term has no declared type (it reached the clique through a concord but
        is in no ids file, e.g. an obsolete GO term), or for a GO-less clique any of whose members declares a type
        outside Pathway, BiologicalProcess and MolecularActivity. Either means an ids or concord
        file holds something this pipeline was not built to type, so guessing would be worse than stopping.
    """
    order = [PATHWAY, BIOLOGICAL_PROCESS, MOLECULAR_ACTIVITY]
    prefixes = get_prefixes(equivalent_ids)
    if GO in prefixes:
        go_term = prefixes[GO][0]
        if go_term not in types:
            raise ValueError(
                f"GO term {go_term} in process clique {sorted(equivalent_ids)} has no declared type: it is in no "
                "process ids file"
            )
        return types[go_term]
    typecounts = defaultdict(int)
    for eid in equivalent_ids:
        if eid in types:
            typecounts[types[eid]] += 1
    if not typecounts:
        return None
    # Checked before the single-type return, so a clique whose members agree on a foreign type also stops the build
    # rather than becoming a compendium that is not in process_outputs.
    unexpected = sorted(set(typecounts) - set(order))
    if unexpected:
        raise ValueError(
            f"Process clique {sorted(equivalent_ids)} has members declared {unexpected}, which is not one of {order}"
        )
    if len(typecounts) == 1:
        return next(iter(typecounts))
    # First attempt is majority vote, and after that by most specific
    otypes = [(-c, order.index(t), t) for t, c in typecounts.items()]
    otypes.sort()
    return otypes[0][2]


def create_typed_sets(eqsets, types):
    """Group cliques by the biolink type :func:`classify_process_clique` gives them.

    Raises RuntimeError for a clique none of whose members has a declared type.
    """
    typed_sets = defaultdict(set)
    for equivalent_ids in eqsets:
        mytype = classify_process_clique(equivalent_ids, types)
        if mytype is None:
            raise RuntimeError(f"No member of process clique {sorted(equivalent_ids)} has a declared type")
        typed_sets[mytype].add(equivalent_ids)
    return typed_sets
