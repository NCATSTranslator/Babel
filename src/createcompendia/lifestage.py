"""The life-stage pipeline: stages of an organism's life cycle, typed biolink:LifeStage.

Two kinds of vocabulary feed it, and they are kept apart on purpose:

- **Pan-species stages**: UBERON's life-cycle-stage branch, and the MeSH B05.500 "Life Cycle Stages"
  descriptors (with the UMLS CUIs that follow them). A manual concord joins the four MeSH stages to
  their UBERON terms.
- **Species-specific stages**: HsapDv (human), MmusDv (mouse), ZFS (zebrafish), FBdv (fly) and WBls
  (worm). Each ontology describes one species, so every term gets that species' NCBITaxon in its
  ``taxa`` file, and each term is its own clique.

Species stages are deliberately *not* merged into the UBERON stages they correspond to. UBERON's own
mapping file (``uberon.sssom.tsv``) records those links as ``semapv:crossSpeciesExactMatch``, not
``skos:exactMatch``: the human adult stage is not the same concept as the pan-species one (it has its
own age boundaries), and the mappings are not 1:1 (``UBERON:0000105`` maps to the root of every
species ontology, ``UBERON:0000092`` to three WBls terms). Merging would make cliques spanning many
species under one label, with no taxon. UBERON's stage dbxrefs are not read at all for the same reason,
and because the rest of them point at things that are not stages (``NCIT:C12601`` is the zygote *cell*,
``UMLS:C0001792`` the "Elderly" population). docs/pipelines/lifestage/README.md has the evidence.
"""

import src.datahandlers.mesh as mesh
import src.datahandlers.obo as obo
import src.datahandlers.umls as umls
import src.datahandlers.zfs as zfs
from src.babel_utils import glom, read_identifier_file, unique_prefixes_from_config, write_compendium
from src.categories import LIFE_STAGE
from src.model.intermediates import read_concord_pairs
from src.prefixes import FBDV, HSAPDV, MESH, MMUSDV, NCBITAXON, UBERON, WBLS, ZFS
from src.util import get_logger
from src.utils.extra_prefixes import extra_prefixes_from_config

logger = get_logger(__name__)

# This pipeline's directory under intermediate_directory, and its name in umls_mesh_owning_pipelines.
PIPELINE = "lifestage"

# For each ontology read from UberGraph: the roots whose subClassOf descendants are its stages. Each root set was
# checked against every live (non-deprecated) class the ontology defines on 2026-11-30:
#   - UBERON:0000105 "life cycle stage": 54 terms. This is UBERON's whole stage branch; it is outside the
#     "anatomical entity" root the anatomy pipeline walks, so no other pipeline takes these terms.
#   - HsapDv:0000000 and MmusDv:0000000 "life cycle stage": 239 and 134, every live term.
#   - WBls:0000075 "worm life stage": 774 of 774 live terms.
#   - FBdv has no single stage root. FBdv:00005259 "developmental stage", FBdv:00007012 "life stage" and
#     FBdv:00007013 "age" (the "day N of adulthood" terms) together cover its stages. The ~25 live FBdv classes
#     they leave out are processes (the embryonic mitotic cycles under GO:0008150 "biological_process",
#     "oogenesis", "spermatogenesis"), which are not stages.
# ZFS is not here: Babel's UberGraph does not load it, so it is read from zfs.owl (src/datahandlers/zfs.py).
UBERGRAPH_STAGE_ROOTS = {
    UBERON: [f"{UBERON}:0000105"],
    HSAPDV: [f"{HSAPDV}:0000000"],
    MMUSDV: [f"{MMUSDV}:0000000"],
    FBDV: [f"{FBDV}:00005259", f"{FBDV}:00007012", f"{FBDV}:00007013"],
    WBLS: [f"{WBLS}:0000075"],
}

# ZFS:0100000 "zebrafish stage" is the root of all 54 live ZFS stages in zfs.owl.
ZFS_STAGE_ROOT = f"{ZFS}:0100000"

# Classes under a root that are annotation placeholders, not stages: model organism databases use them when an
# observation's stage is not known or not restricted. As LifeStage cliques they would only add a Name Resolver
# hit for "unknown". Neither has subclasses (checked 2026-11-30), so excluding them drops nothing else.
PLACEHOLDER_STAGES = {
    f"{ZFS}:0000000": "unknown",
    f"{WBLS}:0000002": "all stages Ce",
}

# The one species each species-specific stage ontology describes. UBERON's stages are pan-species, so it has
# no entry.
SPECIES_TAXA = {
    HSAPDV: f"{NCBITAXON}:9606",  # Homo sapiens
    MMUSDV: f"{NCBITAXON}:10090",  # Mus musculus
    ZFS: f"{NCBITAXON}:7955",  # Danio rerio
    FBDV: f"{NCBITAXON}:7227",  # Drosophila melanogaster
    WBLS: f"{NCBITAXON}:6239",  # Caenorhabditis elegans
}


