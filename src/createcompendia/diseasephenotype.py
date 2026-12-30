import functools
import io
from collections import defaultdict
from os import path

import src.datahandlers.doid as doid
import src.datahandlers.efo as efo
import src.datahandlers.hp as hp
import src.datahandlers.mesh as mesh
import src.datahandlers.obo as obo
import src.datahandlers.umls as umls
from src.babel_utils import (
    TypedClique,
    get_prefixes,
    glom,
    read_badxrefs,
    read_identifier_file,
    remove_overused_xrefs,
    unique_prefixes_from_config,
)
from src.categories import CLINICAL_FINDING, DISEASE, PHENOTYPIC_FEATURE
from src.datahandlers.gard import normalize_gard_curie
from src.datahandlers.orphanet import normalize_orphanet_curie
from src.metadata.provenance import write_concord_metadata
from src.model.compendia import write_typed_compendia
from src.model.intermediates import read_concords
from src.prefixes import (
    DOI,
    DOID,
    EFO,
    GARD,
    HP,
    ICD0,
    ICD9,
    ICD10,
    ICD11,
    MEDDRA,
    MESH,
    MGI,
    MONDO,
    MP,
    NCIT,
    OMIM,
    ORPHANET,
    PMC,
    PMID,
    SNOMEDCT,
    UMLS,
)
from src.ubergraph import UberGraph, build_sets
from src.util import Text, get_biolink_model_toolkit, get_config, get_logger, get_repo_root
from src.utils.curie_prefix import prefix_or_whole
from src.utils.extra_prefixes import extra_prefixes_from_config

logger = get_logger(__name__)

DISEASE_OBO_SOURCES = {
    MP: {"root": f"{MP}:0000001", "type": PHENOTYPIC_FEATURE},
}

# The MONDO terms Babel walks down from: "disease" and "disease susceptibility", which MONDO keeps
# outside "disease". The ids file, the exactMatch concord and the taxa file all read this one tuple,
# so a root added for one of them can't be missed by the others.
MONDO_ROOTS = (f"{MONDO}:0000001", f"{MONDO}:0042489")

# MONDO:0700096 "human disease" asserts in_taxon NCBITaxon:9606 itself. write_mondo_taxa() fails the
# rule if this term doesn't come out as 9606, since that means UberGraph returned nothing usable.
MONDO_HUMAN_DISEASE = f"{MONDO}:0700096"
HUMAN_TAXON = "NCBITaxon:9606"

# The root of the NCBI Taxonomy, an ancestor of every other taxon, so never a term's most specific one.
# most_specific_taxa() uses that to notice missing ancestry.
ROOT_TAXON = "NCBITaxon:1"

# Renames whose target prefix depends on the CURIE's *local id*, not just its source prefix, keyed
# by the Babel prefix `config.yaml: disease_xref_prefixes` names. YAML cannot say "OMIM, unless the
# id starts with PS, in which case OMIM.PS", so the config states the common case and the exception
# lives here; norm() accepts either a replacement prefix or a callable taking the whole CURIE.
#
# GARD is a rename of the local id, not the prefix: sources write the registry's zero-padded form
# (GARD:0006038) and Babel standardizes on the unpadded one (GARD:6038). Every source that emits GARD
# xrefs must list `GARD: GARD` in its disease_xref_prefixes block to pick this up; a source that does
# not would reintroduce the padded/unpadded split (see src/datahandlers/gard.py, "Local-id form").
#
# ORPHANET (ORDO) adds `Orphanet_` to the local id as well as renaming the prefix: Biolink writes
# ORDO:Orphanet_558, where MONDO and HP write Orphanet:558 and DOID ORDO:558 (docs/sources/Orphanet/README.md).
LOCAL_ID_DEPENDENT_RENAMES = {
    OMIM: lambda curie: Text.omim_curie(Text.un_curie(curie)),
    GARD: normalize_gard_curie,
    ORPHANET: normalize_orphanet_curie,
}


def get_xref_prefix_map(source):
    """Return `config.yaml: disease_xref_prefixes[source]` as an `other_prefixes` map for `norm()`.

    Every target prefix is checked against src/prefixes.py (via `Text.prefixmap`, which is built
    from it) so a typo fails the build here, rather than renaming CURIEs into a namespace no ids
    file carries -- which `norm()` cannot detect and `glom()` happily merges through. A value listed
    in `LOCAL_ID_DEPENDENT_RENAMES` is swapped for its callable.
    """
    mapping = get_config()["disease_xref_prefixes"][source]
    known = set(Text.prefixmap.values())
    unknown = sorted({v for v in mapping.values() if v not in known})
    if unknown:
        raise ValueError(
            f"config.yaml: disease_xref_prefixes[{source}] renames to {unknown}, which src/prefixes.py "
            f"does not define. Add the constant there first, so the rename lands on a prefix Babel uses."
        )
    return {key: LOCAL_ID_DEPENDENT_RENAMES.get(value, value) for key, value in mapping.items()}


# Prefix groups that must never co-occur in a single clique. After glom, any clique that
# holds identifiers from two or more prefixes within a group is split: the first-listed
# prefix (and every identifier whose prefix is not in the group) stays in the clique, and
# each subsequent prefix's identifiers are peeled into their own clique. HP (human) and MP
# (mammalian) phenotypes are kept disjoint at the SMEs' request: a human phenotype clique
# must not absorb a mouse-phenotype identifier (and vice versa), even though UberGraph xrefs
# (e.g. HP↔MP, EFO↔MP, or transitively via MESH/SNOMED/MONDO) would otherwise merge them.
# HP is listed first so the existing human/disease clique is preserved and MP is the part
# that splits off. MP may still merge with non-HP disease ids (MONDO/MESH); only HP triggers
# a split. See docs/sources/MP/disjointness.md.
MUTUALLY_EXCLUSIVE_PREFIX_GROUPS = [[HP, MP]]

# Every spelling of a publication identifier a disease source might use as an xref target, upper-cased
# as Text.get_prefix_or_none() returns them: Babel's PMID, PMC and doi, plus "PMCID", the spelling
# publications.py writes for PubMed Central ids. An ignore_list fails open, so a spelling missing here
# would reach glom() as an equivalence; the analysis scripts in docs/sources/HP/pmid-xrefs/ and
# docs/sources/EFO/pmid-xrefs/ import this list rather than keeping their own, so what they count as a
# citation is what the build drops.
PUBLICATION_XREF_PREFIXES = [PMID.upper(), PMC.upper(), DOI.upper(), "PMCID"]

# EFO's direct xrefs to MP are dropped when building concords/EFO. EFO is a species-agnostic /
# human-leaning ontology, so an EFO phenotype term xref'd to an MP term is ambiguous: it may be
# human-scoped (which, like HP, must stay disjoint from MP) or genuinely mammalian, and we have
# no reliable signal to tell them apart. Per the SMEs' MP/HP disjointness request we therefore do
# not trust EFO->MP xrefs and remove them at the source. This is the EFO-source complement to the
# [HP, MP] post-glom split above (HP->MP is handled there); it is applied via
# efo.make_concords(..., excluded_target_prefixes=...). See docs/sources/MP/disjointness.md.
#
# EFO's xrefs to publications are dropped too, for a different reason: no such row is an equivalence.
# EFO cites the paper a term was curated from as a class-level hasDbXref, indistinguishable in the OWL
# from a mapping (EFO 3.95.0: EFO_0020008 "campesterol measurement" hasDbXref PMID:11432711;
# EFO_0011031 cites one paper as both PMID:31251335 and doi:10.1111/nmo.12871), and every concord row
# reaches glom() as "is the same as". They changed no clique when measured -- the overuse filter drops
# the papers several terms cite and write_compendium() drops the rest as unregistered -- but one paper
# that EFO and another disease source both cited would merge their cliques. HP's are dropped for the
# same reason (HP_XREF_IGNORE_PREFIXES, below). See docs/sources/EFO/pmid-xrefs/README.md.
EFO_EXCLUDED_XREF_PREFIXES = [MP, *PUBLICATION_XREF_PREFIXES]

# Target prefixes dropped from HP's UberGraph xrefs (build_sets()'s ignore_list, which matches
# upper-cased prefixes). The publication prefixes are there because nothing is equivalent to a
# publication except another publication: HP cites the papers a term was curated from as hasDbXref
# on its definition axioms, which UberGraph never reads, but hp.owl 2026-09-01 also puts 32 PMIDs on
# 21 classes themselves (HP_0032417 "Periglomerular fibrosis" hasDbXref PMID:32866505), and those
# reach concords/HP as equivalences. They merged no clique (docs/sources/HP/pmid-xrefs/README.md),
# but one paper HP and another disease source both cited would. "ICD" is a long-standing entry that
# matches nothing, since HP writes ICD10:/ICD9:/ICD0: (docs/sources/AGENTS.md); left as it was.
HP_XREF_IGNORE_PREFIXES = ["ICD", *PUBLICATION_XREF_PREFIXES]

# Target prefixes we accept from MP's UberGraph xrefs; every other target is dropped. MP uses
# oboInOwl:hasDbXref to mean "this phenotype is *about* that thing", not "is equivalent to it",
# so most of its xref targets are category errors: CL/MA/FMA are the cell or anatomical structure
# the abnormality occurs in (MP:0009873 "abnormal aorta tunica media morphology" -> MA:0002903
# "aorta tunica media"), GO is the process the phenotype perturbs (MP:0002998 "abnormal bone
# remodeling" -> GO:0046849 "bone remodeling"), NBO is a behavior, NLX a cell type, and
# Fyler/PMID/http(s) are registry codes, citations and Wikipedia links. What survives:
#   HP    - genuine phenotype equivalences (the [HP, MP] split above still separates them).
#   MGI   - MGI phenotype-slim terms, the same kind of thing as the MP term.
#   MPATH - mouse pathology lesions, phenotype-shaped.
#   UMLS  - phenotype concepts, and a prefix the disease compendia actually carry.
# This is an allowlist rather than an ignore_list so that a namespace MP newly starts emitting is
# rejected by default and surfaces as a review decision instead of a silent regression. Matched
# against Text.get_prefix_or_none(), which upper-cases, hence "MPATH" (no prefixes.py constant
# exists for it; Babel does not ingest MPATH). See docs/sources/MP/mappings.md.
MP_XREF_ALLOWED_PREFIXES = [HP, MGI, "MPATH", UMLS]

# DOID's ICD target prefixes. An ICD code names a disease *family*, never one disease: DOID:2476
# "hereditary spastic paraplegia" carries ICD10:G11.4, and so does every one of its 60 subtypes, so
# glom() fused 61 mutually exclusive diseases into one 223-identifier clique. These are the
# post-norm() spellings (ICD10, not ICD10CM); DOID emits 5 ICD11 rows.
#
# They are NOT excluded categorically. Of 6,425 ICD rows only 1,584 sit on a target claimed by 2+
# DOID terms; the other 4,841 are 1:1 and many are plainly right (ICD10:A01.0 "Typhoid fever" ->
# DOID:13258 "typhoid fever"). Dropping the namespace outright deleted all 4,841 to suppress the
# 1,584. Instead OVERUSE_FILTERED_CONCORDS scopes remove_overused_xrefs to exactly these prefixes:
# the four merge engines go (ICD10:H90.3 with 134 subjects, H35.5 with 107, G11.4 with 60, G60.0
# with 58) and the 1:1 rows stay. The objection that a 1:1 code today could fuse a subtype DOID adds
# tomorrow is handled by construction -- the filter recounts every build, so the row goes the day a
# second subtype cites it. See docs/sources/DOID/mappings.md.
DOID_ICD_XREF_PREFIXES = [ICD10, ICD9, ICD0, ICD11]

