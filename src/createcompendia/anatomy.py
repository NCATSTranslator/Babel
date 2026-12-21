import csv
import re
from collections import Counter, defaultdict
from typing import NamedTuple

import requests

import src.datahandlers.mesh as mesh
import src.datahandlers.obo as obo
import src.datahandlers.umls as umls
from src.babel_utils import (
    get_prefixes,
    read_badxrefs,
    remove_overused_xrefs,
    unique_prefixes_from_config,
)
from src.categories import ANATOMICAL_ENTITY, CELL, CELLULAR_COMPONENT, GROSS_ANATOMICAL_STRUCTURE
from src.metadata.provenance import write_concord_metadata
from src.model.cliques import glom_from_files
from src.model.compendia import write_typed_compendia
from src.model.intermediates import read_concords
from src.prefixes import CL, EMAPA, FMA, GO, MESH, NCIT, SNOMEDCT, UBERON, UMLS, WIKIDATA
from src.ubergraph import HIERARCHY_PART_OF, UberGraph, build_sets
from src.util import Text, get_config, get_logger, get_repo_root
from src.utils.download import HTTP_TIMEOUT_SECS
from src.utils.prefix_config import validate_xref_prefix_map

logger = get_logger(__name__)

# Individually wrong xref pairs to drop, for cases where the target prefix is legitimate in general
# (MESH and GO really are anatomy xref targets) so ANATOMY_OBO_IGNORE_LIST cannot help. Unlike
# diseasephenotype's DEFAULT_BAD_XREFS this is a single file applied to every anatomy concord
# rather than a per-concord mapping: a pair names both of its CURIEs, so there is nothing for a
# per-concord key to disambiguate, and one file avoids the two-place-registration footgun described
# in docs/sources/AGENTS.md. See the file itself for why each pair is listed.
#
# Two consumers resolve this file: the real build, where the anatomy_compendia rule declares it as
# an input (so an edit re-triggers the rule) and passes the path in, and the source-impact report,
# which takes this default. The snakefile references this constant rather than repeating the
# literal, so there is one path and the report cannot drift from the build. Absolute, because the
# report CLI can be invoked from any directory.
ANATOMY_BAD_XREFS = str(get_repo_root() / "input_data/anatomy_badxrefs.txt")

# Which parts of each source ontology the anatomy pipeline takes, and as what Biolink type.
#
# "root" is the traversal root: the term whose descendants define the source's contribution, and
# the type every term below it gets by default. "subtype_roots" names the subtrees that override
# that default — UBERON's dedicated gross-anatomy branch, EMAPA's organ and tissue branches. A term
# at or below a subtype root takes the subtype's type; the subtype root itself is included.
#
# This is meant to be the one place to look for "which parts of this ontology does anatomy take,
# and as what". MESH and UMLS are not here: they span many Biolink types and are keyed by tree
# number and semantic type rather than by a CURIE root, so they still carry their own maps in
# write_mesh_ids() and write_umls_ids(). Folding those in is the natural next step.
ANATOMY_OBO_SOURCES = {
    UBERON: {
        "root": f"{UBERON}:0001062",  # "anatomical entity"
        "type": ANATOMICAL_ENTITY,
        "subtype_roots": {f"{UBERON}:0010000": GROSS_ANATOMICAL_STRUCTURE},  # "anatomical structure"
    },
    CL: {"root": f"{CL}:0000000", "type": CELL, "subtype_roots": {}},  # "cell"
    GO: {"root": f"{GO}:0005575", "type": CELLULAR_COMPONENT, "subtype_roots": {}},  # "cellular_component"
    EMAPA: {
        "root": f"{EMAPA}:0",  # "anatomical structure"
        "type": ANATOMICAL_ENTITY,
        "subtype_roots": {
            f"{EMAPA}:35949": GROSS_ANATOMICAL_STRUCTURE,  # "organ"
            f"{EMAPA}:35868": GROSS_ANATOMICAL_STRUCTURE,  # "tissue"
        },
    },
}


def _obo_id_roots(prefix):
    """Return the ``[(root CURIE, biolink type)]`` list :func:`write_obo_ids` takes for one source.

    The source's own root first, then its subtype roots sorted by CURIE. Order does not decide
    typing — ``write_obo_ids`` resolves an overlap through its ``order`` precedence list — but
    sorting keeps the ids file byte-identical between runs.
    """
    source = ANATOMY_OBO_SOURCES[prefix]
    return [(source["root"], source["type"]), *sorted(source["subtype_roots"].items())]


def remove_overused_xrefs_dict(kv):
    """Given a dict of iri->list of xrefs, look through them for xrefs that are in more than one list.
    Remove those anywhere they occur, as they will only lead to pain further on."""
    used_xrefs = set()
    overused_xrefs = set()
    for k, v in kv.items():
        for x in v:
            if x in used_xrefs:
                overused_xrefs.add(x)
            used_xrefs.add(x)
    print(f"There are {len(overused_xrefs)} overused xrefs")
    for k, v in kv.items():
        kv[k] = list(set(v).difference(overused_xrefs))


def write_obo_ids(irisandtypes, outfile, exclude=()):
    order = [CELLULAR_COMPONENT, CELL, GROSS_ANATOMICAL_STRUCTURE, ANATOMICAL_ENTITY]
    obo.write_obo_ids(irisandtypes, outfile, order, exclude=exclude)


# The NCIT anatomy roots write_ncit_ids() walks, and the type each one's subclasses get.
NCIT_ANATOMY_ROOTS = [
    (f"{NCIT}:C12219", ANATOMICAL_ENTITY),  # "Anatomic Structure, System, or Substance"
    (f"{NCIT}:C12508", CELL),  # "Cell"
    (f"{NCIT}:C34070", CELLULAR_COMPONENT),  # "Cell Part"
]

