"""The food pipeline: Food.txt from FoodOn, FooDB and UMLS "Food" concepts.

Its identifier sources are FoodOn's food classes (src/datahandlers/foodon.py), FooDB's foods
(src/datahandlers/foodb.py), MeSH's J02 Food and Beverages descriptors (food's section of
src/datahandlers/mesh/tree_numbers.py, which takes foods MeSH also files under chemical, anatomy and taxon trees), and
the UMLS CUIs rule umls_mesh_ownership gives this pipeline: those whose descriptor food owns, and those whose only UMLS
semantic type is T168 "Food" that no other pipeline holds (umls.compute_semantic_type_owners()). UMLS links CUIs to
their MeSH descriptors; FoodOn and FooDB join through the hand-curated ArtisanalConcords releases
(src/datahandlers/artisanal_concords.py). Every clique is typed biolink:Food. docs/sources/FOODON/README.md has the
design.
"""

from collections import Counter

from src.babel_utils import write_compendium
from src.categories import FOOD
from src.datahandlers import mesh, umls
from src.model.cliques import glom_from_files
from src.prefixes import MESH, UMLS
from src.util import get_logger

logger = get_logger(__name__)

# The food pipeline restricts no prefix: its concords are curated exact matches, and the curator accepted one food
# matching several terms on the other side. See food_unique_prefixes's absence in config.yaml.
FOOD_UNIQUE_PREFIXES = ()


def write_mesh_ids(outfile, mesh_registry):
    """Write the food pipeline's ids/MESH: J02 Food and Beverages less its carve-outs, including the descriptors MeSH
    also files in another pipeline's tree (food's section of src/datahandlers/mesh/tree_numbers.py)."""
    mesh.write_pipeline_ids("food", outfile, mesh_registry)


def build_umls_relationships(mrconso, umls_ids, mesh_ids, outfile, metadata_yaml):
    """Write food's UMLS concord: each food CUI to its MeSH descriptor, limited to food's own ids/MESH.

    A food CUI owned by semantic type can also carry an atom of a descriptor nobody claims (a supplementary concept
    record, say); without the limit that descriptor would join the clique with no ids-file row.
    """
    with open(mesh_ids) as inf:
        food_mesh = {line.split("\t")[0] for line in inf if line.strip()}
    umls.build_sets(
        mrconso,
        umls_ids,
        outfile,
        {"MSH": MESH},
        acceptable_identifiers={MESH: food_mesh},
        provenance_metadata_yaml=metadata_yaml,
    )


def write_umls_ids(mesh_ownership, outfile):
    """Write the food pipeline's ``ids/UMLS``: exactly the CUIs the ownership file gives to food, typed biolink:Food.

    Food selects no CUI itself. Rule umls_mesh_ownership decides, for every pipeline at once, which CUIs are food's:
    those whose MeSH descriptor food owns, and those owned by semantic type. So a CUI food writes can never also be
    another pipeline's.
    """
    owned = umls.read_cuis_owned_by(mesh_ownership, "food")
    if not owned:
        raise ValueError(f"{mesh_ownership} gives the food pipeline no CUIs")
    with open(outfile, "w") as outf:
        for cui in sorted(owned):
            outf.write(f"{cui}\t{owned[cui]}\n")
    logger.info("food ids/UMLS: %d CUIs", len(owned))


def foreign_umls_drop_reason(parts, food_cuis, owned_elsewhere=frozenset()):
    """Why a food concord pair must be dropped, or None to keep it.

    A pair naming a UMLS CUI that is not in food's ids/UMLS is dropped: that CUI is another pipeline's (a MeSH owner's,
    or a CUI typed Food *and* something chemicals selects, such as "canola oil"), and glomming it here would put it in
    two compendia. So is a pair naming anything else the ownership file gives another pipeline (taxon's MeSH records
    with an NCBI Taxon registry number). The FoodOn or FooDB side of the pair stays in Food.txt through its own ids
    file.
    """
    for curie in (parts[0], parts[2]):
        if curie.startswith(f"{UMLS}:") and curie not in food_cuis:
            return "names a UMLS CUI the food pipeline does not own"
        if curie in owned_elsewhere:
            return "names an identifier another pipeline owns"
    return None


def classify_food_clique(equivalent_ids, types):
    """Every food clique is biolink:Food; the source-impact report's ``clique_classifier`` hook."""
    return FOOD


def compute_cliques_for_impact_report(concordances, identifiers, excluded_sources=(), *, mesh_ownership):
    """Load the food ids and concord files and return the clique state without writing compendia.

    Thin wrapper over :func:`src.model.cliques.glom_from_files`; build_compendia() calls it too, so the
    source-impact report replays the real build.

    :param mesh_ownership: rule umls_mesh_ownership's file. A concord pair naming a CUI it does not give to food is
        dropped (foreign_umls_drop_reason()).
    :returns: (dicts, types) where dicts is the glom dict-of-sets and types maps CURIE to its declared biolink type
    """
    if mesh_ownership is None:
        raise ValueError("The food pipeline needs rule umls_mesh_ownership's file: it says which CUIs are food's")
    food_cuis = frozenset(umls.read_cuis_owned_by(mesh_ownership, "food"))
    owned_elsewhere = umls.read_cuis_owned_elsewhere(mesh_ownership, "food")
    dropped = Counter()

    def concord_pair_filter(parts, infile, dicts):
        reason = foreign_umls_drop_reason(parts, food_cuis, owned_elsewhere)
        if reason is not None:
            dropped[(infile, reason)] += 1
        return reason is None

    result = glom_from_files(
        concordances,
        identifiers,
        unique_prefixes=FOOD_UNIQUE_PREFIXES,
        concord_pair_filter=concord_pair_filter,
        excluded_sources=excluded_sources,
    )
    for (infile, reason), count in sorted(dropped.items()):
        logger.info("dropped %d concord pairs from %s: %s", count, infile, reason)
    return result


def build_compendia(concordances, metadata_yamls, identifiers, icrdf_filename, *, mesh_ownership):
    """Write Food.txt: every food clique, typed biolink:Food.

    :param concordances: the food concord files (config.yaml: food_concords).
    :param identifiers: the food ids files (config.yaml: food_ids).
    :param mesh_ownership: rule umls_mesh_ownership's file.
    """
    dicts, types = compute_cliques_for_impact_report(concordances, identifiers, mesh_ownership=mesh_ownership)
    untyped = {curie for curie in dicts if curie not in types}
    if untyped:
        # Every member comes from an ids file or from a concord whose CURIEs are all in one: an ArtisanalConcords
        # release names only FoodOn food classes, FooDB foods and UMLS CUIs, and foreign CUIs are dropped above. A
        # member with no ids row is a FoodOn class the release names that this FoodOn build doesn't select, which
        # means the release and the pinned FoodOn have drifted apart.
        raise ValueError(f"{len(untyped)} food clique members have no ids-file row, e.g. {sorted(untyped)[:10]}")
    cliques = {frozenset(clique) for clique in dicts.values()}
    write_compendium(metadata_yamls, cliques, "Food.txt", FOOD, icrdf_filename=icrdf_filename)
