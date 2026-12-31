"""ChemicalRole compendium: what a chemical does, as opposed to what it is (#101, #390).

Each vocabulary draws its own line between the two, and this compendium takes the "does" side of each:

- ChEBI: everything under ``CHEBI:50906`` "role". ChEBI's role and ``CHEBI:24431`` "chemical entity" branches are
  disjoint roots, so chemicals' ids/CHEBI never holds a role.
- MeSH: descriptors in D27 (Chemical Actions and Uses) and in no tree another pipeline owns; chemical role's
  section of src/datahandlers/mesh/tree_numbers.py says why.
- UMLS: the CUIs whose MeSH atoms, entry terms included, all point at those descriptors, if UMLS types them as a
  substance, and not as a protein unless the CUI is a descriptor's main heading (write_umls_ids()). Semantic types
  alone don't separate chemicals from roles ("Glucocorticoids" is a Hormone CUI, "Fluorescent Dyes" an Indicator);
  MeSH does.

All three are owned outright (umls.ids_owned_outright()): every other MeSH-owning pipeline drops these CUIs from its
ids/UMLS, and its compendium build skips a concord pair naming any of these ids. So a role can't reach a chemical
clique as a concord-only member, which is how roles such as ``CHEBI:35482`` "opioid analgesic" were typed
``ChemicalEntity`` before this compendium existed.

Wikidata's MeSH<->ChEBI cross-references join a MeSH role to its ChEBI role, and a hand-curated file adds the links it
lacks (build_manual_relationships()). Biolink's ChemicalRole lists only
CHEBI as an id_prefix, so MESH and UMLS are extra prefixes: CHEBI leads a clique that has one, and a clique without
a ChEBI role is kept, led by its MeSH or UMLS id (config.yaml: chemical_role_extra_prefixes_by_biolink_class, until
#1546).

Some identifiers are in no ids file and reach the output only through a cross-reference to a role. Every other pipeline
skips that cross-reference, so this one has to keep it or the identifier stops normalizing: KEGG's compounds for terms
such as "Acceptor" (build_chebi_relationships()) and two MeSH descriptors (MESH_ROLES_OUTSIDE_D27).
docs/sources/CHEBI/scripts/find_ids_linked_only_to_roles.py finds them in a finished build.
"""

from collections import defaultdict

import src.datahandlers.mesh as mesh
import src.datahandlers.umls as umls
from src.babel_utils import read_identifier_file, unique_prefixes_from_config, write_compendium
from src.categories import CHEMICAL_ROLE
from src.createcompendia.chemicals import (
    fetch_wikidata_mesh_chebi_pairs,
    read_chebi_replacements,
    redirect_retired_chebi_ids,
)
from src.metadata.provenance import write_concord_metadata, write_metadata
from src.model.cliques import glom_from_files
from src.model.intermediates import read_concord_pairs, write_manual_concord
from src.predicates import HAS_ALTERNATIVE_ID
from src.prefixes import CHEBI, KEGGCOMPOUND, MESH, UMLS
from src.properties import PropertyList
from src.ubergraph import UberGraph
from src.util import Text, get_logger
from src.utils.extra_prefixes import extra_prefixes_from_config

logger = get_logger(__name__)

# This pipeline's name in the MeSH tree registry and the UMLS ownership file.
PIPELINE = "chemical_role"

# The root of ChEBI's role branch. It has no parents: ChEBI keeps roles apart from CHEBI:24431 "chemical entity".
CHEBI_ROLE = f"{CHEBI}:50906"


def write_chebi_ids(outfile, metadata_yaml, secondary_ids, compounds):
    """Write CHEBI:50906 "role" and every ChEBI descendant of it as a ChemicalRole identifier, sorted.

    A role that UberGraph still lists but ChEBI has retired is written as its replacement, as chemicals.write_chebi_ids()
    does. write_compendium() adds the retired ID to its replacement's clique, so listing it here too would put it in two
    cliques (#1125), and write_secondary_chebi_ids() would raise. If ChEBI merged the role into a chemical, the
    replacement is in chemicals' ids/CHEBI too, and chemicals.check_no_ids_owned_elsewhere() fails the build.

    :param secondary_ids: ChEBI's secondary_ids.tsv (read_chebi_replacements()).
    :param compounds: ChEBI's compounds.tsv (likewise).
    """
    descendants = UberGraph().get_subclasses_of(CHEBI_ROLE)
    listed = {d["descendent"] for d in descendants if d["descendent"].startswith(f"{CHEBI}:")}
    # An UberGraph query for a renamed class returns no rows rather than an error (docs/sources/AGENTS.md).
    if CHEBI_ROLE not in listed:
        raise RuntimeError(f"UberGraph returned no ChEBI descendants of {CHEBI_ROLE}, not even itself")
    replacements = read_chebi_replacements(secondary_ids, compounds)
    retired = {curie: replacements[curie] for curie in sorted(listed) if curie in replacements}
    logger.info("Replaced %d retired ChEBI role(s) that UberGraph still lists: %s", len(retired), retired)
    role_ids = sorted({replacements.get(curie, curie) for curie in listed})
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