# Branches under NCIT_ANATOMY_ROOTS that are not anatomy, so write_ncit_ids() leaves each one (with
# every subclass) out of ids/NCIT. NCIT files them under "Anatomic Structure, System, or Substance",
# so without this they ship as AnatomicalEntity or CellularComponent. No Biolink class that registers
# the NCIT prefix fits them either (ProteinDomain and GenomicEntity register none), so leaving them
# out is better than re-homing them. Two entries sit inside another one: C13432 is under C13377 and
# C122638 is under C13717. They are listed anyway so they stay excluded if NCIT moves them.
NCIT_ANATOMY_EXCLUDED_BRANCHES = {
    # Genomic coordinates, e.g. NCIT:C41631 "7: 86987215-86777599".
    f"{NCIT}:C64389": "Genomic Feature Physical Location",
    # Chromosome arms and bands, loci, and gene features such as exons, promoters and enhancers.
    f"{NCIT}:C13377": "Chromosome Structure",
    f"{NCIT}:C13432": "Chromosome Band",
    # Protein domains and motifs, DNA and RNA sequences, glycans and chemical groups. Also
    # NCIT:C13202 "Chromosome", i.e. the human chromosomes, but those keep their CellularComponent
    # cliques through MeSH (see write_ncit_ids()).
    f"{NCIT}:C14134": "Macromolecular Structure",
    # Where a procedure or finding happens (injection site, biopsy site, primary tumor site), not a
    # structure. The real anatomy in this branch has UMLS partners, so it keeps its cliques.
    f"{NCIT}:C13717": "Anatomic Site",
    f"{NCIT}:C122638": "Ostomy Site",
}


def write_ncit_ids(outfile):
    """Write ids/NCIT: every subclass of NCIT_ANATOMY_ROOTS except NCIT_ANATOMY_EXCLUDED_BRANCHES.

    The exclusion only shapes ids/NCIT. An excluded CURIE that a concord pairs with a kept
    identifier still joins that identifier's clique, because glom() adds both sides of a pair and
    NCIT is not in ``anatomy_unique_prefixes``. In 2026jul22 that kept 1,144 of the 2,577 excluded
    CURIEs. Most are chromosome bands that UMLS itself gives the semantic type T026 "Cell
    Component", e.g. NCIT:C13590 "20q13.1" with UMLS:C1521062. Dropping those concord pairs too was
    considered and rejected: the UMLS or MeSH identifier would keep the clique and its type, so the
    only effect would be to lose the NCIT identifier. The other 1,433 were single-identifier
    cliques, and this exclusion removes them. The replay that measured this is in
    docs/sources/NCIT/anatomy-exclusions/.
    """
    write_obo_ids(NCIT_ANATOMY_ROOTS, outfile, exclude=list(NCIT_ANATOMY_EXCLUDED_BRANCHES))


def write_uberon_ids(outfile):
    write_obo_ids(_obo_id_roots(UBERON), outfile)


def write_cl_ids(outfile):
    write_obo_ids(_obo_id_roots(CL), outfile)


def _emapa_descendants(uber, root):
    """Return the set of EMAPA-prefixed CURIEs reachable from ``root`` in UberGraph.

    EMAPA is a part_of partonomy, not an rdfs:subClassOf hierarchy, so we union the
    part_of closure (the bulk of the structure) with the subClassOf closure (the few
    is_a links). ``get_subclasses_of`` queries the redundant graph, so each call returns
    the full transitive closure under its predicate. The ``root`` itself is not included.
    """
    found = set()
    for term in uber.get_subclasses_of(root, hierarchy_predicate=HIERARCHY_PART_OF) + uber.get_subclasses_of(root):
        curie = term["descendent"]
        if curie.startswith(f"{EMAPA}:"):
            found.add(curie)
    return found


def write_emapa_ids(outfile):
    """Collect EMAPA anatomy identifiers from UberGraph and assign each a biolink type.

    EMAPA is a part_of partonomy, not an rdfs:subClassOf hierarchy, so it cannot be
    collected with write_obo_ids() the way UBERON/GO/CL are — a subClassOf walk from
    the EMAPA root reaches only a handful of terms. We walk part_of from the root instead
    (plus the few is_a links), and keep every EMAPA-prefixed term.

    Biolink typing rule (one type per CURIE, written in column 2 of the ids file): terms at or
    below one of EMAPA's ``subtype_roots`` take that subtree's type, everything else takes the
    source's default ``type``. Both come from ANATOMY_OBO_SOURCES, so the branches this source
    splits on are declared in one place rather than here — today that is EMAPA:35949 "organ" and
    EMAPA:35868 "tissue" as biolink:GrossAnatomicalStructure, over a biolink:AnatomicalEntity
    default. This is the partonomy equivalent of UBERON's gross-branch override, which
    write_obo_ids() applies through its ``order`` precedence list.

    Both types survive write_compendium(): EMAPA is registered as an id_prefix for
    biolink:AnatomicalEntity and biolink:GrossAnatomicalStructure in the Biolink Model
    version this build uses. If a future version drops either registration, gross-typed
    EMAPA CURIEs would start being silently dropped, and the source-impact report's
    survival columns are what would catch it.
    """
    source = ANATOMY_OBO_SOURCES[EMAPA]
    uber = UberGraph()
    curies = {source["root"]} | _emapa_descendants(uber, source["root"])
    # Each subtype root's own subtree overrides the default type. Sorted so that if two subtype
    # roots ever overlap with *different* types, which one wins is at least reproducible; today
    # both EMAPA subtrees are GrossAnatomicalStructure, so the case does not arise.
    subtypes = {}
    for subtype_root, subtype in sorted(source["subtype_roots"].items()):
        for curie in {subtype_root} | _emapa_descendants(uber, subtype_root):
            subtypes[curie] = subtype
    with open(outfile, "w") as idfile:
        for curie in sorted(curies):
            idfile.write(f"{curie}\t{subtypes.get(curie, source['type'])}\n")


