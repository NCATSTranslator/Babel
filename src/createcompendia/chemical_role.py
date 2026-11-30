"""ChemicalRole compendium: what a chemical does, as opposed to what it is (#101, #390).

Each vocabulary draws its own line between the two, and this compendium takes the "does" side of each:

- ChEBI: everything under ``CHEBI:50906`` "role". ChEBI's role and ``CHEBI:24431`` "chemical entity" branches are
  disjoint roots, so chemicals' ids/CHEBI never holds a role.
- MeSH: descriptors in D27 (Chemical Actions and Uses) and in no tree another pipeline owns; chemical role's
  section of src/datahandlers/mesh/tree_numbers.py says why.
- UMLS: the CUIs rule umls_mesh_ownership gives this pipeline because their MeSH descriptor is one of those
  ("a CUI follows its MeSH descriptor", docs/sources/UMLS/CuiFollowsMesh.md). No semantic type is selected here:
  semantic types don't separate chemicals from roles ("Glucocorticoids" is a Hormone CUI, "Fluorescent Dyes" an
  Indicator), and MeSH does.

The ChEBI and MeSH ids are owned outright (umls.ids_owned_outright()): every other pipeline's compendium build skips
a concord pair naming one, so a role can't reach a chemical clique as a concord-only member, which is how roles
such as ``CHEBI:35482`` "opioid analgesic" were typed ``ChemicalEntity`` before this compendium existed.

Wikidata's MeSH<->ChEBI cross-references join a MeSH role to its ChEBI role. Biolink's ChemicalRole lists only
CHEBI as an id_prefix, so MESH and UMLS are extra prefixes: CHEBI leads a clique that has one, and a clique without
a ChEBI role is kept, led by its MeSH or UMLS id.
"""

import src.datahandlers.mesh as mesh
import src.datahandlers.umls as umls
from src.babel_utils import read_identifier_file, unique_prefixes_from_config, write_compendium
from src.categories import CHEMICAL_ROLE
from src.createcompendia.chemicals import fetch_wikidata_mesh_chebi_pairs
from src.metadata.provenance import write_concord_metadata, write_metadata
from src.model.cliques import glom_from_files
from src.prefixes import CHEBI, MESH, UMLS
from src.ubergraph import UberGraph
from src.util import get_logger

logger = get_logger(__name__)

# This pipeline's name in config.yaml's umls_mesh_owning_pipelines and the MeSH tree registry.
PIPELINE = "chemical_role"

# The root of ChEBI's role branch. It has no parents: ChEBI keeps roles apart from CHEBI:24431 "chemical entity".
CHEBI_ROLE = f"{CHEBI}:50906"


def write_chebi_ids(outfile, metadata_yaml):
    """Write CHEBI:50906 "role" and every ChEBI descendant of it as a ChemicalRole identifier, sorted."""
    descendants = UberGraph().get_subclasses_of(CHEBI_ROLE)
    role_ids = sorted({d["descendent"] for d in descendants if d["descendent"].startswith(f"{CHEBI}:")})
    # An UberGraph query for a renamed class returns no rows rather than an error (docs/sources/AGENTS.md).
    if CHEBI_ROLE not in role_ids:
        raise RuntimeError(f"UberGraph returned no ChEBI descendants of {CHEBI_ROLE}, not even itself")
    with open(outfile, "w") as idfile:
        for curie in role_ids:
            idfile.write(f"{curie}\t{CHEMICAL_ROLE}\n")

    write_metadata(
        metadata_yaml,
        typ="transform",
        name="ChEBI roles",
        description=f"All ChEBI descendants of {CHEBI_ROLE} (role), retrieved from UberGraph",
        sources=[{"type": "UberGraph", "name": "ChEBI via UberGraph", "url": "https://ubergraph.apps.renci.org/"}],
        counts={"count_ids": len(role_ids)},
    )