def write_ubergraph_ids(prefix, outfile):
    """Write ``prefix``'s stages (every UberGraph subclass of its roots) as ``CURIE\tbiolink:LifeStage``."""
    if prefix not in UBERGRAPH_STAGE_ROOTS:
        raise ValueError(f"{prefix} is not read from UberGraph; known: {sorted(UBERGRAPH_STAGE_ROOTS)}")
    roots = [(root, LIFE_STAGE) for root in UBERGRAPH_STAGE_ROOTS[prefix]]
    excluded = [curie for curie in PLACEHOLDER_STAGES if curie.startswith(f"{prefix}:")]
    obo.write_obo_ids(roots, outfile, [LIFE_STAGE], exclude=excluded)


def write_zfs_ids(zfs_owl, ids_outfile, labels_outfile):
    """Write the ZFS stages from zfs.owl as an ids file, and their labels, which UberGraph cannot supply."""
    excluded = {curie for curie in PLACEHOLDER_STAGES if curie.startswith(f"{ZFS}:")}
    zfs.write_zfs_ids_and_labels(zfs_owl, ZFS_STAGE_ROOT, LIFE_STAGE, ids_outfile, labels_outfile, exclude=excluded)


def write_taxa(prefix, idsfile, outfile):
    """Write a ``CURIE\tNCBITaxon:N`` row for every identifier in ``prefix``'s ids file.

    NodeFactory reads ``<download_directory>/<prefix>/taxa`` to fill a node's ``taxa``. A species stage
    ontology covers one species, so its taxon is a property of the prefix, not of each term.
    """
    if prefix not in SPECIES_TAXA:
        raise ValueError(f"{prefix} stages are not species-specific, so they have no taxa file")
    taxon = SPECIES_TAXA[prefix]
    count = 0
    with open(idsfile) as inf, open(outfile, "w") as outf:
        for line in inf:
            curie = line.split("\t", 1)[0].strip()
            if not curie.startswith(f"{prefix}:"):
                raise ValueError(f"{idsfile} has {curie!r}, which is not a {prefix} identifier")
            outf.write(f"{curie}\t{taxon}\n")
            count += 1
    if count == 0:
        raise ValueError(f"{idsfile} is empty, so {prefix} would get no taxa")


def write_mesh_ids(outfile, mesh_registry):
    """Write the lifestage ids/MESH: MeSH tree B05.500 "Life Cycle Stages", minus the protozoan cell forms in it,
    which anatomy owns. Both are declared in src/datahandlers/mesh/tree_numbers.py."""
    mesh.write_pipeline_ids(PIPELINE, outfile, mesh_registry)


def write_umls_ids(mrsty, outfile, *, mesh_ownership):
    """Write the lifestage ids/UMLS: exactly the CUIs that follow a lifestage MeSH descriptor.

    No UMLS semantic type selects stages cleanly (UMLS files them under Temporal Concept, Age Group or
    Embryonic Structure alongside many non-stages), so the category map is empty and every CUI here comes
    from umls.apply_mesh_ownership().
    """
    umls.write_umls_ids(mrsty, {}, outfile, mesh_ownership=mesh_ownership, pipeline=PIPELINE)


def build_umls_relationships(mrconso, idfile, outfile, metadata_yaml):
    """Concord each lifestage CUI to its MeSH codes in MRCONSO."""
    umls.build_sets(mrconso, idfile, outfile, {"MSH": MESH}, provenance_metadata_yaml=metadata_yaml)


def build_compendia(concordances, metadata_yamls, identifiers, icrdf_filename, mesh_ownership):
    """Glom the lifestage ids and concords and write LifeStage.txt.

    :param concordances: concord files, glommed in order after every ids file.
    :param metadata_yamls: the concords' and ids' metadata YAMLs, recorded in the compendium metadata.
    :param identifiers: ids files (``CURIE\\tbiolink:Type``).
    :param icrdf_filename: the information-content file.
    :param mesh_ownership: the umls_mesh_ownership rule's file; concord pairs naming a CUI another pipeline
        owns are skipped (umls.read_cuis_owned_elsewhere).
    """
    owned_elsewhere = umls.read_cuis_owned_elsewhere(mesh_ownership, PIPELINE)
    unique_prefixes = unique_prefixes_from_config("lifestage_unique_prefixes")
    dicts = {}
    for ifile in identifiers:
        logger.info("loading %s", ifile)
        new_identifiers, _types = read_identifier_file(ifile)
        glom(dicts, new_identifiers, unique_prefixes=unique_prefixes)
    for infile in concordances:
        logger.info("loading %s", infile)
        glom(
            dicts,
            umls.skip_pairs_owned_elsewhere(read_concord_pairs(infile), owned_elsewhere),
            unique_prefixes=unique_prefixes,
        )
    sets = {frozenset(x) for x in dicts.values()}
    baretype = LIFE_STAGE.split(":")[-1]
    # MESH and UMLS, which Biolink does not register for LifeStage: see config.yaml:
    # lifestage_extra_prefixes_by_biolink_class.
    write_compendium(
        metadata_yamls,
        sets,
        f"{baretype}.txt",
        LIFE_STAGE,
        {},
        extra_prefixes=extra_prefixes_from_config("lifestage_extra_prefixes_by_biolink_class")(LIFE_STAGE),
        icrdf_filename=icrdf_filename,
    )