def write_secondary_chebi_ids(chebi_ids_file, properties_jsonl_gz_files, outfile):
    """Write the ChEBI secondary IDs of this pipeline's ChEBI roles, so that chemical role owns them outright too.

    build_compendia() writes each one after its role (write_compendium()'s HAS_ALTERNATIVE_ID properties), so a
    chemical concord naming one would otherwise put it in a chemical clique as well. Rule umls_mesh_ownership reads
    this file with the ids files, and every other pipeline's clique build then skips a pair naming one.

    make_chebi_relations() reads them from ChEBI's secondary_ids.tsv. The SDF has none, because roles have no structure.

    :raises RuntimeError: if no role has a secondary ID. ChEBI's December 2026 release has 86, so finding none means the
        property files or the ids file are wrong, and chemicals could take those IDs with nothing to stop it.
    :raises ValueError: if a role's secondary ID is also listed under an entry that is not a role, which would put
        it in a chemical clique through that entry's properties and in a role clique through the role's.
    """
    _, role_types = read_identifier_file(chebi_ids_file)
    properties = PropertyList()
    for path in properties_jsonl_gz_files:
        properties.add_properties_jsonl_gz(path)
    role_secondaries, other_secondaries = set(), set()
    for prop in properties.properties:
        if prop.predicate == HAS_ALTERNATIVE_ID and prop.value.startswith(f"{CHEBI}:"):
            (role_secondaries if prop.curie in role_types else other_secondaries).add(prop.value)
    shared = sorted(role_secondaries & (other_secondaries | set(role_types)))
    if shared:
        raise ValueError(
            f"{len(shared)} ChEBI secondary IDs of roles are also a role's primary ID or another entry's secondary ID, "
            f"so they would be in two cliques: {shared[:10]}"
        )
    if not role_secondaries:
        raise RuntimeError(f"No role in {chebi_ids_file} has a ChEBI secondary ID in {properties_jsonl_gz_files}")
    with open(outfile, "w") as idfile:
        for curie in sorted(role_secondaries):
            idfile.write(f"{curie}\t{CHEMICAL_ROLE}\n")
    logger.info("Wrote %d ChEBI secondary IDs of roles to %s", len(role_secondaries), outfile)


def write_mesh_ids(outfile, mesh_registry):
    """Write the chemical role ids/MESH: D27 descriptors in no other pipeline's tree (tree_numbers.py)."""
    mesh.write_pipeline_ids(PIPELINE, outfile, mesh_registry)


# UMLS semantic type tree numbers (MRSTY's STN column). A CUI on a role descriptor is only a ChemicalRole if UMLS
# calls it a substance (A1.4): the others are effects ("Serotonin Effect", Physiologic Function), findings or
# products that MeSH files as entry terms under an agent class, and stay wherever their semantic types put them
# (process, leftover UMLS). An "Amino Acid, Peptide, or Protein", Receptor or Enzyme CUI that is only an entry term of
# a role descriptor stays with protein ("Hemotoxins", "Antineoplastics, Monoclonal Antibodies"). One that is the
# descriptor's main heading is the descriptor's own concept, so it is a role whatever UMLS types it: UMLS calls
# "Protein Kinase Inhibitors" a protein, though most are small molecules, and leaving it with protein would split it
# from its descriptor, which chemical role owns (#1534).
UMLS_SUBSTANCE_TREE = "A1.4"
UMLS_PROTEIN_TREES = {
    "A1.4.1.2.1.7",  # Amino Acid, Peptide, or Protein
    "A1.4.1.1.3.6",  # Receptor
    "A1.4.1.1.3.3",  # Enzyme
}