def write_mesh_ids(outfile, mesh_registry):
    """Write the chemical role ids/MESH: D27 descriptors in no other pipeline's tree (tree_numbers.py)."""
    mesh.write_pipeline_ids(PIPELINE, outfile, mesh_registry)


def write_umls_ids(mrsty, outfile, *, mesh_ownership):
    """Write the CUIs MeSH ownership gives this pipeline, typed ChemicalRole. No semantic type is selected."""
    umls.write_umls_ids(mrsty, {}, outfile, mesh_ownership=mesh_ownership, pipeline=PIPELINE)


def build_umls_relationships(mrconso, umls_ids_file, outfile, metadata_yaml):
    """Concord each chemical role CUI to its MeSH descriptor."""
    umls.build_sets(mrconso, umls_ids_file, outfile, {"MSH": MESH}, provenance_metadata_yaml=metadata_yaml)


def build_wikidata_relationships(chebi_ids_file, mesh_ids_file, outfile, metadata_yaml):
    """Write the Wikidata MeSH<->ChEBI cross-references whose MeSH and ChEBI ids are both chemical roles.

    A pair with one side a role and the other not (a substance's ChEBI id beside its D27 action class, say) is a
    cross-reference between a chemical and a role, not an equivalence, and is left out.
    """
    known_ids = set(read_identifier_file(chebi_ids_file)[1]) | set(read_identifier_file(mesh_ids_file)[1])
    kept = 0
    with open(outfile, "w") as outf:
        for mesh_id, chebi_id in sorted(fetch_wikidata_mesh_chebi_pairs()):
            if mesh_id in known_ids and chebi_id in known_ids:
                outf.write(f"{mesh_id}\txref\t{chebi_id}\n")
                kept += 1
    if not kept:
        raise RuntimeError("No Wikidata MeSH<->ChEBI cross-reference joins two chemical roles")

    write_concord_metadata(
        metadata_yaml,
        name="chemical_role.build_wikidata_relationships()",
        sources=[{"type": "Wikidata", "name": "Wikidata SPARQL query"}],
        description="Wikidata entities with both a MeSH and a ChEBI ID, limited to the chemical role id lists.",
        concord_filename=outfile,
    )


def compute_cliques_for_impact_report(concordances, identifiers, excluded_sources=(), *, mesh_ownership=None):
    """Glom the chemical role ids and concords into cliques, without writing a compendium.

    build_compendia() calls this, so a source-impact report computes the same cliques as the build.

    :param mesh_ownership: the umls_mesh_ownership rule's file; concord pairs naming an identifier another pipeline
        owns are skipped (umls.read_cuis_owned_elsewhere). None skips nothing.
    :returns: (dicts, types), as from glom_from_files().
    """
    owned_elsewhere = umls.read_cuis_owned_elsewhere(mesh_ownership, PIPELINE)
    return glom_from_files(
        concordances,
        identifiers,
        unique_prefixes=unique_prefixes_from_config("chemical_role_unique_prefixes"),
        concord_pair_filter=lambda parts, infile, dicts: (
            not umls.names_cui_owned_elsewhere(parts[0], parts[2], owned_elsewhere)
        ),
        excluded_sources=excluded_sources,
    )


def build_compendia(concordances, metadata_yamls, identifiers, icrdf_filename, *, mesh_ownership):
    """Build ChemicalRole.txt from the id lists and concords."""
    dicts, _ = compute_cliques_for_impact_report(concordances, identifiers, mesh_ownership=mesh_ownership)
    idsets = {frozenset(x) for x in dicts.values()}
    logger.info("Writing %d chemical role cliques", len(idsets))
    write_compendium(
        metadata_yamls,
        idsets,
        f"{CHEMICAL_ROLE.split(':')[-1]}.txt",
        CHEMICAL_ROLE,
        {},
        # Biolink registers only CHEBI for ChemicalRole; without these, write_compendium() would silently drop the
        # MeSH and UMLS members, and every clique with no ChEBI role along with them.
        extra_prefixes=[MESH, UMLS],
        icrdf_filename=icrdf_filename,
    )