# Concord file basenames whose pair stream is filtered through remove_overused_xrefs before glom,
# mapped to the target prefixes the filter may drop (None = every namespace, the original
# behaviour). Other concord sources are trusted as-is. MONDO/HP/EFO/MP are unscoped because their
# UberGraph xrefs have the "one xref target claimed by many source ids" failure mode across the
# board; DOID is scoped to ICD and GARD because those are the only namespaces of its xrefs where
# being claimed twice reliably means the mapping is wrong -- MESH:D010195 "Pancreatitis" is
# legitimately claimed by both DOID:4989 "pancreatitis" and DOID:2913 "acute pancreatitis", and an
# unscoped filter would discard the correct mapping along with the too-broad one.
#
# GARD joins DOID's list because a registry term names one rare disease, so two DOID terms citing
# it is the ICD family-code failure in miniature. 12 of DOID's 2,196 distinct GARD targets are
# claimed twice: GARD:625 fuses DOID:0051080 "Alport syndrome 3B" with DOID:0110033 "Alport
# syndrome 2", and GARD:7674 pulls DOID:0060160 "childhood spinal muscular atrophy" out of its
# MONDO clique. MONDO's own mapping (MONDO_GARD) still places every one of the 12 in its proper
# clique, so the filter costs nothing -- and it makes DOID:0061030 "hemophilia"'s typo GARD:0418 ->
# GARD:418 "Essential pentosuria" (claimed by DOID:0111258 too) a no-op; see src/datahandlers/gard.py.
#
# MONDO_GARD is MONDO's hasDbXref mapping to GARD, taken without a bad-xrefs file. It is 1:1 today
# (tests/pipeline/test_mondo_gard.py), but MONDO is a unique prefix, so a future release mapping one
# GARD id to two MONDO terms would make glom() hand the id to whichever row sorts first with no
# error. Routing it through the filter turns that into "neither claims it" -- the id then reaches
# its clique only through DOID, or stays a single-identifier clique -- instead of a silent wrong
# merge. The file is deduplicated when written (build_disease_obo_relationships), which matters
# here: the filter counts rows, so a pair written once per MONDO root would count as overused.
OVERUSE_FILTERED_CONCORDS = {
    "MONDO": None,
    "HP": None,
    "EFO": None,
    "MP": None,
    "DOID": DOID_ICD_XREF_PREFIXES + [GARD],
    f"{MONDO}_{GARD}": [GARD],
}

# Per-source bad-xref files used when build_compendium is called without explicit
# badxrefs (e.g. by the source-impact report CLI). The Snakemake call site still
# passes its own explicit dict so production behaviour is unchanged. Anchored at the repo
# root because the CLI, unlike Snakemake, need not run from there.
#
# A new prefix's key must be added HERE and in the `disease_compendia` rule's explicit dict
# (src/snakefiles/diseasephenotype.snakefile). A prefix missing from whichever dict was actually
# passed in simply never filters anything; a key that matches no concord basename (a typo, or the
# two dicts drifting apart) is caught by the guard in compute_cliques_for_impact_report().
DEFAULT_BAD_XREFS = {
    "DOID": str(get_repo_root() / "input_data/doid_badxrefs.txt"),
    "EFO": str(get_repo_root() / "input_data/efo_badxrefs.txt"),
    "HP": str(get_repo_root() / "input_data/badHPx.txt"),
    "MONDO": str(get_repo_root() / "input_data/mondo_badxrefs.txt"),
    "MP": str(get_repo_root() / "input_data/mp_badxrefs.txt"),
    "UMLS": str(get_repo_root() / "input_data/umls_badxrefs.txt"),
}

# MONDO_close lives in the same intermediate concords/ directory as ordinary concord
# files but is fed to glom() as `close={MONDO: ...}` rather than as a pair stream.
# When discovering inputs from disk (impact-report CLI) we have to recognise it by
# name and pull it out of the iterated list.
MONDO_CLOSE_BASENAME = "MONDO_close"

# UMLS_followers (umls.write_follower_concord()) pairs each unclaimed Finding CUI with the HP term whose preferred term
# it holds, then each CUI the disease pipeline does not claim with its MedDRA codes. It too is recognised by name and
# kept out of the iterated list: attach_followers() adds its CUIs and codes to the cliques their anchors reach through
# other concords, after every concord has been glommed, rather than glomming its rows.
UMLS_FOLLOWERS_BASENAME = "UMLS_followers"

# HP_SNOMEDCT (build_hp_snomedct_concord()) pairs HP terms with the SNOMED CT codes HP's releases no longer carry. It is
# recognised by name and attached like UMLS_followers (attach_hp_snomedct()), never glommed. Glommed, as HP's own xrefs
# were until HP 2026-09-01, its rows joined 157 cliques and split 174 more over the 2026-12-02 disease inputs. The
# splits come from order: glom() skips any row that would put two HP terms in one clique, and these rows, read right
# after concords/HP, tie each code to an HP term before MONDO and UMLS are read, so a later row that would have joined a
# clique's members to their usual HP term is the one skipped, and they gather around another. 131 of those 331 changes
# were not in 2026jul22, among them HP:0100503 "Decreased circulating vitamin B1 concentration" joining MONDO:0006676
# "beriberi". Attached, a code joins its HP term's clique only where no other concord has placed it, which keeps every
# code that would otherwise be in no clique and changes no clique beyond that. docs/sources/HP/lost-xrefs/README.md has
# the measurements.
HP_SNOMEDCT_BASENAME = "HP_SNOMEDCT"

# The semantic types write_umls_ids() leaves out (A2.2 Finding, A2.2.1 Laboratory or Test Result; see the comment
# there) whose CUIs may still join the clique of the HP term whose preferred term UMLS files under them
# (build_disease_umls_followers(), #1493). A CUI qualifies only if these are its only semantic types, because no other
# pipeline's ids file claims T033 or T034. (In UMLS 2026AA no T033 or T034 CUI has any other semantic type.) That
# doesn't keep such a CUI out of every other compendium: a concord not built from an ids file can still name it
# (DrugCentral in chemicals, the UMLS_UniProtKB mapping in protein; umls.read_cuis_owned_elsewhere()), and the disease
# build can't see those. None of the 8,655 CUIs attached with UMLS 2026AA is in another compendium of 2026jul22
# (docs/sources/UMLS/meddra-follows-cui/, "Attached CUIs in other compendia"); one that appears is listed in
# reports/duckdb/duplicate_curies.tsv. A Finding that stands for an HP term is most likely misplaced in the other
# compendium, so look there first.
UNCLAIMED_FINDING_TUIS = frozenset({"T033", "T034"})


def write_obo_ids(irisandtypes, outfile, exclude=()):
    order = [DISEASE, PHENOTYPIC_FEATURE]
    obo.write_obo_ids(irisandtypes, outfile, order, exclude=exclude)


def write_ncit_ids(outfile):
    disease_id = f"{NCIT}:C2991"
    phenotypic_feature_id = f"{NCIT}:C3367"
    write_obo_ids([(disease_id, DISEASE), (phenotypic_feature_id, PHENOTYPIC_FEATURE)], outfile)


def write_mondo_ids(outfile):
    write_obo_ids([(root, DISEASE) for root in MONDO_ROOTS], outfile)


# The roots of EFO's phenotype and disease classes in efo.owl, in the order write_efo_ids() types a class under
# several of them. EFO's own disease root, EFO:0000408 "disease", was deprecated in EFO 3.88.0 and "replaced by Mondo
# term MONDO_0000001"; EFO now files its disease classes under its copy of MONDO:0000001 and MONDO:0042489 "disease
# susceptibility", the roots write_mondo_ids() uses. Walking from EFO:0000408 reached only that deprecated class, so
# no EFO disease class was ingested (1,111 in EFO 3.95.0, 1,088 of them in no 2026jul22 compendium).
# The phenotype roots come first so that the 13 classes under both (EFO:0003895 "epistaxis") keep the
# PhenotypicFeature type and the xref fallback of EFO_EXACT_MATCH_ONLY_TYPES they had before the disease roots were
# walked; typed Disease, they lost those xrefs and three of them left the HP and MONDO cliques they were in.
# docs/sources/EFO/README.md has the counts and the script that regenerates them.
#
# The measurement root's classes ("body mass index", "HDL cholesterol measurement") are GWAS Catalog traits rather
# than phenotypes, so they are typed biolink:ClinicalFinding, which Biolink describes as "broad enough to tag clinical
# lab measurements and other biological attributes taken as 'clinical traits' with some statistical score, for
# example, a p value in genetic associations". It is a subclass of PhenotypicFeature, so they still answer a query
# for one, and it registers EFO. #569 moved UMLS's "Finding" and "Laboratory or Test Result" off PhenotypicFeature for
# the same reason. classify_disease_clique() keeps a clique that holds one of them PhenotypicFeature when a member's
# prefix isn't registered for ClinicalFinding. docs/sources/EFO/measurement/ has examples and the counts.
EFO_ID_ROOTS = [
    ("EFO:0000651", PHENOTYPIC_FEATURE),  # phenotype
    ("EFO:0001444", CLINICAL_FINDING),  # measurement
    (f"{MONDO}:0000001", DISEASE),
    (f"{MONDO}:0042489", DISEASE),
]


def write_efo_ids(owlfile, outfile):
    """Write ids/EFO: every EFO class under one of EFO_ID_ROOTS in efo.owl, typed by the first root that reaches it."""
    efo.make_ids(EFO_ID_ROOTS, owlfile, outfile)


def write_hp_ids(outfile):
    # Phenotype
    phenotype_id = "HP:0000118"
    write_obo_ids([(phenotype_id, PHENOTYPIC_FEATURE)], outfile)


def write_mp_ids(outfile):
    """Collect MP (Mammalian Phenotype Ontology) identifiers from UberGraph.

    MP is a standard rdfs:subClassOf hierarchy rooted at MP:0000001, so the default
    subClassOf walk (write_obo_ids, same as write_hp_ids) reaches every term. Every MP
    term is typed as PhenotypicFeature.
    """
    root = DISEASE_OBO_SOURCES[MP]["root"]
    biolink_type = DISEASE_OBO_SOURCES[MP]["type"]
    write_obo_ids([(root, biolink_type)], outfile)


def write_phenotype_taxa(idfile, taxon, outfile):
    """Write a ``babel_downloads/<PREFIX>/taxa`` file assigning a fixed taxon to every
    identifier in a phenotype ontology's ids file.

    HP and MP terms are inherently taxon-scoped: every HP term we ingest describes a human
    (NCBITaxon:9606) phenotype and every MP term a mammalian (NCBITaxon:40674) phenotype.
    Rather than re-walk the ontology, we read the already-built ids file (the authoritative
    set of identifiers Babel ingests for that prefix, ``CURIE\\tbiolink:Type`` per row) so the
    taxa file covers exactly those CURIEs and never drifts from what lands in the compendia.
    TaxonFactory then reads this file to populate each identifier's ``t`` field; a clique that
    mixes HP and MP members ends up with both taxa via the per-clique union in write_compendium.

    :param idfile: path to the prefix's ids file (``CURIE\\tbiolink:Type`` rows)
    :param taxon: the NCBITaxon CURIE to assign to every identifier (e.g. ``"NCBITaxon:9606"``)
    :param outfile: path to the taxa file to write (``CURIE\\tNCBITaxon:NNNN`` rows)
    """
    if not taxon.startswith("NCBITaxon:"):
        raise ValueError(f"Phenotype taxon must be an NCBITaxon CURIE, got {taxon!r}")
    with open(idfile) as inf, open(outfile, "w") as outf:
        for line in inf:
            stripped = line.strip()
            if not stripped:
                continue
            curie = stripped.split("\t", maxsplit=1)[0]
            outf.write(f"{curie}\t{taxon}\n")