# The main-heading CUIs that stay with protein anyway, because MeSH's scope note describes a class of proteins or
# peptides rather than an action any substance could have. Their descriptors are still roles, so each of these CUIs is
# in a different clique from its descriptor. Chosen by reading the scope notes (MeSH 2026) of all ten protein-typed
# main-heading CUIs in UMLS 2026AA. The other eight are inhibitors, hormones and agents of any structure, so they are
# roles:
#   C0003440 Antithrombins (MESH:D000991)
#   C0032082 Plant Growth Regulators (MESH:D010937)
#   C0036733 Serine Proteinase Inhibitors (MESH:D015842)
#   C0041242 Trypsin Inhibitors (MESH:D014361)
#   C1449702 Protein Kinase Inhibitors (MESH:D047428)
#   C1512474 Histone Deacetylase Inhibitors (MESH:D056572)
#   C1564892 Complement Inactivating Agents (MESH:D051056)
#   C4049839 HCV NS3-4A Protease Inhibitors (MESH:D000088802)
# A new release may add more: docs/sources/CHEBI/scripts/count_role_cuis_in_gene_process.py lists the protein-typed CUIs
# taken. Read the scope note of any that is not above, then add it to this list or to the constant.
PROTEIN_CLASS_CUIS = frozenset(
    {
        "C0018909",  # Hemagglutinins (MESH:D006388): antibodies, lectins and other agglutinins
        "C1562292",  # Incretins (MESH:D054795): "Peptides which stimulate INSULIN release"
    }
)


def get_role_mapped_cuis(mrconso, mesh_ids_file):
    """The bare CUIs whose MeSH atoms all point at this pipeline's MeSH ids (umls.get_cuis_mapped_only_to_mesh()).

    chemicals.write_umls_ids() leaves all of them out; write_umls_ids() here takes the substance-typed ones.
    """
    _, mesh_types = read_identifier_file(mesh_ids_file)
    return umls.get_cuis_mapped_only_to_mesh(mrconso, set(mesh_types))


def write_umls_ids(mrconso, mrsty, mesh_ids_file, outfile):
    """Write the substance-typed CUIs whose MeSH atoms all point at this pipeline's MeSH ids.

    A protein-typed one is written only if it is a descriptor's main heading, i.e. build_umls_relationships() would
    concord it to that descriptor, and is not in PROTEIN_CLASS_CUIS.

    These are not chosen by MeSH ownership: rule umls_mesh_ownership reads this file and records every CUI in it as
    owned outright by chemical role (umls.ids_owned_outright()), so every other MeSH-owning pipeline drops them.
    """
    mesh_role_cuis = get_role_mapped_cuis(mrconso, mesh_ids_file)
    # Every MeSH atom of a CUI in mesh_role_cuis is on a role descriptor, so its main heading, if any, is one too.
    main_heading_cuis = {Text.curie_suffix(curie) for curie in umls.read_cui_to_mesh_descriptors(mrconso)}
    semantic_type_trees = defaultdict(set)
    with open(mrsty) as inf:
        for line in inf:
            x = line.split("|")
            if x[0] in mesh_role_cuis:
                semantic_type_trees[x[0]].add(x[2])
    role_cuis = {
        cui
        for cui in mesh_role_cuis
        if any(t.startswith(UMLS_SUBSTANCE_TREE) for t in semantic_type_trees[cui])
        and (
            not semantic_type_trees[cui] & UMLS_PROTEIN_TREES
            or (cui in main_heading_cuis and cui not in PROTEIN_CLASS_CUIS)
        )
    }
    if not role_cuis:
        raise RuntimeError(f"No UMLS CUI maps only to the chemical role MeSH ids in {mesh_ids_file}")
    with open(outfile, "w") as idfile:
        for cui in sorted(role_cuis):
            idfile.write(f"{UMLS}:{cui}\t{CHEMICAL_ROLE}\n")


def build_umls_relationships(mrconso, umls_ids_file, outfile, metadata_yaml):
    """Concord each chemical role CUI to its MeSH descriptor."""
    umls.build_sets(mrconso, umls_ids_file, outfile, {"MSH": MESH}, provenance_metadata_yaml=metadata_yaml)