def write_go_ids(outfile):
    write_obo_ids(_obo_id_roots(GO), outfile)


def write_mesh_ids(outfile, mesh_registry):
    """Write the anatomy ids/MESH. Which trees anatomy takes is declared in its section of
    src/datahandlers/mesh/tree_numbers.py. Records with an NCBI Taxon registry number in mesh_registry (rule
    get_mesh_registry's TSV) are left to taxon, whatever tree they are in; mesh.write_ids() decides that (#1240).
    """
    mesh.write_pipeline_ids("anatomy", outfile, mesh_registry)


def write_umls_ids(mrsty, outfile, *, umls_labels, mesh_ownership=None):
    """Select the UMLS CUIs the anatomy pipeline claims by semantic type.

    ``mesh_ownership`` (the umls_mesh_ownership rule's output) makes a CUI follow its MeSH descriptor
    (umls.apply_mesh_ownership): a CUI another pipeline owns is dropped here and a CUI this pipeline owns is added.
    """
    # UMLS categories:
    # A1.2 Anatomical Structure
    # A1.2.1 Embryonic Structure
    # A1.2.3 Fully Formed Anatomical Structure
    # A1.2.3.1 Body Part, Organ, or Organ Component
    # A1.2.3.2 Tissue
    # A1.2.3.3 Cell
    # A1.2.3.4 Cell Component
    # A2.1.4.1 Body System
    # A2.1.5.1 Body Space or Junction
    # A2.1.5.2 Body Location or Region
    umlsmap = {
        x: ANATOMICAL_ENTITY for x in ["A1.2", "A1.2.1", "A1.2.3.1", "A1.2.3.2", "A2.1.4.1", "A2.1.5.1", "A2.1.5.2"]
    }
    umlsmap["A1.2.3.3"] = CELL
    umlsmap["A1.2.3.4"] = CELLULAR_COMPONENT
    umls.write_umls_ids(
        mrsty,
        umlsmap,
        outfile,
        umls_labels=umls_labels,
        mesh_ownership=mesh_ownership,
        pipeline="anatomy",
    )


# Ignore list notes:
# The BTO and BAMs and HTTP (braininfo) identifiers promote over-glommed nodes
# FMA is a specific problem where in CL they use FMA xref to mean 'part of' (UBERON keeps its FMA xrefs:
#   see UBERON_OBO_IGNORE_LIST. Most of
#   CL's FMA xrefs now look exact, and whether to use them, and to keep FMA here for GO and EMAPA, is
#   https://github.com/NCATSTranslator/Babel/issues/1453)
# CALOHA is a specific problem where in CL they use FMA xref to mean 'part of'
# GOC is a specific problem where in CL they use FMA xref to mean 'part of'
# wikipedia.en is a specific problem where in CL they use FMA xref to mean 'part of'
# NIF_Subcellular leads to a weird mashup between a GO term and a bunch of other stuff.
# CL only shows up as an xref once in uberon, and it's a mistake.  It doesn't show up in anything else.
# GO only shows up as an xref once in uberon, and it's a mistake.  It doesn't show up in anything else.
# PMID is just wrong
# Target prefixes never written to the GO or EMAPA anatomy OBO concords: citations (PMID),
# ontologies Babel does not ingest for anatomy (BTO, BAMS, CALOHA, OPENCYC, NIF_SUBCELLULAR), FMA
# (whose xrefs from these sources have not been reviewed; UBERON's are kept, see
# UBERON_OBO_IGNORE_LIST), bare URLs (HTTP, WIKIPEDIA.EN), provenance annotations (GOC), and CL/GO,
# whose cliques are built from their own roots rather than from a cross-reference. Matched against
# Text.get_prefix_or_none(), which upper-cases, so every entry must be upper-case.
ANATOMY_OBO_IGNORE_LIST = [
    "PMID",
    "BTO",
    "BAMS",
    "FMA",
    "CALOHA",
    "GOC",
    "WIKIPEDIA.EN",
    "CL",
    "GO",
    "NIF_SUBCELLULAR",
    "HTTP",
    "OPENCYC",
]

# UBERON's own ignore list: ANATOMY_OBO_IGNORE_LIST minus FMA. FMA was excluded because CL uses FMA
# xrefs to mean "part of", but CL subclasses are never written from the UBERON root (build_sets drops
# other ontologies' terms) and CL now comes from Wikidata. UBERON's FMA xrefs are mostly exact, and are
# the only bridge to the many UMLS concepts whose only anatomy source is FMA: the full-build comparison in
# docs/sources/UBERON/umls-joins/README.md found ~2,900 more UBERON/UMLS joins from FMA, and the wrong
# merges it found traced to individual UBERON xrefs now listed in input_data/anatomy_badxrefs.txt.
# GO and EMAPA keep the shared list; their FMA xrefs have not been reviewed.
UBERON_OBO_IGNORE_LIST = [prefix for prefix in ANATOMY_OBO_IGNORE_LIST if prefix != FMA]


def get_anatomy_xref_prefix_map(source):
    """Return `config.yaml: anatomy_xref_prefixes[source]`, the renames applied to a source's xref targets."""
    return validate_xref_prefix_map(get_config()["anatomy_xref_prefixes"][source], f"anatomy_xref_prefixes[{source}]")


def build_emapa_obo_relationships(concordfiles):
    """Write EMAPA's xref concords into ``concordfiles`` (a {prefix: open file} mapping).

    EMAPA is a part_of partonomy, not an is_a hierarchy, so its xref concords must be
    collected by walking part_of rather than rdfs:subClassOf; a subClassOf walk reaches
    only two terms.

    This exists as its own function so that the real build and the EMAPA pipeline test
    fixture issue the identical call. Both write to the same intermediate concord path, so
    a fixture that dropped ``hierarchy_predicate`` or ``ignore_list`` would leave a
    degenerate or unfiltered file that a later Snakemake run would treat as up to date.
    """
    build_sets(
        ANATOMY_OBO_SOURCES[EMAPA]["root"],
        concordfiles,
        "xref",
        ignore_list=ANATOMY_OBO_IGNORE_LIST,
        other_prefixes=get_anatomy_xref_prefix_map(EMAPA),
        hierarchy_predicate=HIERARCHY_PART_OF,
    )