def most_specific_taxa(taxa, ancestors):
    """Drop every taxon in ``taxa`` that is an ancestor of another taxon in ``taxa``.

    UberGraph's in_taxon closure gives a horse disease every taxon from ``NCBITaxon:9796`` (horse)
    up to ``NCBITaxon:1``; this keeps the horse. Two taxa neither of which contains the other are
    both kept. In MONDO that only happens when a term inherits a second species through a wrong
    ``is_a``, which pick_mondo_taxa() resolves before this runs.

    Raises if NCBITaxon:1 would be kept beside another taxon: it contains them all, so the ancestry must be
    missing, and the term would be tagged with its whole lineage. The check is not "every taxon has ancestors"
    because UberGraph has none for a few real ones (NCBITaxon:1167295, the only taxon of MONDO:7770190).

    :param taxa: a set of NCBITaxon CURIEs for one term
    :param ancestors: {taxon CURIE -> set of its ancestor CURIEs}, from UberGraph.get_taxon_ancestors()
    :return: the subset of ``taxa`` with no descendant in ``taxa``
    """
    implied = set()
    for taxon in taxa:
        if taxon not in ancestors:
            raise ValueError(f"No ancestry loaded for {taxon}; cannot tell whether it is the most specific taxon.")
        implied |= ancestors[taxon]
    specific = set(taxa) - implied
    if ROOT_TAXON in specific and len(specific) > 1:
        raise ValueError(f"{ROOT_TAXON} is an ancestor of no taxon in {sorted(specific)}; their ancestry is missing.")
    return specific


def fetch_mondo_taxa(uber):
    """Fetch what pick_mondo_taxa() needs from UberGraph, under every root in MONDO_ROOTS.

    :return: ``(inherited, asserted, ancestors)``: {CURIE -> taxa} from the redundant graph
        (inherited from superclasses, taxon side closed), {CURIE -> taxa} the term states itself, and
        {taxon -> ancestor taxa} for every taxon in either.
    """
    inherited = defaultdict(set)
    asserted = defaultdict(set)
    for root in MONDO_ROOTS:
        for curie, taxa in uber.get_subclasses_and_taxa(root).items():
            inherited[curie] |= taxa
        for curie, taxa in uber.get_subclasses_and_taxa(root, asserted_only=True).items():
            asserted[curie] |= taxa
    every_taxon = {taxon for taxa in (*inherited.values(), *asserted.values()) for taxon in taxa}
    return dict(inherited), dict(asserted), uber.get_taxon_ancestors(every_taxon)


def pick_mondo_taxa(inherited, asserted, ancestors):
    """Return {CURIE -> most specific taxa} for every MONDO term that has a taxon.

    A term that states a taxon itself gets that taxon, and anything it inherits is ignored; a term
    that states none gets the most specific of its inherited taxa. The override exists for MONDO
    curation errors: MONDO:7770508 "Arnold-Chiari malformation, zebu cattle" and MONDO:7770519
    "Arnold-Chiari malformation, domestic cat" are both ``is_a`` MONDO:1012741 "Chiari-like
    malformation, dog", so without it each would also be tagged dog. Against UberGraph on 2026-11-30
    those two are the only terms it changes (docs/sources/MONDO/scripts/analyze_taxa.py).

    :param inherited: {CURIE -> taxa} from UberGraph.get_subclasses_and_taxa()
    :param asserted: {CURIE -> taxa} from UberGraph.get_subclasses_and_taxa(asserted_only=True)
    :param ancestors: {taxon -> ancestor taxa} covering every taxon in both
    """
    return {
        curie: most_specific_taxa(asserted.get(curie) or inherited[curie], ancestors)
        for curie in inherited.keys() | asserted.keys()
    }


def write_mondo_taxa(idfile, outfile):
    """Write ``babel_downloads/MONDO/taxa`` from MONDO's own ``RO:0002162`` "in taxon" assertions.

    Unlike HP and MP, MONDO is not taxon-scoped as a whole, so no single taxon fits every term.
    MONDO asserts one itself: everything under "human disease" (MONDO:0700096) is in_taxon
    NCBITaxon:9606, and the species-specific terms under "non-human animal disease" (MONDO:0005583)
    name their species ("syringomyelia, horse" is NCBITaxon:9796). Each term gets the taxa
    pick_mondo_taxa() chooses: its own if it states any, else the most specific it inherits.

    Terms MONDO gives no taxon get no row, and that is deliberate rather than a gap to fill: the
    roots ("disease", "non-human animal disease") apply to any species; most species' own grouping
    classes ("dog disease", "horse disease") have no taxon in MONDO, though "bird disease" does; the
    generic "<disorder>, non-human animal" terms name no species; and the "disease susceptibility"
    branch (MONDO:0042489) sits outside "human disease" in MONDO's hierarchy. Babel does not add a
    taxon MONDO does not state.

    Only CURIEs in ``idfile`` (the built ``ids/MONDO``) are written, so the file covers exactly the
    identifiers that reach the compendia.

    Raises rather than writing a wrong or short file when UberGraph's answer is unusable: no asserted
    taxa at all; a stated taxon missing from the redundant graph, which holds everything the
    non-redundant one does; no term that gets NCBITaxon:9606 by inheritance alone, as most human
    diseases do; "human disease" not coming out as NCBITaxon:9606; or missing taxon ancestry
    (most_specific_taxa()). "Human disease" alone proves little, since it states its own taxon and so
    comes out right even if nothing was inherited. An answer shorter than UberGraph's own count already
    raises in src/ubergraph.py. Raising lets the rule's ``retries`` try again; a short file would build
    a compendium with MONDO's taxa silently missing.

    :param idfile: path to the MONDO ids file (``CURIE\\tbiolink:Type`` rows)
    :param outfile: path to the taxa file to write (``CURIE\\tNCBITaxon:NNNN`` rows)
    """
    with open(idfile) as inf:
        mondo_ids = {line.split("\t", maxsplit=1)[0] for line in inf if line.strip()}

    inherited, asserted, ancestors = fetch_mondo_taxa(UberGraph())
    if not asserted:
        raise RuntimeError("UberGraph returned no in_taxon assertions on any MONDO term; refusing to write MONDO taxa.")
    lacking = sorted(curie for curie, taxa in asserted.items() if not taxa <= inherited.get(curie, set()))
    if lacking:
        raise RuntimeError(
            f"UberGraph's redundant graph lacks a taxon that {len(lacking):,} MONDO terms state themselves (such as "
            f"{lacking[0]}); its inherited taxa look incomplete, so MONDO taxa were not written."
        )
    term_taxa = pick_mondo_taxa(inherited, asserted, ancestors)
    if term_taxa.get(MONDO_HUMAN_DISEASE) != {HUMAN_TAXON}:
        raise RuntimeError(
            f"{MONDO_HUMAN_DISEASE} 'human disease' got taxa {term_taxa.get(MONDO_HUMAN_DISEASE)}, not "
            f"{{'{HUMAN_TAXON}'}}; UberGraph's answer looks incomplete, so MONDO taxa were not written."
        )
    if not any(HUMAN_TAXON in inherited[curie] for curie in inherited.keys() - asserted.keys()):
        raise RuntimeError(
            f"No MONDO term inherits {HUMAN_TAXON} from a superclass, though most human diseases should; "
            "UberGraph's inherited taxa look incomplete, so MONDO taxa were not written."
        )

    taxed = sorted(mondo_ids & term_taxa.keys())
    rows = 0
    with open(outfile, "w") as outf:
        for curie in taxed:
            for taxon in sorted(term_taxa[curie]):
                outf.write(f"{curie}\t{taxon}\n")
                rows += 1
    logger.info(f"Wrote {rows:,} MONDO taxa rows for {len(taxed):,} of {len(mondo_ids):,} MONDO ids")


def write_omim_ids(infile, outfile):
    with open(infile) as inf, open(outfile, "w") as outf:
        for line in inf:
            if line.startswith("#"):
                continue
            chunks = line.split("\t")
            if "phenotype" in chunks[1]:
                outf.write(f"{OMIM}:{chunks[0]}\t{DISEASE}\n")


def write_mesh_ids(outfile, mesh_registry):
    """Write the disease ids/MESH. Which trees disease takes (and why C02 and C03 aren't among them) is declared
    in its section of src/datahandlers/mesh/tree_numbers.py. Records with an NCBI Taxon registry number in
    mesh_registry (rule get_mesh_registry's TSV) are left to taxon, whatever tree they are in; mesh.write_ids()
    decides that (#1240).
    """
    mesh.write_pipeline_ids("disease", outfile, mesh_registry)


def write_umls_ids(mrsty, outfile, badumlsfile, *, umls_labels, mesh_ownership=None):
    """Select the UMLS CUIs the disease/phenotype pipeline claims by semantic type, minus ``badumls``.

    ``mesh_ownership`` (the umls_mesh_ownership rule's output) makes a CUI follow its MeSH descriptor
    (umls.apply_mesh_ownership): a CUI another pipeline owns is dropped here and a CUI this pipeline owns is added.
    """
    badumls = umls.read_cui_blocklist(badumlsfile)
    # Disease
    # B2.2.1.2.1 Disease or Syndrome
    # A1.2.2.1 Congenital Abnormality
    # A1.2.2.2 Acquired Abnormality
    # B2.3 Injury or Poisoning
    # B2.2.1.2 Pathologic Function
    # B2.2.1.2.1.1 Mental or Behavioral Dysfunction
    # B2.2.1.2.2 Cell or Molecular Dysfunction
    # A1.2.2 Anatomical Abnormality
    # B2.2.1.2.1.2 Neoplastic Process
    umlsmap = {
        x: DISEASE
        for x in [
            "B2.2.1.2.1",
            "A1.2.2.1",
            "A1.2.2.2",
            "B2.3",
            "B2.2.1.2",
            "B2.2.1.2.1.1",
            "B2.2.1.2.2",
            "A1.2.2",
            "B2.2.1.2.1.2",
        ]
    }
    # A2.2 Finding (T033) and A2.2.1 Laboratory or Test Result (T034) are deliberately NOT mapped
    # here. "Finding" is far too broad to be a phenotypic feature -- it globs in things like
    # "Negative" and pulls nonsense into e.g. the Alzheimer node -- and a lab/test result is a
    # clinical finding rather than a generic phenotype. Instead of claiming them as
    # PhenotypicFeature, we let any such concept that is not otherwise connected to a disease or
    # phenotype clique fall through to the leftover UMLS compendium, where STY_OVERRIDES re-types
    # it (T033 -> biolink:Phenomenon, T034 -> biolink:ClinicalFinding). See
    # src/createcompendia/leftover_umls.py and https://github.com/NCATSTranslator/Babel/issues/569.
    # One exception: a CUI holding an HP term's preferred term joins that term's clique without being
    # claimed (UNCLAIMED_FINDING_TUIS, build_disease_umls_followers()).
    #
    # A2.2.2 Sign or Symptom (T184) genuinely is a phenotypic feature, so it stays.
    umlsmap["A2.2.2"] = PHENOTYPIC_FEATURE
    # A2.3 Organism Attribute
    # Includes things like "Age" which will merge with EFOs
    umlsmap["A2.3"] = PHENOTYPIC_FEATURE
    umls.write_umls_ids(
        mrsty,
        umlsmap,
        outfile,
        blocklist_umls_ids=badumls,
        umls_labels=umls_labels,
        mesh_ownership=mesh_ownership,
        pipeline="disease",
    )


def write_mondo_concord(filename, set_type, **build_sets_kwargs):
    """Write one of MONDO's concords by walking every root in MONDO_ROOTS, with each row written once.

    About 260 terms, "tuberous sclerosis" among them, are under both roots, so each walk returns them.
    Written twice, every mapping they have would be dropped: remove_overused_xrefs() counts rows, and
    reads a doubled one as a target that two MONDO terms claim (#1054). Rows keep the order they are
    first seen in, which build_sets() makes the same in every build.

    :param filename: the concord file to write.
    :param set_type: what build_sets() should read: "exact", "close" or "xref".
    :param build_sets_kwargs: passed to build_sets() for every root.
    """
    buffer = io.StringIO()
    for root in MONDO_ROOTS:
        build_sets(root, {MONDO: buffer}, set_type=set_type, **build_sets_kwargs)
    buffer.seek(0)
    with open(filename, "w") as outfile:
        outfile.writelines(dict.fromkeys(buffer))