def build_chebi_relationships(chebi_ids_file, chebi_concord, outfile, metadata_yaml):
    """Write the ChEBI<->KEGG.COMPOUND cross-references of KEGG compounds that ChEBI lists only under roles.

    KEGG has compounds for generic participants in a reaction, such as ``KEGG.COMPOUND:C00028`` "Acceptor", which ChEBI
    lists under the role ``CHEBI:15339`` "acceptor". KEGG.COMPOUND has no ids file, so this cross-reference is all that
    puts such a compound in a compendium, and chemicals skips it because it names a role.

    A KEGG compound that ChEBI also lists under a chemical is left out: chemicals keeps it through that pair, so taking
    it here would put it in two compendia (``KEGG.COMPOUND:C00701`` is on ``CHEBI:18282`` "nucleobase", a role, and on
    ``CHEBI:22695``, a chemical). Only KEGG is read because the concord's other prefix, PUBCHEM.COMPOUND, is in
    chemicals' ids files. If KEGG.COMPOUND returns to config.yaml's chemical_ids, chemicals will have all of these, and
    this concord has to go.

    :param chebi_concord: the chemicals pipeline's ``concords/CHEBI`` (make_chebi_relations()), which covers every
        ChEBI entry, roles included.
    """
    role_ids = set(read_identifier_file(chebi_ids_file)[1])
    chebi_ids_by_kegg = defaultdict(set)
    for chebi_id, other_id in read_concord_pairs(chebi_concord):
        if other_id.startswith(f"{KEGGCOMPOUND}:"):
            chebi_ids_by_kegg[other_id].add(chebi_id)
    pairs = sorted(
        (chebi_id, kegg_id)
        for kegg_id, chebi_ids in chebi_ids_by_kegg.items()
        if chebi_ids <= role_ids
        for chebi_id in chebi_ids
    )
    if not pairs:
        raise RuntimeError(f"No {KEGGCOMPOUND} cross-reference in {chebi_concord} is only on chemical roles")
    with open(outfile, "w") as outf:
        for chebi_id, kegg_id in pairs:
            outf.write(f"{chebi_id}\txref\t{kegg_id}\n")

    write_concord_metadata(
        metadata_yaml,
        name="chemical_role.build_chebi_relationships()",
        description=f"ChEBI cross-references in {chebi_concord} to {KEGGCOMPOUND} compounds listed only under roles.",
        concord_filename=outfile,
    )


# MeSH descriptors outside D27 that Wikidata pairs with a ChEBI role and that no pipeline's ids/MESH has. Their only
# way into a compendium was that pair, in a ChemicalEntity clique with the role, so they stop normalizing unless the
# pair is kept here. Listed by name, rather than keeping any descriptor in no ids/MESH, because another pipeline's
# concords can name such a descriptor too, which would put it in two compendia (#1534). No concord in 2026jul22 but
# Wikidata's names these two. find_ids_linked_only_to_roles.py (module docstring) lists any that a later build adds.
MESH_ROLES_OUTSIDE_D27 = frozenset(
    {
        f"{MESH}:D000078622",  # Nutrients, on CHEBI:33284 "nutrient"
        f"{MESH}:D019587",  # Dietary Supplements, on CHEBI:50733 "nutraceutical"
    }
)


def build_wikidata_relationships(
    chebi_ids_file, mesh_ids_file, outfile, metadata_yaml, chebi_secondary_ids, chebi_compounds
):
    """Write the Wikidata MeSH<->ChEBI cross-references whose MeSH and ChEBI ids are both chemical roles.

    A MeSH id is a role if it is in this pipeline's ids/MESH or in MESH_ROLES_OUTSIDE_D27. A pair with one side a role
    and the other not (a substance's ChEBI id beside its D27 action class, say) is a cross-reference between a chemical
    and a role, not an equivalence, and is left out.

    A pair naming a ChEBI ID that a role has replaced is redirected to the role (redirect_retired_chebi_ids(), given
    ChEBI's secondary_ids.tsv and compounds.tsv). Chemicals redirects it too and then skips it, because chemical role owns
    the replacement, so without this the MeSH role would lose its ChEBI role.
    """
    chebi_roles = set(read_identifier_file(chebi_ids_file)[1])
    mesh_roles = set(read_identifier_file(mesh_ids_file)[1]) | MESH_ROLES_OUTSIDE_D27
    replacements = read_chebi_replacements(chebi_secondary_ids, chebi_compounds)
    # Chosen before redirecting: redirect_retired_chebi_ids() drops a retired ID's pair if any pair names the
    # replacement, and a chemical's pair with the role, which is left out here, must not count.
    role_pairs = [
        (mesh_id, chebi_id)
        for mesh_id, chebi_id in fetch_wikidata_mesh_chebi_pairs()
        if mesh_id in mesh_roles and replacements.get(chebi_id, chebi_id) in chebi_roles
    ]
    if not role_pairs:
        raise RuntimeError("No Wikidata MeSH<->ChEBI cross-reference joins two chemical roles")
    with open(outfile, "w") as outf:
        # No bad pairs: chemical_badxrefs.txt applies only to the chemicals pipeline's concords.
        for mesh_id, chebi_id in sorted(redirect_retired_chebi_ids(role_pairs, replacements, bad_pairs=())):
            outf.write(f"{mesh_id}\txref\t{chebi_id}\n")

    write_concord_metadata(
        metadata_yaml,
        name="chemical_role.build_wikidata_relationships()",
        sources=[{"type": "Wikidata", "name": "Wikidata SPARQL query"}],
        description="Wikidata entities with both a MeSH and a ChEBI ID, limited to the chemical role id lists.",
        concord_filename=outfile,
    )