def build_anatomy_obo_relationships(outdir, metadata_yamls):
    # Create the equivalence pairs
    with (
        open(f"{outdir}/{UBERON}", "w") as uberon,
        open(f"{outdir}/{GO}", "w") as go,
        open(f"{outdir}/{CL}", "w") as cl,
        open(f"{outdir}/{EMAPA}", "w") as emapa,
    ):
        source_to_concord = {UBERON: uberon, GO: go, CL: cl, EMAPA: emapa}
        for source_prefix, ignore_list in [(UBERON, UBERON_OBO_IGNORE_LIST), (GO, ANATOMY_OBO_IGNORE_LIST)]:
            build_sets(
                ANATOMY_OBO_SOURCES[source_prefix]["root"],
                source_to_concord,
                "xref",
                ignore_list=ignore_list,
                other_prefixes=get_anatomy_xref_prefix_map(source_prefix),
            )
        build_emapa_obo_relationships(source_to_concord)
        # CL is now being handled by Wikidata (build_wikidata_cell_relationships), so we can probably remove it from here.

    # Write out metadata.
    for metadata_name in [UBERON, GO, CL, EMAPA]:
        write_concord_metadata(
            metadata_yamls[metadata_name],
            name="build_anatomy_obo_relationships()",
            sources=[
                {"type": "UberGraph", "name": "UBERON"},
                {"type": "UberGraph", "name": "GO"},
                {"type": "UberGraph", "name": "CL"},
                {"type": "UberGraph", "name": "EMAPA"},
            ],
            description=(
                "get_subclasses_and_xrefs() of "
                f"{ANATOMY_OBO_SOURCES[UBERON]['root']}, "
                f"{ANATOMY_OBO_SOURCES[GO]['root']}, and "
                f"{ANATOMY_OBO_SOURCES[EMAPA]['root']}, with renames from config.yaml: anatomy_xref_prefixes; "
                "UBERON's xrefs filtered by UBERON_OBO_IGNORE_LIST (which keeps FMA), GO's and EMAPA's by "
                "ANATOMY_OBO_IGNORE_LIST"
            ),
            concord_filename=f"{outdir}/{metadata_name}",
        )


def build_wikidata_cell_relationships(outdir, metadata_yaml):
    # This sparql returns all the wikidata items that have a UMLS identifier and a CL identifier
    sparql = """PREFIX wdt: <http://www.wikidata.org/prop/direct/>
        PREFIX wdtn: <http://www.wikidata.org/prop/direct-normalized/>
        SELECT * WHERE {
          ?wd wdtn:P7963 ?cl .
          ?wd wdt:P2892 ?umls .
        }"""
    frink_wikidata_url = "https://apps.okn.us/federation/sparql"
    response = requests.post(frink_wikidata_url, data={"query": sparql}, timeout=HTTP_TIMEOUT_SECS)
    if not response.ok:
        raise RuntimeError(f"Could not query {frink_wikidata_url}: {response.status_code} {response.reason}")
    try:
        results = response.json()
    except Exception as e:
        raise RuntimeError(
            f"Could not parse {frink_wikidata_url}: {e} raised when parsing response {response.content}."
        )
    rows = results["results"]["bindings"]
    # If one wikidata entry has either more than one CL or more than one UMLS, then we end up with problems
    # (It could also be possible that the same CL is on more than one wikidata entry, but haven't seen that yet)
    # Loop over the rows, transform each row into curies, and filter out any wikidata entry that occurs more than once.
    # Double check that the UMLS and CL are unique.  Then write out the now-unique UMLS/CL mappings
    counts = defaultdict(int)
    pairs = []
    for row in rows:
        umls_curie = f"{UMLS}:{row['umls']['value']}"
        # wd_curie = f"{WIKIDATA}:{row['wd']['value']}"
        cl_curie = Text.obo_to_curie(row["cl"]["value"])
        pairs.append((umls_curie, cl_curie))
        counts[umls_curie] += 1
        counts[cl_curie] += 1
    with open(f"{outdir}/{WIKIDATA}", "w") as wd:
        for pair in pairs:
            if (counts[pair[0]] == 1) and (counts[pair[1]] == 1):
                wd.write(f"{pair[0]}\teq\t{pair[1]}\n")
            else:
                print(f"Pair {pair} is not unique {counts[pair[0]]} {counts[pair[1]]}")

    # Write out metadata
    write_concord_metadata(
        metadata_yaml,
        name="build_wikidata_cell_relationships()",
        sources=[{"type": "Frink", "name": "Frink Direct Normalized Graph via SPARQL"}],
        description='wd:P7963 ("Cell Ontology ID") and wd:P2892 ("UMLS CUI") from Wikidata',
        concord_filename=f"{outdir}/{WIKIDATA}",
    )


# The MRCONSO sources (SAB) whose codes the anatomy UMLS concord maps each CUI to, with the Babel prefix
# each is written as. UWDA is deliberately absent even though its codes are FMA numbers: a CUI whose only
# FMA-numbered atom comes from UWDA is not joined to UBERON's FMA xrefs. The UBERON/UMLS census
# (docs/sources/UBERON/umls-joins/scripts/missed_umls_links.py) imports this so it counts only bridges the
# build can use.
ANATOMY_UMLS_SOURCES = {"SNOMEDCT_US": SNOMEDCT, "MSH": MESH, "NCI": NCIT, "GO": GO, "FMA": FMA}