def build_disease_obo_relationships(outdir, metadata_yamls):
    # Create the equivalence pairs
    with open(f"{outdir}/{HP}", "w") as outfile:
        other_prefixes = get_xref_prefix_map(HP)
        build_sets(
            f"{HP}:0000118",
            {HP: outfile},
            ignore_list=HP_XREF_IGNORE_PREFIXES,
            other_prefixes=other_prefixes,
            set_type="xref",
        )

    write_concord_metadata(
        metadata_yamls["HP"],
        name="build_disease_obo_relationships()",
        sources=[{"type": "UberGraph", "name": "HP"}],
        description=f"ubergraph.build_sets() of {HP}:0000118 with other_prefixes {other_prefixes}, "
        f"ignoring target prefixes {HP_XREF_IGNORE_PREFIXES}",
        concord_filename=f"{outdir}/{HP}",
    )

    mondo_prefixes = get_xref_prefix_map(MONDO)
    write_mondo_concord(f"{outdir}/{MONDO}", "exact", other_prefixes=mondo_prefixes)

    write_concord_metadata(
        metadata_yamls["MONDO"],
        name="build_disease_obo_relationships()",
        sources=[{"type": "UberGraph", "name": "MONDO"}],
        description=f"ubergraph.build_sets() (exact) of {' and '.join(MONDO_ROOTS)}, including ORPHANET prefixes",
        concord_filename=f"{outdir}/{MONDO}",
    )

    write_mondo_concord(f"{outdir}/{MONDO}_close", "close", other_prefixes=mondo_prefixes)

    write_concord_metadata(
        metadata_yamls["MONDO_close"],
        name="build_disease_obo_relationships()",
        sources=[{"type": "UberGraph", "name": "MONDO"}],
        description=f"ubergraph.build_sets() (close matches) of {MONDO}:0000001 and {MONDO}:0042489, including ORPHANET prefixes",
        concord_filename=f"{outdir}/{MONDO}_close",
    )

    # MONDO's GARD mappings are the one hasDbXref exception in this build. MONDO asserts all
    # ~15,930 of them as oboInOwl:hasDbXref and *none* as skos:exactMatch/closeMatch, so the two
    # concords above see none of them -- and GARD, being a registry rather than an ontology,
    # asserts no mappings of its own. Without this file 98% of GARD lands in single-identifier
    # cliques that duplicate concepts MONDO already names, which is exactly the split-clique
    # outcome an ingest is supposed to avoid (see docs/AddingNewSources.md, "Prefer joining an
    # existing clique").
    #
    # It gets its own concord rather than being folded into MONDO's, and the allowlist is
    # fail-closed at exactly one prefix, because MONDO's *other* hasDbXref targets are emphatically
    # not equivalences -- an unrestricted pass would merge on ICD/MEDDRA family codes the way
    # DOID's did (#1031). Keeping it separate puts the exception in `disease_concords` where a
    # reviewer sees it, and lets it be filtered or dropped without touching MONDO's exact matches.
    # The mapping is 1:1 in both directions today (tests/pipeline/test_mondo_gard.py checks the
    # real concord); OVERUSE_FILTERED_CONCORDS drops any GARD id a future MONDO release maps
    # twice, so that property is enforced at build time and not only in a pipeline test.
    #
    # MONDO writes GARD in the registry's zero-padded form (GARD:0022702); `mondo_prefixes` carries
    # the GARD -> normalize_gard_curie rename that strips it (LOCAL_ID_DEPENDENT_RENAMES), without
    # which these would not join DOID's unpadded xrefs or GARD's own ids file. See
    # docs/sources/MONDO/README.md.
    write_mondo_concord(f"{outdir}/{MONDO}_{GARD}", "xref", other_prefixes=mondo_prefixes, allowed_prefixes={GARD})

    write_concord_metadata(
        metadata_yamls[f"{MONDO}_{GARD}"],
        name="build_disease_obo_relationships()",
        sources=[{"type": "UberGraph", "name": "MONDO"}],
        description=(
            "ubergraph.build_sets() (oboInOwl:hasDbXref) of MONDO:0000001 and MONDO:0042489, "
            f"restricted to target prefix {GARD} and unpadded by gard.normalize_gard_curie(). "
            "MONDO asserts its GARD mappings only as hasDbXref, never as skos:exactMatch, so they "
            "are invisible to the MONDO/MONDO_close concords; every other hasDbXref target is "
            "deliberately excluded. Rationale and the excluded namespaces: "
            "docs/sources/MONDO/README.md"
        ),
        url="https://github.com/NCATSTranslator/Babel/blob/main/docs/sources/MONDO/README.md",
        concord_filename=f"{outdir}/{MONDO}_{GARD}",
    )

    # MP cross-references. Standard subClassOf walk from the MP root. Most of MP's declared
    # xrefs point at anatomy, processes or citations rather than equivalent phenotypes, so only
    # the MP_XREF_ALLOWED_PREFIXES targets are kept. SSSOM-derived MP↔HP mappings are
    # intentionally not loaded here — see docs/sources/MP/mappings.md.
    mp_root = DISEASE_OBO_SOURCES[MP]["root"]
    with open(f"{outdir}/{MP}", "w") as outfile:
        build_sets(mp_root, {MP: outfile}, set_type="xref", allowed_prefixes=MP_XREF_ALLOWED_PREFIXES)

    write_concord_metadata(
        metadata_yamls[MP],
        name="build_disease_obo_relationships()",
        sources=[{"type": "UberGraph", "name": MP}],
        description=f"ubergraph.build_sets() (xref) of {mp_root}, "
        f"restricted to target prefixes {MP_XREF_ALLOWED_PREFIXES}",
        concord_filename=f"{outdir}/{MP}",
    )


def build_hp_snomedct_concord(
    curated_sssom, legacy_obo, hp_idfile, outfile, metadata_yaml, *, anatomy_concords, curated_url, legacy_url
):
    """Write the HP_SNOMEDCT concord: each HP term's SNOMED CT concepts, which HP's own releases no longer carry.

    HP 2026-09-01 removed its SNOMED CT xrefs, so concords/HP, read from UberGraph, has none (#1203). This takes
    them from the two pinned files src/datahandlers/hp.py reads:

    * An HP term the curated HPO-SNOMED CT set covers gets only that set's exactMatch rows, written with the
      predicate skos:exactMatch. That includes getting none at all, when its curators mapped the term only as
      broad, narrow or close, or found no SNOMED CT concept for it: they reviewed the term, so HP's older xref
      isn't used to fill the gap.
    * Every other HP term gets its HP 2026-06-23 xrefs, written with the predicate oboInOwl:hasDbXref, except
      those naming a code the curated set gives another HP term as an exactMatch. Kept, such an xref would have
      two HP terms claim the code, and the overuse filter in attach_hp_snomedct() would drop the curated row
      along with it, so an unreviewed xref would undo a reviewed one. HP 2026-06-23 has 15 such codes, among
      them SNOMEDCT:2829000, curated for HP:0004762 and an older xref of HP:0011724.

    Only HP terms in today's ids/HP get rows, so a term HP has obsoleted or moved out of HP:0000118 since then
    doesn't come back. The rows are attached rather than glommed, with HP's bad xrefs and overuse filter
    (attach_hp_snomedct(); HP_SNOMEDCT_BASENAME says why).

    A row naming a SNOMED CT code that any of ``anatomy_concords`` names is left out too, whichever file gave it.
    SNOMED CT has no ids file in any pipeline, so attach_hp_snomedct() can't tell that anatomy has the code, and
    attaching it would put one identifier in two compendia (docs/sources/CrossPipelineVocabularies.md). Anatomy
    keeps the code because these are body structures that HP terms name, as HP 2026-06-23 gives HP:0002697
    "Parietal foramina" the xref SNOMEDCT:11240000 "Structure of parietal foramen". Every anatomy concord is read,
    not only its UMLS one, so that a SNOMED CT xref an anatomy ontology contributes counts too.
    """
    curated, covered = hp.read_curated_snomed(curated_sssom)
    legacy = hp.read_legacy_snomed(legacy_obo)
    with open(hp_idfile) as inf:
        hp_ids = {line.split("\t", maxsplit=1)[0].strip() for line in inf if line.strip()}

    rows = set()
    not_in_ids_hp = 0
    for term, codes in curated.items():
        if term in hp_ids:
            rows.update((term, "skos:exactMatch", code) for code in codes)
        else:
            not_in_ids_hp += len(codes)
    # Taken from the rows kept, so that a curated term no longer in ids/HP doesn't cost another term its xref.
    curated_codes = {code for _term, _predicate, code in rows}
    curated_elsewhere = 0
    for term, codes in legacy.items():
        if term in covered:
            continue
        if term not in hp_ids:
            not_in_ids_hp += len(codes)
            continue
        for code in codes:
            if code in curated_codes:
                curated_elsewhere += 1
            else:
                rows.add((term, "oboInOwl:hasDbXref", code))
    anatomy_codes = read_snomedct_codes(anatomy_concords)
    kept = sorted(row for row in rows if row[2] not in anatomy_codes)
    with open(outfile, "w") as outf:
        for row in kept:
            outf.write("\t".join(row) + "\n")

    write_concord_metadata(
        metadata_yaml,
        name="build_hp_snomedct_concord()",
        sources=[
            {"type": "SSSOM", "name": "Monarch HPO-SNOMED CT mappings", "url": curated_url},
            {"type": "OBO", "name": "HP 2026-06-23", "url": legacy_url},
        ],
        description="HP terms' SNOMED CT concepts: the curated set's exactMatches for the HP terms it covers, and HP "
        "2026-06-23's SNOMED CT xrefs for the rest, less those naming a code the curated set gives another term, "
        "limited to the HP terms in ids/HP and to codes no anatomy concord names",
        concord_filename=outfile,
        counts={
            "hp_terms_covered_by_curated_set": len(covered),
            "rows_not_in_ids_hp": not_in_ids_hp,
            "legacy_rows_naming_a_curated_code": curated_elsewhere,
            "rows_naming_an_anatomy_code": len(rows) - len(kept),
        },
    )


def read_snomedct_codes(concord_paths):
    """Return every SNOMED CT CURIE named, as subject or object, in any of the given concord files."""
    codes = set()
    for concord_path in concord_paths:
        for subject, _predicate, obj in read_concords(concord_path):
            codes.update(curie for curie in (subject, obj) if prefix_or_whole(curie) == SNOMEDCT)
    return codes


# EFO's disease classes (the MONDO roots in EFO_ID_ROOTS) are concorded through their exactMatches only, never their
# oboInOwl:hasDbXref xrefs. Those xrefs are curation notes, not equivalences (docs/sources/AGENTS.md, "An OBO
# hasDbXref is not an equivalence"): concording them changed 697 Disease cliques in a local build and carried whole
# cliques into broader or unrelated ones, such as UMLS:C0014571 "Epiphyses, Slipped" into HP:0008441 "Herniation of
# intervertebral nuclei". A disease class no concord places is joined to an identically labelled identifier by
# build_efo_label_concord() where it can be, and is otherwise a clique of its own. Phenotype and measurement classes
# keep the xref fallback they always had.
EFO_EXACT_MATCH_ONLY_TYPES = [DISEASE]


def build_disease_efo_relationships(owlfile, idfile, outfile, metadata_yaml):
    efo.make_concords(
        owlfile,
        idfile,
        outfile,
        provenance_metadata=metadata_yaml,
        excluded_target_prefixes=EFO_EXCLUDED_XREF_PREFIXES,
        exact_match_only_types=EFO_EXACT_MATCH_ONLY_TYPES,
    )


def build_disease_umls_relationships(mrconso, idfile, outfile, omimfile, ncitfile, metadata_yaml):
    # UMLS contains xrefs between a disease UMLS and a gene OMIM. So here we are saying: if you are going to link to
    # an omim identifier, make sure it's a disease omim, not some other thing.
    good_ids = {}
    for prefix, prefixidfile in [(OMIM, omimfile), (NCIT, ncitfile)]:
        good_ids[prefix] = set()
        with open(prefixidfile) as inf:
            for line in inf:
                x = line.split()[0]
                good_ids[prefix].add(x)
    umls.build_sets(
        mrconso,
        idfile,
        outfile,
        {"SNOMEDCT_US": SNOMEDCT, "MSH": MESH, "NCI": NCIT, "HPO": HP, "MDR": MEDDRA, "OMIM": OMIM},
        acceptable_identifiers=good_ids,
        provenance_metadata_yaml=metadata_yaml,
    )