def build_manual_relationships(manual_file, ids_files, outfile, metadata_yaml):
    """Write the hand-curated links between chemical roles (``input_data/manual_concords/chemical_role.txt``).

    For a pair that no source links, such as the ones Wikidata editors split. Chemical role's concords are read in
    config.yaml's order and this one comes first, so a reviewed row wins over a Wikidata pair that would put a second
    ChEBI or MeSH identifier in the clique.

    :param ids_files: this pipeline's ids files.
    :raises ValueError: if a row names an identifier that is neither in those files nor in MESH_ROLES_OUTSIDE_D27.
        glom() would add it to the role's clique all the same, which would put a chemical in ChemicalRole.txt as well
        as its own compendium. The listed descriptors are allowed because they are in no other compendium, and a row
        here is all that would keep one normalizing if Wikidata lost its link.
    """
    rows = write_manual_concord(manual_file, outfile)
    role_ids = MESH_ROLES_OUTSIDE_D27.union(*(read_identifier_file(path)[1] for path in ids_files))
    not_roles = sorted({curie for subject, _, obj in rows for curie in (subject, obj)} - role_ids)
    if not_roles:
        raise ValueError(f"{manual_file} names identifiers that aren't chemical roles: {not_roles}")

    write_concord_metadata(
        metadata_yaml,
        name="Manual Chemical Role Concords",
        description="Manually curated chemical role cross-references from the Babel repository",
        sources=[{"name": "Babel repository", "url": "https://github.com/NCATSTranslator/Babel"}],
        url="https://github.com/NCATSTranslator/Babel/blob/main/input_data/manual_concords/chemical_role.txt",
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


def build_compendia(
    concordances, metadata_yamls, identifiers, icrdf_filename, *, mesh_ownership, labels, properties_jsonl_gz_files=None
):
    """Build ChemicalRole.txt from the id lists and concords.

    properties_jsonl_gz_files carries the ChEBI secondary IDs (the chemicals pipeline's get_chebi_concord property
    file); write_compendium() adds each one after its primary CURIE. Chemical role owns them outright
    (write_secondary_chebi_ids()), so no chemical clique can take one too.

    labels is {CURIE: label} for the ChEBI entries newer than UberGraph's copy of ChEBI
    (chemicals.read_missing_chebi_labels()). write_chebi_ids() can write such an entry in place of a retired role, and
    without this a clique with no other label would have no preferred name and no synonym record. It is required so that
    a caller can't leave it out unnoticed. It overrides the labels files, so it must hold nothing else.
    """
    dicts, _ = compute_cliques_for_impact_report(concordances, identifiers, mesh_ownership=mesh_ownership)
    idsets = {frozenset(x) for x in dicts.values()}
    logger.info("Writing %d chemical role cliques", len(idsets))
    write_compendium(
        metadata_yamls,
        idsets,
        f"{CHEMICAL_ROLE.split(':')[-1]}.txt",
        CHEMICAL_ROLE,
        labels=labels,
        # Biolink registers only CHEBI for ChemicalRole; without the others, write_compendium() would silently drop
        # those members, and every clique with no ChEBI role along with them. See config.yaml:
        # chemical_role_extra_prefixes_by_biolink_class.
        extra_prefixes=extra_prefixes_from_config("chemical_role_extra_prefixes_by_biolink_class")(CHEMICAL_ROLE),
        icrdf_filename=icrdf_filename,
        properties_jsonl_gz_files=properties_jsonl_gz_files,
    )