def build_anatomy_umls_relationships(mrconso, idfile, outfile, umls_metadata):
    umls.build_sets(
        mrconso,
        idfile,
        outfile,
        ANATOMY_UMLS_SOURCES,
        provenance_metadata_yaml=umls_metadata,
    )


def _make_anatomy_concord_pair_filter(bad_pairs, owned_elsewhere=frozenset(), dropped=None):
    """Build the ``(parts, infile, dicts) -> bool`` hook glom_from_files applies to every pair.

    ``bad_pairs`` is a set of frozensets, so a listed pair is dropped whichever way round the
    concord happens to write it. It is captured in a closure because the hook runs once per
    concord row and the file must not be re-read that many times. ``owned_elsewhere`` is
    umls.read_cuis_owned_elsewhere(): a pair naming one of those CUIs is dropped too.

    ``dropped``, if given, is a Counter the hook adds each dropped pair to, keyed by
    ``(infile, reason)``. compute_cliques_for_impact_report() logs it once the cliques are built,
    as the process pipeline does, so how many pairs each gate drops from each concord is in the
    rule's log without a line per pair.
    """

    def _drop_reason(parts, infile, dicts):
        if umls.names_cui_owned_elsewhere(parts[0], parts[2], owned_elsewhere):
            return "names an identifier another pipeline owns"
        if frozenset((parts[0], parts[2])) in bad_pairs:
            logger.debug("Skipping bad xref pair %s from %s (see %s)", parts, infile, ANATOMY_BAD_XREFS)
            return "listed in the bad-xrefs file"
        if not _anatomy_concord_pair_filter(parts, infile, dicts):
            return "UMLS-GO pair naming a CURIE not already in a clique"
        return None

    def _filter(parts, infile, dicts):
        reason = _drop_reason(parts, infile, dicts)
        if reason is not None and dropped is not None:
            dropped[(infile, reason)] += 1
        return reason is None

    return _filter


def _anatomy_concord_pair_filter(parts, infile, dicts):
    """Drop UMLS<->GO concord pairs unless both CURIEs are already in the clique state.

    UMLS includes obsolete GO terms we don't want to add, so we limit UMLS<->GO concords
    to terms that are already in ``dicts``. This is ONLY for the UMLS/GO combination — we
    trust the other concords to retrieve decent identifiers. Returns True to keep the pair.
    """
    bs = frozenset([UMLS, GO])
    prefixes = frozenset(xi.split(":")[0] for xi in parts[0:3:2])  # leave out the predicate
    if prefixes != bs:
        return True
    for xi in (parts[0], parts[2]):
        if xi not in dicts:
            logger.debug(
                "Skipping pair %s from %s: terms with prefixes %s are skipped unless they are already in the concords.",
                parts,
                infile,
                bs,
            )
            return False
    return True


def find_uberon_snomed_xrefs_to_review(uberon_concord, umls_concord, bad_pairs, *, target_prefix=SNOMEDCT):
    """Return {(UBERON CURIE, SNOMEDCT CURIE): {reason, ...}} for UBERON SNOMED xrefs whose join needs review.

    UBERON's SNOMED xrefs (renamed from SCTID by config.yaml: anatomy_xref_prefixes) join an UBERON term to
    whichever UMLS concept holds that SNOMED code. That is right when the concept is the same thing, and wrong
    in two shapes, which this flags:

    - "UMLS concept holds other SNOMED codes": UMLS has lumped this SNOMED code with others, so the xref also
      joins whatever those mean (UMLS files "Structure of dentition" under its "Tooth" concept).
    - "UBERON term reaches several UMLS concepts": the term's SNOMED xrefs land in more than one concept and
      merge them all, which is wrong when one is narrower (left and right margin of tongue). A code that two UMLS
      concepts hold is flagged as well, although remove_overused_xrefs() drops it, so it joins neither.

    Both shapes include many correct joins (synonyms, SNOMED's structure/entire pairs), so a flagged xref is a
    question for a reviewer, not a drop. They also miss a single xref to the wrong concept, so the review runs
    find_uberon_umls_joins_to_review(), which adds a comparison of names. `bad_pairs` (frozensets, as in the anatomy concord filter) are removed first, so
    a pair dropped there neither is flagged nor makes another one look lumped. The build's other drop, pairs
    naming a CUI another pipeline owns, needs no filter here: the UMLS concord is built from anatomy's
    ids/UMLS, which apply_mesh_ownership() has already taken those CUIs out of.

    UBERON's FMA xrefs are deliberately not checked for these shapes. `target_prefix=FMA` does it, which
    docs/sources/UBERON/umls-joins/scripts/fma_xref_shapes.py uses to show why: it flags ~900 FMA xrefs, most
    because UMLS keeps an FMA "Set of X" or "Pair of X", or a synonym, in the same concept as X, and misses most
    of the wrong ones (README, "Why the shape checks are SNOMED-only").
    """
    source_name = {SNOMEDCT: "SNOMED"}.get(target_prefix, target_prefix)

    def rows(path):
        for subject, _, target in read_concords(path):
            if frozenset((subject, target)) not in bad_pairs:
                yield subject, target

    cui_snomeds, snomed_cuis = defaultdict(set), defaultdict(set)
    for cui, target in rows(umls_concord):
        if target.startswith(f"{target_prefix}:"):
            cui_snomeds[cui].add(target)
            snomed_cuis[target].add(cui)
    uberon_snomeds = defaultdict(set)
    for uberon, target in rows(uberon_concord):
        if uberon.startswith(f"{UBERON}:") and target.startswith(f"{target_prefix}:"):
            uberon_snomeds[uberon].add(target)

    flagged = defaultdict(set)
    for uberon, snomeds in uberon_snomeds.items():
        reached = {cui for snomed in snomeds for cui in snomed_cuis[snomed]}
        for snomed in snomeds:
            if any(len(cui_snomeds[cui]) > 1 for cui in snomed_cuis[snomed]):
                flagged[(uberon, snomed)].add(f"UMLS concept holds other {source_name} codes")
            if len(reached) > 1 and snomed_cuis[snomed]:
                flagged[(uberon, snomed)].add("UBERON term reaches several UMLS concepts")
    return dict(flagged)