def build_disease_umls_followers(mrconso, mrsty, idfile, badumlsfile, outfile, metadata_yaml):
    """Write the UMLS_followers concord, for attach_followers(): first each unclaimed Finding CUI with the HP term whose
    preferred term it holds (#1493), then the MedDRA codes of every CUI that write_umls_ids() doesn't claim (#1169).

    write_umls_ids() leaves out T033 "Finding" and T034 "Laboratory or Test Result", so the UMLS concord writes none of
    those CUIs' MRCONSO pairs, and HP's 2026-09-01 release dropped the UMLS xrefs that used to link many of them to
    their HP term (#1203). UMLS:C0085639 "Falls" holds HP:0002527 "Falls"'s PT atom, and should be in its clique,
    with its MedDRA codes. attach_followers() adds a CUI only to a clique its HP term is already in, and a code only to
    a clique its CUI is already in, so neither step pulls in a CUI by any other route or merges two cliques. Only the
    HPO atom comes back for these CUIs; their SNOMED CT, MeSH and NCIt pairs stay out, which is what #818 was for.

    A CUI missing from ``idfile`` is not always unclaimed: write_umls_ids() also leaves out the CUIs in
    ``badumlsfile`` (input_data/badumls), which the pipeline refuses on purpose, so those never join an HP term's
    clique either. In UMLS 2026AA one of them holds an HP term's PT atom: UMLS:C0205082 "Severe (severity
    modifier)", HP:0012828 "Severe"'s.
    """
    claimed = umls.read_umls_ids(idfile)
    refused = {f"{UMLS}:{cui}" for cui in umls.read_cui_blocklist(badumlsfile)}
    findings = umls.read_cuis_with_only_semantic_types(mrsty, UNCLAIMED_FINDING_TUIS)
    hp_cuis = {
        term: cui
        for term, cui in umls.read_hpo_preferred_cuis(mrconso).items()
        if cui in findings and cui not in claimed and cui not in refused
    }
    umls.write_follower_concord(
        mrconso, idfile, outfile, provenance_metadata_yaml=metadata_yaml, cuis_to_attach=hp_cuis
    )


def build_disease_doid_relationships(idfile, outfile, metadata_yaml):
    other_prefixes = get_xref_prefix_map(DOID)
    # No excluded_target_prefixes: DOID's ICD rows stay in the concord and are filtered at glom
    # time by OVERUSE_FILTERED_CONCORDS, which drops only the codes claimed by 2+ DOID terms. That
    # keeps the audit trail -- babel-overused-xrefs can still see every row that was considered.
    doid.build_xrefs(idfile, outfile, other_prefixes=other_prefixes)
    write_concord_metadata(
        metadata_yaml,
        name="build_disease_doid_relationships()",
        description=f"build_disease_doid_relationships() using the DOID ID file {idfile} and other_prefixes "
        f"{other_prefixes}; ICD and GARD targets ({DOID_ICD_XREF_PREFIXES + [GARD]}) are kept here and overuse-filtered at glom",
        concord_filename=outfile,
        sources=[{"type": "DOID", "name": "doid.build_xrefs"}],
    )


def normalize_label_for_matching(label):
    """Fold a label to the key `build_gard_label_concord()` matches on.

    Case-insensitive: a source that writes "Genu varum" and one that writes "Genu Varum" mean the
    same disease, and requiring identical casing does not merely lose those matches -- measured
    against the GARD ids MONDO and DOID already place, case-sensitive matching is ten times *worse*
    (2.64% wrong against 0.21%), because it skips past the right clique on a capital letter and then
    matches some other clique that happens to be capitalized the same way.
    """
    return label.strip().lower()


def read_label_match_pool(match_ids_files, match_labels_files):
    """Read the identifiers a label-match concord may link to, as one {normalized label: CURIEs} dict per vocabulary.

    ``match_ids_files`` and ``match_labels_files`` are parallel lists in priority order. The ids file, not the labels
    file, decides which identifiers are in the pool: ``babel_downloads/NCIT/labels`` carries every NCIt term,
    chemicals and anatomy included, and matching against those would link a disease to whatever else shares its name.
    """
    if len(match_ids_files) != len(match_labels_files):
        raise ValueError(
            f"match_ids_files ({len(match_ids_files)}) and match_labels_files ({len(match_labels_files)}) "
            "must be parallel lists in the same priority order"
        )
    labels_by_vocabulary = []
    for idsfile, labelsfile in zip(match_ids_files, match_labels_files):
        with open(idsfile) as inf:
            known_ids = {line.split("\t")[0] for line in inf}
        matchable = defaultdict(set)
        with open(labelsfile) as inf:
            for line in inf:
                curie, _, label = line.rstrip("\n").partition("\t")
                if curie in known_ids and label.strip():
                    matchable[normalize_label_for_matching(label)].add(curie)
        labels_by_vocabulary.append(matchable)
        logger.info(f"read_label_match_pool(): {len(matchable)} matchable labels from {labelsfile} ({idsfile})")
    return labels_by_vocabulary


def curies_named_in_concords(concords, prefix):
    """Every CURIE of ``prefix`` that any of ``concords`` names, on either side of a row."""
    named = set()
    for concord in concords:
        for row in read_concords(concord):
            for curie in row:
                if Text.get_prefix_or_none(curie) == prefix:
                    named.add(curie)
    return named


def write_label_matches(subjects, labels_by_vocabulary, outfile, bad_pairs=frozenset()):
    """Write a label-match concord: at most one ``subject xref target`` row per subject.

    For each ``(CURIE, label)`` in ``subjects``, walk ``labels_by_vocabulary`` (read_label_match_pool()) in priority
    order and stop at the first vocabulary holding an identifier with the same normalized label. Write one row if
    that vocabulary holds exactly one such identifier; skip the subject otherwise, since the vocabulary itself doesn't
    say which of its concepts is meant. A caller must pass only subjects no other concord names: then each is a
    single-identifier clique, and one row can only join it to one existing clique, never merge two.

    A match in ``bad_pairs``, a set of (subject, target), is not written, and no later vocabulary is tried instead: the
    target does carry the subject's label, so another vocabulary's namesake is likely to be in the same wrong clique.

    :returns: (rows written, subjects skipped as ambiguous, subjects with no match)
    """
    count_rows = count_ambiguous = count_unmatched = 0
    with open(outfile, "w") as outf:
        for curie, label in subjects:
            key = normalize_label_for_matching(label)
            for matchable in labels_by_vocabulary:
                if key not in matchable:
                    continue
                if len(matchable[key]) == 1:
                    target = next(iter(matchable[key]))
                    if (curie, target) not in bad_pairs:
                        outf.write(f"{curie}\txref\t{target}\n")
                        count_rows += 1
                else:
                    count_ambiguous += 1
                break
            else:
                count_unmatched += 1
    return count_rows, count_ambiguous, count_unmatched


def build_gard_label_concord(
    gard_labels,
    match_ids_files,
    match_labels_files,
    other_concords,
    outfile,
    metadata_yaml,
):
    """Link GARD registry terms to identically labelled identifiers already in this pipeline.

    GARD is a registry, not an ontology: it publishes no cross-references at all, so its terms reach
    cliques only through MONDO's and DOID's inbound xrefs (the MONDO_GARD and DOID concords). ~277
    registry terms are mapped by neither and ship as single-identifier cliques that duplicate a
    concept Babel already names -- `GARD:27461` "Odontogenic Carcinoma" sits alone beside the
    existing `UMLS:C5401355` + `NCIT:C173720` clique carrying the identical label. No source Babel
    ingests connects them: the registry CSV has no xref column, MRCONSO has no GARD source
    vocabulary, and NCIt asserts no GARD provenance. The label is the only signal there is, and it
    measures well -- see docs/sources/GARD/label-matches/README.md for the numbers and how to reproduce
    them.

    The rule, for each GARD id **no other disease concord mentions**: walk `match_ids_files` in order
    (the order of `config.yaml: disease_gard_label_match_prefixes`) and stop at the first vocabulary
    holding an identifier with the same normalized label. Emit one row if that vocabulary holds
    exactly one such identifier; skip the term otherwise.

    Two guards carry the safety of this concord, and neither is optional:

    1. **Skip GARD ids another concord already places.** Those already sit in a curated clique, and
       re-deciding them by label would be a licence to fuse. Run over them as a held-out test, the
       rule disagrees with the xref-derived clique 33 times in 15,370 -- harmless as an error rate,
       catastrophic as 33 attempted merges of curated MONDO cliques.

    2. **At most one row per GARD id.** Because guard 1 leaves only GARD ids that appear in no other
       concord, each is a single-identifier clique, so one pair can only union `{GARD:x}` into the
       target's clique. This concord is therefore *structurally incapable* of merging two
       pre-existing cliques -- the invariant is enforced here, by construction, rather than detected
       downstream by a warning nobody reads (AGENTS.md, "A log warning is not a control"). Emitting
       every matching identifier instead would have put 475 existing clique pairs at risk of fusion.

    A third guard used to live here and does not any more, which is worth knowing before adding it
    back. `disease_gard_ids` types every registry term `biolink:Disease`, but a handful name
    concepts HP also names, and the clique type vote rightly follows HP -- five terms today,
    "Chilblains" among them. While `config.yaml`'s extra-prefixes allowlist named GARD for
    `biolink:Disease` only, joining such a clique **deleted** the GARD identifier rather than moving
    it to `PhenotypicFeature.txt`, so this function refused to link those targets and shipped a
    duplicate single-identifier Disease clique beside the phenotype clique naming the same thing.
    The allowlist now names GARD for both classes, so the identifier follows its clique and the
    guard has nothing left to prevent. Do not reintroduce it: it cost five correct links, and the
    check it needed (reglomming every other concord, because the clique that types those five is
    formed through UMLS two hops from the target, where no label or ids-file inspection reaches it)
    was by far the most expensive thing in this module.

    HP and MP are absent from `disease_gard_label_match_prefixes` for a related but separate reason:
    `split_mutually_exclusive_cliques()` keeps phenotype and disease cliques disjoint on purpose, so
    matching a GARD term *directly* onto an HP or MP term asserts an identity this pipeline is built
    to refuse. Reaching an HP-led clique through one of its other members, as those five do, is a
    different thing and is fine.

    There is no OVERUSE_FILTERED_CONCORDS entry. An identifier claimed by two GARD ids means the
    registry carries the same label twice; both joining the same clique is the right outcome, not an
    overuse to filter.

    :param gard_labels: `babel_downloads/GARD/labels`, the registry's labels (unpadded CURIEs).
    :param match_ids_files: this pipeline's ids files for the match pool, in priority order. The ids
        file, not the labels file, is the authoritative identifier set: `babel_downloads/NCIT/labels`
        carries every NCIt term, chemicals and anatomy included, and matching against those would
        link a rare disease to whatever else happens to share its name.
    :param match_labels_files: the corresponding `babel_downloads/<PREFIX>/labels`, same order.
    :param other_concords: every other disease concord. Any GARD CURIE they name is skipped
        (guard 1).
    """
    labels_by_vocabulary = read_label_match_pool(match_ids_files, match_labels_files)

    # Guard 1. Read the GARD ids from the concord files themselves rather than from a hardcoded
    # (MONDO_GARD, DOID) pair, so a third source that starts emitting GARD xrefs cannot silently
    # escape this.
    claimed = curies_named_in_concords(other_concords, GARD)

    with open(gard_labels) as inf:
        subjects = [line.rstrip("\n").partition("\t")[::2] for line in inf]
    count_skipped_claimed = sum(1 for curie, _ in subjects if curie in claimed)
    count_rows, count_skipped_ambiguous, count_unmatched = write_label_matches(
        [(curie, label) for curie, label in subjects if curie not in claimed], labels_by_vocabulary, outfile
    )

    logger.info(
        f"build_gard_label_concord(): wrote {count_rows} rows to {outfile}; "
        f"skipped {count_skipped_claimed} GARD ids already placed by another concord, "
        f"{count_skipped_ambiguous} ambiguous within a vocabulary, and "
        f"{count_unmatched} with no label match"
    )

    write_concord_metadata(
        metadata_yaml,
        name="build_gard_label_concord()",
        sources=[{"type": "GARD", "name": "GARD registry labels"}],
        description=(
            "build_gard_label_concord() links each GARD term that no other disease concord places to the one "
            "identically labelled identifier (case-insensitive) in the first of "
            f"{[path.basename(f) for f in match_ids_files]} that holds exactly one. GARD publishes no "
            "cross-references, so a label match is the only signal "
            "available; one row per GARD id means this concord can join a GARD id to an existing clique but never "
            "merge two of them. Measured precision and the full row list: docs/sources/GARD/label-matches/README.md"
        ),
        url="https://github.com/NCATSTranslator/Babel/blob/main/docs/sources/GARD/label-matches/README.md",
        concord_filename=outfile,
    )