# The reasons find_uberon_umls_joins_to_review() gives beside the SNOMED shapes; see its docstring.
OTHER_NAME_REASON = "UMLS concept has no name matching the UBERON term"
COMPETING_TERM_REASON = "another UBERON term also reaches the UMLS concept"
BETTER_NAMED_TERM_REASON = "UMLS concept's label names another UBERON term better"


class JoinToReview(NamedTuple):
    """What a review of one UBERON xref has to consider, and what a row of umls-join-review.csv covers."""

    umls_ids: set[str]  # every UMLS concept the xref reaches
    reasons: set[str]  # why it is flagged
    other_uberon_ids: set[str]  # the UBERON terms COMPETING_TERM_REASON and BETTER_NAMED_TERM_REASON refer to


# Words normalize_anatomy_name() ignores: SNOMED CT's structure/entire wording ("Structure of X", "Entire X"), which
# UMLS keeps as separate concepts for the same thing, plus "NOS" and the function words that vary with word order
# ("vein of kidney", "kidney vein"). Words that change the meaning ("part", "region", "set", "all") must stay out.
ANATOMY_NAME_IGNORED_WORDS = frozenset(
    ["entire", "structure", "structures", "nos", "of", "the", "a", "an", "and", "or"]
)


def normalize_anatomy_name(name):
    """Return the sorted words of an anatomical name, for comparing an UBERON name with a UMLS one.

    Ignores case, word order, possessives, SNOMED's trailing semantic tag ("(body structure)"), British ae/oe
    spellings, English plurals and ANATOMY_NAME_IGNORED_WORDS. Repeated words are kept, because "middle phalanx of
    middle finger" is not "middle phalanx of finger". Latin plurals are not folded: a miss there flags a correct join
    for review, which costs one reading, where an over-eager match would hide a wrong one.
    """
    name = re.sub(r"\((body|cell) structure\)", "", name.lower()).replace("'s", "")
    words = [word.replace("ae", "e").replace("oe", "e") for word in re.findall(r"[a-z0-9]+", name)]
    words = [w[:-1] if len(w) > 3 and w.endswith("s") and not w.endswith(("ss", "us", "is")) else w for w in words]
    kept = [w for w in words if w not in ANATOMY_NAME_IGNORED_WORDS]
    return tuple(sorted(kept or words))


def read_labels(labels_file, curies=None):
    """Return {CURIE: label} from a downloaded `labels` file, for ``curies`` or, if None, for every CURIE in it."""
    labels = {}
    with open(labels_file) as inf:
        for line in inf:
            curie, _, label = line.rstrip("\n").partition("\t")
            if label and (curies is None or curie in curies):
                labels[curie] = label
    return labels


def read_exact_names(labels_files, synonyms_files, curies):
    """Return {CURIE: {name, ...}} for ``curies``, from downloaded `labels` and `synonyms` files.

    Only labels and exact synonyms count. UBERON lists the name of a different structure as a related, broad or
    narrow synonym often enough ("lymphoid organ" for "hemopoietic organ") that matching on those would hide the
    wrong joins this is for.
    """
    names = defaultdict(set)
    for path in labels_files:
        for curie, label in read_labels(path, curies).items():
            names[curie].add(label)
    for path in synonyms_files:
        with open(path) as inf:
            for line in inf:
                curie, _, rest = line.rstrip("\n").partition("\t")
                if curie in curies:
                    predicate, _, synonym = rest.partition("\t")
                    if synonym and predicate.endswith("hasExactSynonym"):
                        names[curie].add(synonym)
    return dict(names)