def build_efo_label_concord(
    efo_ids,
    efo_labels,
    match_ids_files,
    match_labels_files,
    other_concords,
    bad_matches_file,
    outfile,
    metadata_yaml,
):
    """Link EFO disease classes that nothing else places to identically labelled identifiers already in this pipeline.

    EFO files its disease classes under its copy of MONDO's roots (EFO_ID_ROOTS), and concords them through their
    `exactMatch`es only (EFO_EXACT_MATCH_ONLY_TYPES), because their hasDbXrefs merged unrelated cliques. Few have
    an exactMatch, so most would ship as single-identifier cliques, and nearly two-thirds of those carry a label an existing
    clique already has: `EFO:0009025` "Bardet-Biedl syndrome 5" beside `MONDO:0014434`. NameRes would return both.

    This applies build_gard_label_concord()'s rule and both of its guards to them: only EFO classes typed
    biolink:Disease in ``efo_ids`` that **no other disease concord names**, and at most one row each, against the
    pool of ``config.yaml: disease_efo_label_match_prefixes`` in priority order. So it can join an EFO class to an
    existing clique but never merge two. EFO's measurement and phenotype classes are left out: they keep their
    hasDbXref fallback, and a measurement named like a disease ("alcohol use disorder measurement") is not that
    disease. docs/sources/EFO/label-matches/README.md has what it links and how often EFO's own xrefs agree.

    :param efo_ids: this pipeline's ids/EFO, whose second column picks out the disease classes.
    :param efo_labels: ``babel_downloads/EFO/labels``.
    :param match_ids_files: the pool's ids files, in priority order.
    :param match_labels_files: the corresponding ``babel_downloads/<PREFIX>/labels``, same order.
    :param other_concords: every disease concord except this one and GARD_label (which reads this one). Any EFO
        CURIE they name is skipped.
    :param bad_matches_file: ``input_data/efo_label_badxrefs.txt``, the matches not to write because the target's
        clique is really another concept. It is applied here rather than registered in DEFAULT_BAD_XREFS, whose guard
        raises for a build that lacks the concord, as every release before this concord does: source-impact-report
        could then no longer read them.
    """
    labels_by_vocabulary = read_label_match_pool(match_ids_files, match_labels_files)
    claimed = curies_named_in_concords(other_concords, EFO)
    bad_pairs = read_badxrefs(bad_matches_file)

    with open(efo_ids) as inf:
        disease_classes = {
            fields[0] for fields in (line.rstrip("\n").split("\t") for line in inf) if fields[1:2] == [DISEASE]
        }
    with open(efo_labels) as inf:
        labels = dict(line.rstrip("\n").partition("\t")[::2] for line in inf)
    subjects = sorted((curie, labels.get(curie, "")) for curie in disease_classes - claimed)
    count_rows, count_ambiguous, count_unmatched = write_label_matches(
        subjects, labels_by_vocabulary, outfile, bad_pairs
    )
    logger.info(
        f"build_efo_label_concord(): wrote {count_rows} rows to {outfile} for {len(disease_classes)} EFO disease "
        f"classes; skipped {len(disease_classes & claimed)} placed by another concord, {count_ambiguous} ambiguous "
        f"within a vocabulary, and {count_unmatched} with no label match"
    )

    write_concord_metadata(
        metadata_yaml,
        name="build_efo_label_concord()",
        sources=[{"type": "EFO", "name": "EFO disease class labels"}],
        description=(
            "build_efo_label_concord() links each EFO disease class that no other disease concord places to the one "
            "identically labelled identifier (case-insensitive) in the first of "
            f"{[path.basename(f) for f in match_ids_files]} that holds exactly one, as build_gard_label_concord() "
            "does for GARD. One row per EFO class means this concord can join an EFO class to an existing clique but "
            "never merge two of them. Matches listed in input_data/efo_label_badxrefs.txt are left out. Rows and checks: "
            "docs/sources/EFO/label-matches/README.md"
        ),
        url="https://github.com/NCATSTranslator/Babel/blob/main/docs/sources/EFO/label-matches/README.md",
        concord_filename=outfile,
    )


def compute_cliques_for_impact_report(
    concordances,
    identifiers,
    excluded_sources=(),
    *,
    mondoclose=None,
    badxrefs=None,
    mesh_ownership=None,
    followers=None,
    hp_snomedct=None,
):
    """Load disease/phenotype identifier and concord files and return the union-find
    clique state without writing compendia.

    Production build_compendium() calls this once with everything included; the
    source-impact report CLI calls it twice (once with the new source's basename in
    `excluded_sources`, once without) to compute a before/after diff.

    Unlike the anatomy version, this has to be aware of two disease-specific quirks:

    * `MONDO_close` lives alongside regular concord files but is fed to glom() as
      ``close={MONDO: ...}`` rather than as a pair stream. If `mondoclose` is None we
      look for a path in `concordances` whose basename matches MONDO_CLOSE_BASENAME
      and pull it out of the iterated list. If absent the close map is empty (which
      preserves the CLI's ability to run before all intermediates are built).
    * A concord named ``A_B`` (``MONDO_close``, ``MONDO_GARD``) is excluded when either
      ``A`` or ``B`` is in `excluded_sources`, so ``--source GARD`` and ``--source MONDO``
      both see a "before" state without MONDO's GARD mappings.
    * `UMLS_followers` is likewise handled by name, as `MONDO_close` is: its rows only add an
      unclaimed CUI to its HP term's clique, or a MedDRA code to a clique its CUI is already in
      (attach_followers()), after every other concord. It is a UMLS concord, so ``--source UMLS``
      leaves it out, and both the UMLS and the HP bad xrefs apply to it, matched in either direction.
      ``--source HP`` needs nothing more: with no HP term in the cliques, its HP rows attach
      nothing.
    * `HP_SNOMEDCT` is handled the same way (attach_hp_snomedct()): its codes are only added to their HP terms'
      cliques. It is HP's data, so ``--source HP`` leaves it out and HP's bad xrefs apply to it.
    * Per-source bad-xrefs filtering (``DEFAULT_BAD_XREFS`` when `badxrefs` is None) and
      `remove_overused_xrefs` scoped per ``OVERUSE_FILTERED_CONCORDS``.

    :param concordances: list of paths to concord files
    :param identifiers: list of paths to ids files
    :param excluded_sources: set of source basenames (e.g. ``{"MP"}``) to skip
    :param mondoclose: explicit MONDO_close path; otherwise discovered by basename
    :param badxrefs: explicit basename->path dict; otherwise DEFAULT_BAD_XREFS
    :param mesh_ownership: the umls_mesh_ownership rule's file; concord pairs naming a CUI another
        pipeline owns are skipped (umls.read_cuis_owned_elsewhere). None skips nothing.
    :param followers: explicit UMLS_followers path; otherwise discovered by basename
    :param hp_snomedct: explicit HP_SNOMEDCT path; otherwise discovered by basename
    :returns: ``(dicts, types)`` — glom dict-of-sets and the CURIE->biolink-type map
    """
    excluded = set(excluded_sources)
    if badxrefs is None:
        badxrefs = DEFAULT_BAD_XREFS

    # A bad-xrefs key is looked up by concord basename (`pref in badxrefs`, below), so a key that
    # matches no concord silently never filters anything -- the two-place-registration footgun the
    # DEFAULT_BAD_XREFS docstring warns about (a typo, or a key added to one dict but not the
    # other). Fail loud here instead. Validated against the full concordances list rather than the
    # post-exclusion subset, so a `--source X` impact-report before-run (which keeps X's concord in
    # the list but skips it inside the loop) doesn't trip on X's own bad-xrefs entry.
    concord_basenames = {path.basename(c) for c in concordances}
    unknown_badxrefs = set(badxrefs) - concord_basenames
    if unknown_badxrefs:
        raise ValueError(
            f"bad-xrefs keys match no concord basename: {sorted(unknown_badxrefs)} "
            f"(known concords: {sorted(concord_basenames)}). Fix the key or register the concord."
        )

    # A concord named `A_B` (MONDO_close, MONDO_GARD) is A's data about B, so it must be skipped
    # whenever *either* side is excluded: a `--source GARD` impact-report "before" run that kept
    # MONDO_GARD would already hold every GARD CURIE and report that adding GARD merged nothing,
    # and a `--source MONDO` run that kept it would under-count MONDO by ~15.9k joins.
    def is_excluded(concord_path):
        return bool(excluded & set(path.basename(concord_path).split("_")))

    # MONDO_close is not a regular concord; pull it out of the iterated list so it
    # isn't double-loaded. Production already passes it as a separate `mondoclose`
    # argument and doesn't include it in `concordances`; this branch only fires when
    # the impact-report CLI auto-discovered concord files from disk.
    iterated_concords = []
    discovered_mondoclose = None
    discovered_followers = None
    discovered_hp_snomedct = None
    for c in concordances:
        if path.basename(c) == MONDO_CLOSE_BASENAME:
            if not is_excluded(c):
                discovered_mondoclose = c
        elif path.basename(c) == UMLS_FOLLOWERS_BASENAME:
            if not is_excluded(c):
                discovered_followers = c
        elif path.basename(c) == HP_SNOMEDCT_BASENAME:
            if not is_excluded(c):
                discovered_hp_snomedct = c
        else:
            iterated_concords.append(c)
    if mondoclose is None:
        mondoclose = discovered_mondoclose
    elif MONDO in excluded:
        mondoclose = None
    if followers is None:
        followers = discovered_followers
    elif is_excluded(followers):
        followers = None
    if hp_snomedct is None:
        hp_snomedct = discovered_hp_snomedct
    elif is_excluded(hp_snomedct):
        hp_snomedct = None

    owned_elsewhere = umls.read_cuis_owned_elsewhere(mesh_ownership, "disease")
    # MONDO, HP and MP: see disease_unique_prefixes in config.yaml.
    unique_prefixes = unique_prefixes_from_config("disease_unique_prefixes")
    dicts = {}
    types = {}
    for ifile in identifiers:
        if path.basename(ifile) in excluded:
            continue
        logger.info("Reading identifiers from %s", ifile)
        new_identifiers, new_types = read_identifier_file(ifile)
        glom(dicts, new_identifiers, unique_prefixes=unique_prefixes)
        types.update(new_types)

    close_mondos = defaultdict(set)
    if mondoclose is not None:
        # MONDO_close is a 3-column concord (subject, predicate, object), written by
        # ubergraph.build_sets() exactly like the regular concords below, and read by the same
        # strict parser.
        for subject, predicate, _obj in read_concords(mondoclose):
            # glom() consults close={MONDO: ...} only for members whose prefix is exactly MONDO,
            # compared case-sensitively, so a key with any other prefix would be a guard that
            # silently never fires. ubergraph.build_sets() writes only MONDO subjects, but it
            # upper-cases a prefix before comparing it, so it would pass a "mondo:" subject that
            # glom() would then never consult; this check is deliberately the stricter of the two.
            # Every subject in 2025dec11's and 2026jul22's MONDO_close is a MONDO CURIE.
            #
            # While the map below is keyed on the predicate (see the NOTE), the guard is inert and
            # this check protects nothing yet. It is here for once #888 keys the map on the object
            # and activates the guard: from then on a non-MONDO subject is a close-match pair the
            # build would silently stop guarding, which is worth failing the build for.
            if subject.partition(":")[0] != MONDO:
                raise ValueError(
                    f"{mondoclose}: close-match subject {subject!r} is not a {MONDO} CURIE, so glom()'s "
                    f"close={{{MONDO}: ...}} guard would never consult it."
                )
            # NOTE: this intentionally preserves the long-standing behaviour from `main` of
            # keying on the predicate (e.g. "oio:closeMatch") rather than the object (the
            # close-match CURIE). Because no clique ever contains the literal predicate
            # string, glom()'s `close=` guard never matches and has effectively been a no-op.
            # Fixing it to the object activates the guard and changes disease clique merging
            # broadly (it drops ~1,219 MEDDRA identifiers from Disease.txt), so it is deferred
            # to a dedicated follow-up PR (#888, `fix-mondo-close-guard`) with its own
            # before/after impact analysis rather than riding along with the MP addition.
            close_mondos[subject].add(predicate)

    for infile in iterated_concords:
        if is_excluded(infile):
            continue
        logger.info("Reading concords from %s", infile)
        pairs = []
        pref = path.basename(infile)
        if pref in badxrefs:
            logger.info("Reading bad xrefs for %s", pref)
            bad_pairs = read_badxrefs(badxrefs[pref])
        else:
            logger.info("No bad xrefs configured for %s", pref)
            bad_pairs = set()
        for subject, _predicate, obj in read_concords(infile):
            x = (subject, obj)
            if x not in bad_pairs and not umls.names_cui_owned_elsewhere(subject, obj, owned_elsewhere):
                pairs.append(x)
        if pref in OVERUSE_FILTERED_CONCORDS:
            newpairs = remove_overused_xrefs(pairs, target_prefixes=OVERUSE_FILTERED_CONCORDS[pref])
        else:
            newpairs = pairs
        glom(dicts, newpairs, unique_prefixes=unique_prefixes, close={MONDO: close_mondos})

    # Enforce HP/MP (and any other configured) disjointness, so BOTH the real build
    # (build_compendium) and the source-impact report (which diffs these dicts) see identical,
    # already-split cliques. Only attach_followers() may follow it, since it adds members to
    # existing cliques and never merges two; it runs after the split so that a MedDRA code
    # lands in whichever half its CUI was left in.
    split_mutually_exclusive_cliques(dicts)
    if hp_snomedct is not None:
        attached, offered = attach_hp_snomedct(
            dicts, hp_snomedct, read_badxrefs(badxrefs[HP]) if HP in badxrefs else set()
        )
        logger.info("Attached %d of %d HP_SNOMEDCT codes to the cliques of their HP terms", attached, offered)
    if followers is not None:
        # Its HP -> CUI rows are the links HP's own xrefs used to make, so badHPx.txt's HP -> UMLS rows apply too.
        # A pair is checked in both directions, because the two files name it in opposite orders: an HP -> CUI row
        # is written HP-first, while umls_badxrefs.txt lists its UMLS-HP pairs CUI-first (UMLS:C0015306 HP:0002762),
        # so a one-way check would let every such entry pass silently.
        bad_pairs = set()
        for prefix in (UMLS, HP):
            if prefix in badxrefs:
                bad_pairs |= read_badxrefs(badxrefs[prefix])
        follower_pairs = [
            (subject, obj)
            for subject, _predicate, obj in read_concords(followers)
            if (subject, obj) not in bad_pairs
            and (obj, subject) not in bad_pairs
            and not umls.names_cui_owned_elsewhere(subject, obj, owned_elsewhere)
        ]
        attached = attach_followers(dicts, follower_pairs)
        logger.info(
            "Attached %d of %d UMLS_followers identifiers to the cliques of their anchors",
            attached,
            len(follower_pairs),
        )
    return dicts, types


def attach_hp_snomedct(dicts, concord, bad_pairs=frozenset()):
    """Add each HP_SNOMEDCT row's SNOMED CT code to its HP term's clique, in place, by attach_followers().

    A row in ``bad_pairs`` (HP's bad xrefs, which name many HP-SNOMEDCT pairs) is dropped first, and then every code
    two or more HP terms are mapped to, as the overuse filter does for HP's own xrefs: attach_followers() would
    otherwise give such a code to whichever term sorts first. Returns how many codes were attached, and how many
    rows were offered to attach_followers().
    """
    pairs = [(subject, obj) for subject, _predicate, obj in read_concords(concord) if (subject, obj) not in bad_pairs]
    pairs = remove_overused_xrefs(pairs)
    return attach_followers(dicts, pairs), len(pairs)


def attach_followers(dicts, pairs):
    """Add each ``(anchor, follower)`` pair's follower to the clique holding its anchor, in place.

    Unlike glom(), this never merges two cliques and never makes a new one: a pair is skipped when its anchor is in
    no clique, and when its follower is already in one (another concord placed it, perhaps somewhere else). That is
    what lets a MedDRA code follow a CUI the pipeline didn't claim (#1169), or such a CUI follow its HP term (#1493),
    without pulling anything else into a clique, or two cliques together. Pairs are applied in order, so a follower
    one pair places can anchor a later pair. Returns how many followers were added.
    """
    attached = 0
    for anchor, follower in pairs:
        if anchor not in dicts or follower in dicts:
            continue
        clique = dicts[anchor]
        clique.add(follower)
        dicts[follower] = clique
        attached += 1
    return attached


def split_mutually_exclusive_cliques(dicts, exclusive_prefix_groups=None):
    """Split glommed cliques so no clique holds identifiers from two prefixes in one group.

    ``dicts`` is glom's dict-of-sets: every clique member maps to the *same* set object
    (its clique). For each clique containing identifiers from two or more prefixes within a
    group in ``exclusive_prefix_groups``, the group's earliest-listed *occupied* prefix stays
    put (along with every identifier whose prefix is outside the group), and each subsequent
    occupied prefix's identifiers are peeled into a clique of their own. Mutates ``dicts`` in
    place (re-pointing each affected member's key to a fresh set object) and returns it.

    Order within a group is significant: ``[[HP, MP]]`` keeps the HP-bearing clique intact and
    pulls MP out. It is the earliest *occupied* prefix that is kept, not ``group[0]``
    unconditionally: for a group ``[A, B, C]`` and a clique holding only B, C and out-of-group
    identifiers, B keeps the out-of-group members and C is peeled off. (Peeling every prefix
    after ``group[0]`` instead would strand the out-of-group members in a clique of their own.)
    No empty clique is ever produced.

    Multiple groups are supported. Each group is applied to what the previous group left behind,
    and the cliques peeled off along the way need no further checking: a peeled clique holds the
    identifiers of exactly one prefix, so it can never hold two prefixes of a later group.

    :param exclusive_prefix_groups: defaults to ``MUTUALLY_EXCLUSIVE_PREFIX_GROUPS``. Not
        given a mutable default directly, since a shared mutable default is re-used across
        every call and any accidental in-place edit (e.g. ``exclusive_prefix_groups.append``
        by a caller) would leak into all other callers for the lifetime of the process.
        Prefixes are matched case-insensitively, so a lower-case constant (prefixes.ORPHANET
        is ``"orphanet"``) works as a group member.
    """
    if exclusive_prefix_groups is None:
        exclusive_prefix_groups = MUTUALLY_EXCLUSIVE_PREFIX_GROUPS

    # Text.get_prefix_or_none() upper-cases, so compare everything in upper case. Group order is
    # preserved, since `occupied` below relies on it to decide which prefix keeps the remainder.
    upper_groups = [[prefix.upper() for prefix in group] for group in exclusive_prefix_groups]

    # dicts spans the whole disease/phenotype build (MONDO/DOID/Orphanet/HP/MP/MESH/NCIT/
    # UMLS/OMIM/EFO), but only cliques touching a group prefix (HP/MP) can possibly need
    # splitting. Find just those cliques with a single pass over dicts' keys, rather than
    # dedupe-by-identity over every clique in the whole dict and then re-scan every member of
    # every clique (most of which are pure MONDO/UMLS/MESH/etc. and can never match).
    group_prefixes = {prefix for group in upper_groups for prefix in group}
    candidate_cliques = {}
    for curie, clique in dicts.items():
        if Text.get_prefix_or_none(curie) in group_prefixes:
            candidate_cliques[id(clique)] = clique

    for clique in candidate_cliques.values():
        for group in upper_groups:
            members_by_prefix = {prefix: set() for prefix in group}
            for curie in clique:
                prefix = Text.get_prefix_or_none(curie)
                if prefix in members_by_prefix:
                    members_by_prefix[prefix].add(curie)
            occupied = [prefix for prefix in group if members_by_prefix[prefix]]
            if len(occupied) < 2:
                continue  # at most one of the group's prefixes is present; nothing to split
            # Keep the earliest occupied prefix with the remainder; peel every later one out.
            for peel_prefix in occupied[1:]:
                peel_ids = members_by_prefix[peel_prefix]
                rest_ids = clique - peel_ids
                for curie in peel_ids:
                    dicts[curie] = peel_ids
                for curie in rest_ids:
                    dicts[curie] = rest_ids
                clique = rest_ids  # later peels, and later groups, see only the remainder
    return dicts


def build_compendium(
    concordances,
    metadata_yamls,
    identifiers,
    mondoclose,
    badxrefs,
    icrdf_filename,
    mesh_ownership=None,
    followers=None,
    hp_snomedct=None,
):
    """:concordances: a list of files from which to read relationships
    :identifiers: a list of files from which to read identifiers and optional categories
    :mesh_ownership: the umls_mesh_ownership rule's file (see compute_cliques_for_impact_report)
    :followers: the UMLS_followers concord (see compute_cliques_for_impact_report)
    :hp_snomedct: the HP_SNOMEDCT concord (see compute_cliques_for_impact_report)"""
    dicts, types = compute_cliques_for_impact_report(
        concordances,
        identifiers,
        mondoclose=mondoclose,
        badxrefs=badxrefs,
        mesh_ownership=mesh_ownership,
        followers=followers,
        hp_snomedct=hp_snomedct,
    )
    typed_sets = fold_clinical_findings_into_phenotypic_features(
        create_typed_sets(set([frozenset(x) for x in dicts.values()]), types)
    )
    # Prefixes Biolink does not register for a clique's class but that we ship anyway; without this
    # write_compendium() drops them silently, after they have already merged cliques in glom(). See
    # config.yaml: disease_extra_prefixes_by_biolink_class for which, and why each one is there.
    #
    # extra_prefixes is a per-class allowlist and this loop writes several classes, so the list is
    # looked up per class rather than passed whole: an exemption argued for one class must not be
    # granted to the rest. A class with no entry gets nothing.
    write_typed_compendia(
        metadata_yamls,
        typed_sets,
        icrdf_filename,
        extra_prefixes_for=extra_prefixes_from_config("disease_extra_prefixes_by_biolink_class"),
    )


@functools.cache
def clinical_finding_prefixes():
    """The prefixes the Biolink Model (config.yaml: biolink_version) registers for biolink:ClinicalFinding.

    write_compendium() drops a clique member whose prefix isn't registered for the clique's type, and
    ClinicalFinding registers far fewer than PhenotypicFeature (LOINC, NCIT and EFO in Biolink 4.6.0; not
    UMLS, MESH, SNOMEDCT or MEDDRA), so classify_disease_clique() checks a clique against this before typing
    it ClinicalFinding. Cached because it is asked once per clique; building the toolkit parses the model.
    """
    toolkit = get_biolink_model_toolkit(get_config()["biolink_version"])
    return frozenset(toolkit.get_element(CLINICAL_FINDING).id_prefixes)