def find_uberon_umls_joins_to_review(
    uberon_concord, umls_concord, bad_pairs, uberon_names, umls_names, uberon_labels=None, umls_labels=None
):
    """Return {(UBERON CURIE, xref CURIE): JoinToReview} for every UBERON xref to review.

    This is the whole check a pipeline test enforces. It covers UBERON's SNOMED and FMA xrefs, the ones that join
    UBERON terms to UMLS concepts through the UMLS concord, and flags:

    - the two shapes find_uberon_snomed_xrefs_to_review() finds, for SNOMED only (they are mostly noise for FMA);
    - OTHER_NAME_REASON: a UMLS concept the xref reaches shares no name with the UBERON term. This is what catches a
      single xref to a narrower, broader or different structure, including one that adds a second concept beside the
      term's own direct UMLS xref: counting concepts can't tell that from a SNOMED "Entire X" concept, which is almost
      always right.
    - COMPETING_TERM_REASON: another UBERON term reaches the same UMLS concept, by an xref to the concept itself or to
      any code it holds. A clique holds one UBERON term (config.yaml: anatomy_unique_prefixes), so only one of them
      gets the concept, and the other keeps its code without it. The row says nothing about which: that depends on
      the order of the concords' rows.
    - BETTER_NAMED_TERM_REASON: the concept's label is another UBERON term's label, or its exact synonym, and fits
      this term less well (an exact synonym, or no name). It needs no xref on the other term, and it catches a concept
      that matches this term only through one of UMLS's other names for it.

    The last three skip a concept the term also xrefs directly, which is joined whether or not this xref is there. An
    xref whose target several UBERON terms or several UMLS concepts share joins nothing, because
    remove_overused_xrefs() drops it, so it neither counts as that direct xref nor as a competing one.

    ``uberon_names`` and ``umls_names`` are read_exact_names() results, and the labels are read_labels() ones;
    BETTER_NAMED_TERM_REASON is only given with both labels, and looks for the other term among all of
    ``uberon_names``. What is returned for each xref includes everything find_unreviewed_joins() needs to tell when a
    release changes what was reviewed.

    A homonym can still pass unflagged: UBERON gives "periorbita" as an exact synonym of "periorbital region", so its
    xref to FMA's "Periorbita", the orbital fascia, matched by name, and no UBERON term is named for the fascia. Those
    were found by reading the joins that match only through a synonym (docs/sources/UBERON/umls-joins/README.md).
    """
    codes_of, reached = defaultdict(set), defaultdict(set)
    for cui, _, target in read_concords(umls_concord):
        if frozenset((cui, target)) not in bad_pairs:
            codes_of[cui].add(target)
            reached[target].add(cui)
    xrefs, claimants = defaultdict(set), defaultdict(set)
    for uberon, _, target in read_concords(uberon_concord):
        if uberon.startswith(f"{UBERON}:") and frozenset((uberon, target)) not in bad_pairs:
            xrefs[uberon].add(target)
            claimants[target].add(uberon)

    def terms_joined_to(cui):
        """Return the UBERON terms with an xref the build uses to this concept or to a code only it holds."""
        targets = {cui} | {code for code in codes_of[cui] if len(reached[code]) == 1}
        return {uberon for target in targets if len(claimants[target]) == 1 for uberon in claimants[target]}

    normalized = {
        curie: {normalize_anatomy_name(name) for name in names}
        for curie_names in (uberon_names, umls_names)
        for curie, names in curie_names.items()
    }
    own_label = {curie: normalize_anatomy_name(label) for curie, label in (uberon_labels or {}).items()}
    terms_with_label, terms_with_name = defaultdict(set), defaultdict(set)
    for uberon, label in own_label.items():
        terms_with_label[label].add(uberon)
        for name in normalized.get(uberon, set()):
            terms_with_name[name].add(uberon)

    def better_named_terms(uberon, cui):
        """Return the other UBERON terms the concept's label fits better: by label, else by exact synonym."""
        label = normalize_anatomy_name((umls_labels or {}).get(cui, ""))
        if not label or label == own_label.get(uberon):
            return set()
        if label in normalized.get(uberon, set()):
            return terms_with_label[label]
        return terms_with_label[label] | terms_with_name[label]

    reasons, others = defaultdict(set), defaultdict(set)
    for pair, shape_reasons in find_uberon_snomed_xrefs_to_review(uberon_concord, umls_concord, bad_pairs).items():
        reasons[pair] |= shape_reasons
    for uberon, targets in xrefs.items():
        own_names = normalized.get(uberon, set())
        direct = {target for target in targets if len(claimants[target]) == 1}
        for target in targets:
            if not target.startswith((f"{SNOMEDCT}:", f"{FMA}:")):
                continue
            for cui in reached.get(target, set()) - direct:
                if own_names.isdisjoint(normalized.get(cui, set())):
                    reasons[(uberon, target)].add(OTHER_NAME_REASON)
                competing = terms_joined_to(cui) - {uberon}
                if competing:
                    reasons[(uberon, target)].add(COMPETING_TERM_REASON)
                better_named = better_named_terms(uberon, cui)
                if better_named:
                    reasons[(uberon, target)].add(BETTER_NAMED_TERM_REASON)
                others[(uberon, target)] |= competing | better_named
    return {key: JoinToReview(reached[key[1]], why, others.get(key, set())) for key, why in reasons.items()}


def review_uberon_umls_joins(uberon_concord, umls_concord, bad_pairs, download_directory):
    """Run find_uberon_umls_joins_to_review() with the names in a build's downloads.

    Reads ``<download_directory>/{UBERON,UMLS}/{labels,synonyms}``. The pipeline test and the review script both call
    this, so they flag the same xrefs. Every UBERON term's names are read, not only those with xrefs, because a UMLS
    concept can be named for a term that has none; obsolete terms are left out, since none can be in a clique.
    """
    uberon_labels = {
        curie: label
        for curie, label in read_labels(f"{download_directory}/{UBERON}/labels").items()
        if curie.startswith(f"{UBERON}:") and not label.startswith("obsolete ")
    }
    cuis = {subject for subject, _, _ in read_concords(umls_concord)}
    uberon_names, umls_names = (
        read_exact_names([f"{download_directory}/{vocab}/labels"], [f"{download_directory}/{vocab}/synonyms"], curies)
        for vocab, curies in ((UBERON, uberon_labels.keys()), (UMLS, cuis))
    )
    umls_labels = read_labels(f"{download_directory}/{UMLS}/labels", cuis)
    return find_uberon_umls_joins_to_review(
        uberon_concord, umls_concord, bad_pairs, uberon_names, umls_names, uberon_labels, umls_labels
    )


def read_reviewed_joins(reviewed_csv):
    """Return {(UBERON CURIE, xref CURIE): JoinToReview} from umls-join-review.csv."""

    def split(cell):
        return set(filter(None, cell.split(";")))

    with open(reviewed_csv, newline="") as inf:
        return {
            (row["uberon_id"], row["xref_id"]): JoinToReview(
                split(row["umls_ids"]), split(row["reasons"]), split(row["other_uberon_ids"])
            )
            for row in csv.DictReader(inf)
        }


def find_unreviewed_joins(flagged, reviewed_csv):
    """Return the sorted keys of ``flagged`` (find_uberon_umls_joins_to_review()) that no row of the CSV covers.

    A row covers its xref only while every UMLS concept the xref reaches, every reason it is flagged for, and every
    other UBERON term those reasons refer to, is one the row records. The (UBERON, xref) pair alone is not enough: a
    UMLS release can move a SNOMED code to another concept, and the judgement was about the old one.
    """
    reviewed = read_reviewed_joins(reviewed_csv)
    nothing = JoinToReview(set(), set(), set())
    return sorted(
        key
        for key, join in flagged.items()
        if not all(now <= then for now, then in zip(join, reviewed.get(key, nothing), strict=True))
    )


def compute_cliques_for_impact_report(
    concordances, identifiers, excluded_sources=(), badxrefs=None, *, mesh_ownership=None
):
    """Load anatomy identifier and concord files and return the union-find clique state
    without writing compendia.

    Thin wrapper over :func:`src.model.cliques.glom_from_files` supplying
    anatomy's hooks (unique prefixes, the UMLS<->GO pair filter, and overused-xref
    removal). ``build_compendia`` calls this too, so the source-impact report's reglom
    uses the same code path as the real build.

    The source-impact report CLI calls this twice — once with the new source's files
    excluded, once with everything — to compute a before/after diff.

    :param concordances: list of paths to concord files
    :param identifiers: list of paths to ids files
    :param excluded_sources: set of source names (file basenames) to skip; used to compute
        the "before-new-source" state for the impact report
    :param badxrefs: path to a bad-xrefs file; defaults to ``ANATOMY_BAD_XREFS``. Pass an
        empty string to disable the filter (used by tests).
    :param mesh_ownership: the umls_mesh_ownership rule's file; concord pairs naming a CUI another
        pipeline owns are skipped (umls.read_cuis_owned_elsewhere). None skips nothing.
    :returns: (dicts, types) where dicts is the glom dict-of-sets and types maps CURIE
        to its declared biolink type
    """
    if badxrefs is None:
        badxrefs = ANATOMY_BAD_XREFS
    bad_pairs = {frozenset(pair) for pair in read_badxrefs(badxrefs)} if badxrefs else set()
    logger.info("Loaded %d bad xref pair(s) from %s", len(bad_pairs), badxrefs or "(disabled)")
    dropped = Counter()
    result = glom_from_files(
        concordances,
        identifiers,
        unique_prefixes=unique_prefixes_from_config("anatomy_unique_prefixes"),
        concord_pair_filter=_make_anatomy_concord_pair_filter(
            bad_pairs, umls.read_cuis_owned_elsewhere(mesh_ownership, "anatomy"), dropped
        ),
        overused_xref_remover=lambda pairs, infile: remove_overused_xrefs(pairs),
        excluded_sources=excluded_sources,
    )
    for (infile, reason), count in sorted(dropped.items()):
        logger.info("dropped %d concord pairs from %s: %s", count, infile, reason)
    return result


def build_compendia(concordances, metadata_yamls, identifiers, icrdf_filename, badxrefs=None, mesh_ownership=None):
    """:concordances: a list of files from which to read relationships
    :identifiers: a list of files from which to read identifiers and optional categories
    :badxrefs: path to a bad-xrefs file; defaults to ``ANATOMY_BAD_XREFS``
    :mesh_ownership: the umls_mesh_ownership rule's file (see compute_cliques_for_impact_report)"""
    dicts, types = compute_cliques_for_impact_report(
        concordances, identifiers, badxrefs=badxrefs, mesh_ownership=mesh_ownership
    )
    typed_sets = create_typed_sets(set([frozenset(x) for x in dicts.values()]), types)
    write_typed_compendia(
        metadata_yamls,
        typed_sets,
        icrdf_filename,
        # No extra_prefixes_for: Biolink (4.4.6 and later) registers FMA for GrossAnatomicalStructure, which the
        # UBERON/UMLS joins fill with FMA CURIEs. Six CURIEs those joins move into a class that does not register
        # their prefix are dropped on purpose, two FMA in CellularComponent cliques and four SNOMEDCT in
        # GrossAnatomicalStructure ones (which main already drops SNOMEDCT from): neither is a Biolink gap awaiting
        # a release, so exempting them would be a permanent per-class override rather than a stopgap
        # (docs/sources/UBERON/umls-joins/README.md, "Six CURIEs are dropped").
    )


def classify_anatomy_clique(equivalent_ids, types):
    """Pick a biolink type for one anatomy clique using the same precedence as
    ``create_typed_sets``: trust GO/CL/UBERON/EMAPA in that order, then fall back to a
    majority vote over the declared types of the clique's members, breaking ties by
    most-specific type.

    Returns the biolink type string (e.g. ``"biolink:AnatomicalEntity"``) or ``None``
    if no member of the clique has any declared type.
    """
    order = [CELLULAR_COMPONENT, CELL, GROSS_ANATOMICAL_STRUCTURE, ANATOMICAL_ENTITY]
    prefixes = get_prefixes(equivalent_ids)
    for prefix in [GO, CL, UBERON, EMAPA]:
        if prefix in prefixes and prefixes[prefix][0] in types:
            return types[prefixes[prefix][0]]
    typecounts = defaultdict(int)
    for eid in equivalent_ids:
        if eid in types:
            typecounts[types[eid]] += 1
    if not typecounts:
        return None
    if len(typecounts) == 1:
        return next(iter(typecounts.keys()))
    otypes = [(-c, order.index(t), t) for t, c in typecounts.items()]
    otypes.sort()
    return otypes[0][2]


def create_typed_sets(eqsets, types):
    """Given a set of sets of equivalent identifiers, we want to type each one into
    being either a disease or a phenotypic feature.  Or something else, that we may want to
    chuck out here.
    Current rules: If it has GO trust the GO's type
                   If it has a CL trust the CL's type
                   If it has an UBERON trust the UBERON's type
    After that, check the types dict to see if we know anything.
    """
    typed_sets = defaultdict(set)
    for equivalent_ids in eqsets:
        t = classify_anatomy_clique(equivalent_ids, types)
        if t is None:
            raise RuntimeError(
                f"Cannot assign a biolink type to anatomy clique {equivalent_ids}: no member CURIE has a declared type."
            )
        typed_sets[t].add(equivalent_ids)
    return typed_sets