def fold_clinical_findings_into_phenotypic_features(typed_sets):
    """Move the ClinicalFinding cliques of ``typed_sets`` into its PhenotypicFeature entry, so they are written to
    PhenotypicFeature.txt rather than a ClinicalFinding.txt of their own.

    ClinicalFinding is a subclass of PhenotypicFeature, and a separate file would be one more output for every
    step downstream of the compendia (DuckDB, synonyms, NameRes, NodeNorm loading) to learn about. Both kinds of
    clique become TypedCliques, which write_compendium() types one by one, as leftover UMLS writes umls.txt.

    write_compendium() applies one ``extra_prefixes`` list to the whole file, so PhenotypicFeature's exemptions
    (config.yaml: disease_extra_prefixes_by_biolink_class) would reach the ClinicalFinding cliques too. They can't
    use them: classify_disease_clique() types a clique ClinicalFinding only when Biolink registers every member's
    prefix for ClinicalFinding. This checks that, so a later change to either can't let an exemption through.
    """
    clinical_findings = typed_sets.pop(CLINICAL_FINDING, set())
    if not clinical_findings:
        return typed_sets
    registered = clinical_finding_prefixes()
    for clique in clinical_findings:
        unregistered = set(get_prefixes(clique)) - registered
        if unregistered:
            raise RuntimeError(
                f"ClinicalFinding clique {sorted(clique)} has members whose prefixes {sorted(unregistered)} Biolink "
                "doesn't register for ClinicalFinding; classify_disease_clique() should have kept it PhenotypicFeature."
            )
    # Both inputs are sets, which iterate in hash order, and write_compendium() writes a list in the order it is
    # given, so sort here or PhenotypicFeature.txt changes order from run to run (#1303). The key is each clique's
    # smallest CURIE, the one write_compendium() sorts a set of cliques by (babel_utils._clique_sort_key()).
    folded = [TypedClique(PHENOTYPIC_FEATURE, sorted(clique)) for clique in typed_sets.get(PHENOTYPIC_FEATURE, ())]
    folded += [TypedClique(CLINICAL_FINDING, sorted(clique)) for clique in clinical_findings]
    folded.sort(key=lambda typed_clique: typed_clique.identifiers[0])
    typed_sets[PHENOTYPIC_FEATURE] = folded
    return typed_sets


def classify_disease_clique(equivalent_ids, types, registered_clinical_finding_prefixes=None):
    """Pick a biolink type for one disease/phenotype clique using the same precedence as
    ``create_typed_sets``: trust MONDO, then HP, then MP (MP is always PhenotypicFeature),
    then fall back to a majority vote over the declared types of the clique's members,
    breaking ties by most-specific type.

    A ClinicalFinding member (an EFO measurement class; see EFO_ID_ROOTS) votes as a
    PhenotypicFeature, so it never changes whether a clique is a Disease. Only a clique the vote
    makes a PhenotypicFeature can become a ClinicalFinding, and only if its ClinicalFinding
    members are at least as many as its PhenotypicFeature ones and every member's prefix is one
    Biolink registers for ClinicalFinding. Otherwise write_compendium() would drop the other
    members (a UMLS CUI, a MeSH descriptor), so the clique stays a PhenotypicFeature, the type it
    would have without the ClinicalFinding typing. docs/sources/EFO/measurement/ lists every
    clique that rule keeps a PhenotypicFeature.

    Returns the biolink type string (e.g. ``"biolink:Disease"``) or ``None`` if no member
    of the clique has any declared type.

    Used both by ``create_typed_sets`` (the real build) and by the source-impact report,
    via the ``make_clique_classifier`` hook in ``PIPELINE_CONFIG``, so the report labels each
    clique with the same type and preferred CURIE the build would assign. The report passes
    ``registered_clinical_finding_prefixes`` itself, so --no-biolink-lookup fetches nothing.

    :param registered_clinical_finding_prefixes: the prefixes Biolink registers for ClinicalFinding;
        None asks the Biolink Model (clinical_finding_prefixes()), which tests avoid by passing a set.
    """
    order = [DISEASE, PHENOTYPIC_FEATURE]
    prefixes = get_prefixes(equivalent_ids)
    for prefix in [MONDO, HP, MP]:
        if prefix in prefixes:
            try:
                return types[prefixes[prefix][0]]
            except KeyError:
                # This can happen if the concords are out of sync. Typically, e.g. there might be an HP
                # that doesn't exist anymore but is still in UMLS. Fall through to the next trusted prefix.
                pass
    typecounts = defaultdict(int)
    for eid in equivalent_ids:
        if eid in types:
            typecounts[types[eid]] += 1
    if not typecounts:
        return None
    # The Disease-or-phenotype vote, with ClinicalFinding counted as the PhenotypicFeature it is.
    votes = defaultdict(int)
    for t, c in typecounts.items():
        votes[PHENOTYPIC_FEATURE if t == CLINICAL_FINDING else t] += c
    if len(votes) == 1:
        winner = next(iter(votes.keys()))
    else:
        # First attempt is majority vote, and after that by most specific
        otypes = [(-c, order.index(t), t) for t, c in votes.items()]
        otypes.sort()
        winner = otypes[0][2]
    if winner != PHENOTYPIC_FEATURE or typecounts.get(CLINICAL_FINDING, 0) < typecounts.get(PHENOTYPIC_FEATURE, 0):
        return winner
    if registered_clinical_finding_prefixes is None:
        registered_clinical_finding_prefixes = clinical_finding_prefixes()
    if any(prefix not in registered_clinical_finding_prefixes for prefix in prefixes):
        return PHENOTYPIC_FEATURE
    return CLINICAL_FINDING


def create_typed_sets(eqsets, types):
    """Given a set of sets of equivalent identifiers, we want to type each one into
    being either a disease or a phenotypic feature.  Or something else, that we may want to
    chuck out here.
    Current rules: If it has MONDO trust the MONDO's type
                  If it has a HP trust the HP's type
                  If it has an MP trust the MP's type (always PhenotypicFeature)
    After that, check the types dict to see if we know anything.
    """
    typed_sets = defaultdict(set)
    dropped = 0
    for equivalent_ids in eqsets:
        t = classify_disease_clique(equivalent_ids, types)
        if t is None:
            # No member carries a declared type, so we can't assign a Biolink type and can't
            # emit the clique. This is normally an empty set in practice, but the HP/MP split
            # can strand a lone identifier that is referenced in a concord yet absent from any
            # ids file (e.g. an obsolete MP). Drop it with a warning rather than aborting the
            # whole build over one untypeable stray.
            dropped += 1
            logger.warning(
                "Dropping untypeable disease/phenotype clique (no member has a declared type): %s",
                sorted(equivalent_ids),
            )
            continue
        typed_sets[t].add(equivalent_ids)
    if dropped:
        # A one-line total, so a mass drop (e.g. an ids file that silently failed to build) is
        # visible in the Snakemake log without counting individual warnings.
        logger.warning("Dropped %d untypeable disease/phenotype cliques out of %d.", dropped, len(eqsets))
    return typed_sets


# Kept as a record of the old disease/phenotype pipeline, not as code to revive: it calls helpers
# that no longer exist (build_exact_sets, read_meddra, filter_umls, combine_id_sets,
# filter_secondaries, get_close_matches, and the dump_sets()/dump_dicts() removed in #1260), and
# create_typed_sets() now takes different arguments. Today's pipeline is build_compendium() above.
# def load_diseases_and_phenotypes(concords, idlists, badhpos, badhpoxrefs, icrdf_filename):
#     metadata_yamls = []
#     # print('disease/phenotype')
#     # print('get and write hp sets')
#     # bad_mappings = read_bad_hp_mappings(badhpos)
#     # more_bad_mappings = read_badxrefs(badhpoxrefs)
#     # for h,m in more_bad_mappings.items():
#     #    bad_mappings[h].update(m)
#     # hpo_sets,labels = build_sets('HP:0000118', ignore_list = ['ICD','NCIT'], bad_mappings = bad_mappings)
#     # print('filter')
#     hpo_sets = filter_out_non_unique_ids(hpo_sets)
#     # print('ok')
#     # dump_sets(hpo_sets,'hpo_sets.txt')
#     print("get and write mondo sets")
#     # MONDO has disease, and its sister disease susceptibility.  I'm putting both in disease.  Biolink q
#     # But! this is a problem right now because there are some things that go in both, and they are getting filtered out
#     bad_mondo_mappings = read_badxrefs("mondo")
#     mondo_sets_1, labels_1 = build_exact_sets("MONDO:0000001", bad_mondo_mappings)
#     mondo_sets_2, labels_2 = build_exact_sets("MONDO:0042489", bad_mondo_mappings)
#     mondo_close = get_close_matches("MONDO:0000001")
#     mondo_close2 = get_close_matches("MONDO:0042489")
#     for k, v in mondo_close2.items():
#         mondo_close[k] = v
#     dump_sets(mondo_sets_1, "mondo1.txt")
#     dump_sets(mondo_sets_2, "mondo2.txt")
#     labels.update(labels_1)
#     labels.update(labels_2)
#     # if we just add these together, then any mondo in both lists will get filtered out in the next step.
#     # so we need to put them into a set.  You can't put sets directly into a set, you have to freeze them first
#     mondo_sets = combine_id_sets(mondo_sets_1, mondo_sets_2)
#     mondo_sets = filter_out_non_unique_ids(mondo_sets)
#     dump_sets(mondo_sets, "mondo_sets.txt")
#     print("get and write umls sets")
#     bad_umls = read_badxrefs("umls")
#     meddra_umls, secondary_meddra_umls = read_meddra(bad_umls)
#     meddra_umls = filter_umls(meddra_umls, mondo_sets + hpo_sets, "filtered.txt")
#     secondary_meddra_umls = filter_umls(secondary_meddra_umls, mondo_sets + hpo_sets, "filtered_secondary.txt")
#     # Now, if we just use all the secondary links, things get too agglommed.
#     # So instead, lets filter these again.
#     meddra_umls += filter_secondaries(secondary_meddra_umls, "double_filter.txt")
#     dump_sets(meddra_umls, "meddra_umls_sets.txt")
#     dicts = {}
#     # EFO has 3 parts that we want here:
#     # Disease
#     efo_sets_1, l = build_exact_sets("EFO:0000408")
#     labels.update(l)
#     # phenotype
#     efo_sets_2, l = build_exact_sets("EFO:0000651")
#     labels.update(l)
#     # measurement
#     efo_sets_3, l = build_exact_sets("EFO:0001444")
#     labels.update(l)
#     efo_sets_a = combine_id_sets(efo_sets_1, efo_sets_2)
#     efo_sets = combine_id_sets(efo_sets_a, efo_sets_3)
#     efo_sets = filter_out_non_unique_ids(efo_sets)
#     dump_sets(efo_sets, "efo_sets.txt")
#     print("put it all together")
#     print("mondo")
#     glom(dicts, mondo_sets, unique_prefixes=["MONDO"])
#     dump_dicts(dicts, "mondo_dicts.txt")
#     print("hpo")
#     glom(dicts, hpo_sets, unique_prefixes=["MONDO"], pref="HP")
#     dump_dicts(dicts, "mondo_hpo_dicts.txt")
#     print("umls")
#     glom(dicts, meddra_umls, unique_prefixes=["MONDO", "HP"], pref="UMLS", close={"MONDO": mondo_close})
#     dump_dicts(dicts, "mondo_hpo_meddra_dicts.txt")
#     print("efo")
#     glom(dicts, efo_sets, unique_prefixes=["MONDO", "HP"], pref="EFO")
#     dump_dicts(dicts, "mondo_hpo_meddra_efo_dicts.txt")
#     print("dump it")
#     fs = set([frozenset(x) for x in dicts.values()])
#     diseases, phenotypes = create_typed_sets(fs)
#     write_compendium(metadata_yamls, diseases, "disease.txt", "biolink:Disease", labels, icrdf_filename=icrdf_filename)
#     write_compendium(metadata_yamls, phenotypes, "phenotypes.txt", "biolink:PhenotypicFeature", labels, icrdf_filename=icrdf_filename)


if __name__ == "__main__":
    with open("crapfile", "w") as crapfile:
        build_sets("MONDO:0000001", {MONDO: crapfile}, set_type="exact", other_prefixes={"Orphanet": ORPHANET})
