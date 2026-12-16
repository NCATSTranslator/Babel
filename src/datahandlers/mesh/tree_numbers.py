"""Which MeSH trees each Babel pipeline takes, declared once for all six (#735).

Babel puts MeSH descriptors into six pipelines' ``ids/MESH``, chosen by tree number. This module
is the single declaration of that split: each pipeline's section lists the trees it owns, the
Biolink type each one gets, and why. :func:`pipeline_spec` turns a section into the arguments of
:func:`src.datahandlers.mesh.write_ids`, which every ``write_mesh_ids()`` passes on unchanged.

**A tree owned by one pipeline and lying inside another pipeline's tree is excluded from the
other pipeline automatically.** Protein owns six subtrees of the D tree, and chemicals owns the
whole D01–D26 range, so chemicals' ``EXCLUDE`` entries and its ``scr_exclude_trees`` are derived
from protein's section. Before this module they were a second, hand-synced copy of protein's
list, and if the two drifted a descriptor went into both compendia or neither.

**A descriptor filed both in food's trees and in another pipeline's goes to food.** MeSH cross-lists foods:
``MESH:D000069463`` "Olive Oil" is in J02 Food and Beverages and in D10 Lipids, and "Milk" is in J02 and in A12
Body Fluids. Food's section is marked ``takes_cross_listed``, so every other pipeline excludes whatever food's
section selects (pipeline_spec()'s ``ceded_to``). That is decided per descriptor, from food's selection, rather
than by excluding the J02 tree, so a descriptor food carves out (``excluded_trees``: Dietary Proteins, Nutrients,
...) stays with its other owner.

Two ownership rules are deliberately *not* modelled here, because they don't key on tree numbers:

- A record with an NCBI Taxon registry number goes to taxon whatever its tree (#1240). That is
  decided in ``mesh.write_ids()`` from ``mesh_registry``.
- A UMLS CUI follows its MeSH descriptor (``rule umls_mesh_ownership``), which reads the
  ``ids/MESH`` files this module shapes. See docs/sources/UMLS/CuiFollowsMesh.md.

The pipeline names are ``config.yaml: umls_mesh_owning_pipelines``, the same names
``mesh.write_ids()`` takes as ``pipeline=``. Docs: docs/sources/MeSH/Ingestion.md.
"""

from dataclasses import dataclass

from src.categories import (
    ANATOMICAL_ENTITY,
    CELL,
    CELLULAR_COMPONENT,
    CHEMICAL_ENTITY,
    COMPLEX_MOLECULAR_MIXTURE,
    DISEASE,
    FOOD,
    ORGANISM_TAXON,
    PHENOTYPIC_FEATURE,
    POLYPEPTIDE,
    PROTEIN,
)

# The marker mesh.write_ids() drops a term for. It must sort first in a pipeline's ``order`` so that
# it beats every real type a term also has.
EXCLUDE = "EXCLUDE"

# The six pipelines that write an ids/MESH, keyed as MESH_PARTITION is. Each name must equal the pipeline's
# entry in config.yaml's umls_mesh_owning_pipelines (rule umls_mesh_ownership reads ids/MESH by that name) and the
# pipeline= that mesh.write_ids() takes; a unit test checks MESH_PARTITION's keys against config.yaml. Disease
# and protein get a _PIPELINE suffix only so they don't shadow the Biolink class constants of the same name.
ANATOMY = "anatomy"
CHEMICALS = "chemicals"
DISEASE_PIPELINE = "disease"
PROTEIN_PIPELINE = "protein"
TAXON = "taxon"
FOOD_PIPELINE = "food"

# How a pipeline's ``extra_vocab`` SCRs are filtered by the trees their descriptors are in. SCRs have
# no tree numbers of their own, so a pipeline that shares a tree with another needs one of these to
# split the SCRs the same way as the descriptors.
SCR_ALL = "all"  # take every SCR of the class (or none, if the pipeline has no extra_vocab)
SCR_INCLUDE_OWNED = "include_owned"  # only SCRs mapped to a descriptor in one of this pipeline's trees
SCR_EXCLUDE_CEDED = "exclude_ceded"  # drop SCRs mapped to a descriptor in a tree ceded to another pipeline


@dataclass(frozen=True)
class TreeAssignment:
    """One MeSH tree a pipeline owns, the Biolink type its terms get, and why.

    ``expect_terms`` says whether the tree is expected to hold at least one term. The pipeline
    test in tests/pipeline/test_mesh.py asserts it against the real download, so a branch NLM
    renames or empties fails loudly. Range fillers that are empty today are ``False``.
    """

    tree: str
    biolink_type: str
    rationale: str = ""
    expect_terms: bool = True


@dataclass(frozen=True)
class PipelinePartition:
    """One pipeline's section: its trees, in the order ``meshmap`` is built, and how it ranks types.

    ``trees`` may list a tree twice, once in a range and once more specifically. The later entry
    then overrides the type but keeps the earlier position, exactly as reassigning a dict key does.
    That position matters: mesh.write_ids() writes terms in the order the trees first reach them.

    ``excluded_trees`` are subtrees of the pipeline's own trees that it does not take: their terms are EXCLUDE for
    this pipeline, so a descriptor with any position in one is left out, whatever other positions it has.

    ``takes_cross_listed`` makes every other pipeline exclude the descriptors this section selects, wherever else
    MeSH files them. Only food sets it (see the module docstring).
    """

    trees: tuple
    order: tuple
    extra_vocab: tuple = ()  # (SCR class, biolink type) pairs
    scr_gating: str = SCR_ALL
    excluded_trees: tuple = ()  # TreeAssignments whose biolink_type is ignored
    takes_cross_listed: bool = False


@dataclass(frozen=True)
class MeshIdsSpec:
    """The arguments of mesh.write_ids() for one pipeline, apart from ``outfile`` and ``mesh_registry``."""

    pipeline: str
    meshmap: dict
    order: list
    extra_vocab: dict
    scr_include_trees: list | None
    scr_exclude_trees: list | None
    # The (meshmap, order) of each pipeline whose selected descriptors this one must exclude: those marked
    # takes_cross_listed. mesh.write_ids() selects their terms the same way and marks them EXCLUDE here.
    ceded_to: tuple = ()


def _tree_range(letter, first, last, biolink_type, empty=(), rationale=""):
    """Assignments for ``<letter><first>`` to ``<letter><last>``; codes in ``empty`` don't expect terms."""
    return tuple(
        TreeAssignment(f"{letter}{i:02d}", biolink_type, rationale, expect_terms=f"{letter}{i:02d}" not in empty)
        for i in range(first, last + 1)
    )


# ANATOMY
#
# A01–A20, with A11 Cells as CELL and A11.284 Cellular Structures as CELLULAR_COMPONENT.
_ANATOMY = PipelinePartition(
    trees=(
        *_tree_range("A", 1, 20, ANATOMICAL_ENTITY, rationale="Anatomy"),
        TreeAssignment("A11", CELL, "Cells"),
        TreeAssignment("A11.284", CELLULAR_COMPONENT, "Cellular Structures"),
    ),
    order=(CELLULAR_COMPONENT, CELL, ANATOMICAL_ENTITY),
)

# TAXON
#
# B01 Eukaryota, B02 Archaea, B03 Bacteria, B04 Viruses, B05 Organism Forms, and the SCR_Organism
# records. Records with an NCBI Taxon registry number are added by mesh.write_ids() (#1240).
_TAXON = PipelinePartition(
    trees=_tree_range("B", 1, 5, ORGANISM_TAXON, rationale="Organisms"),
    order=(ORGANISM_TAXON,),
    extra_vocab=(("SCR_Organism", ORGANISM_TAXON),),
)

# DISEASE
#
# C02 (Virus Diseases) and C03 (Parasitic Diseases) are intentionally absent. Before adding them,
# verify that MeSH terms in those trees have adequate cross-references to MONDO (our primary disease
# source) and/or HPO (our primary phenotype source) so that the resulting cliques are
# well-connected. Without those mappings the MeSH IDs would appear as isolated singletons in the
# disease compendium.
#
# C13 (formerly Female Urogenital Diseases and Pregnancy Complications) is not claimed: no descriptor
# in MeSH 2026 has a C13 tree number. Its former descriptors, such as D011248 "Pregnancy Complications",
# now sit in trees claimed here and stay in disease's ids/MESH. If NLM ever reuses C13, decide afresh:
# UNCLAIMED_EMPTY_TREES (below) makes the pipeline test fail when it gains terms, so that can't go unnoticed.
_DISEASE = PipelinePartition(
    trees=(
        TreeAssignment("C01", DISEASE, "Infections"),
        *_tree_range("C", 4, 12, DISEASE, rationale="Diseases"),
        *_tree_range("C", 14, 22, DISEASE, rationale="Diseases"),
        *_tree_range("C", 24, 26, DISEASE, rationale="Diseases"),
        TreeAssignment("C23", PHENOTYPIC_FEATURE, "Pathological Conditions, Signs and Symptoms"),
    ),
    order=(DISEASE, PHENOTYPIC_FEATURE),
)

# CHEMICALS
#
# Included as CHEMICAL_ENTITY (via the D01–D26 base range):
#   D01  Inorganic Chemicals
#   D02  Organic Chemicals
#   D03  Heterocyclic Compounds
#   D04  Polycyclic Compounds
#   D05  Macromolecular Substances, apart from protein's D05.500 and D05.875. D05.374 Micelles,
#        D05.750 Polymers and D05.937 Smart Materials stay CHEMICAL_ENTITY for now. TODO: give them
#        a more specific Biolink type if the Biolink Model gains one for non-protein macromolecules
#        (https://github.com/NCATSTranslator/Babel/issues/731).
#   D06  Hormones, Hormone Substitutes, and Hormone Antagonists
#   D08  Enzymes and Coenzymes, apart from protein's three enzyme subtrees. D08.211 Coenzymes (e.g.
#        NAD, Coenzyme A, FAD) are non-protein small molecules.
#   D09  Carbohydrates
#   D10  Lipids
#   D12  Amino Acids, Peptides, and Proteins (partly: see POLYPEPTIDE below, and protein's D12.776)
#   D13  Nucleic Acids, Nucleotides, and Nucleosides. Nucleotides such as NAD (D009243) also
#        appear in D08.211 (Coenzymes); CHEMICAL_ENTITY is the correct type for both.
#   D23  Biological Factors
#   D25  Biomedical and Dental Materials
#   D26  Pharmaceutical Preparations
#   D07, D11, D14–D19, D21–D22 and D24 have no terms in MeSH today, but are covered by the range.
#   D27 (Chemical Actions and Uses) is left out by the range.
#
# Included as POLYPEPTIDE: D12.125 Amino Acids, D12.644 Peptides.
# Included as COMPLEX_MOLECULAR_MIXTURE: D20 Complex Mixtures.
#
# The six protein subtrees are excluded automatically, because protein owns them (below). SCR_Chemical
# records mapped to a descriptor in one of them are left to protein in the same way.
#
# An edge case this doesn't handle: SCR_Chemical records that are proteins but are mapped to a
# non-protein descriptor (e.g. scorpion venom toxins under D23 Biological Factors) stay chemicals.
_CHEMICALS = PipelinePartition(
    trees=(
        *_tree_range(
            "D",
            1,
            26,
            CHEMICAL_ENTITY,
            empty=("D07", "D11", "D14", "D15", "D16", "D17", "D18", "D19", "D21", "D22", "D24"),
            rationale="Chemicals and Drugs",
        ),
        TreeAssignment("D12.125", POLYPEPTIDE, "Amino Acids"),
        TreeAssignment("D12.644", POLYPEPTIDE, "Peptides"),
        TreeAssignment("D20", COMPLEX_MOLECULAR_MIXTURE, "Complex Mixtures"),
    ),
    order=(POLYPEPTIDE, COMPLEX_MOLECULAR_MIXTURE, CHEMICAL_ENTITY),
    extra_vocab=(("SCR_Chemical", CHEMICAL_ENTITY),),
    scr_gating=SCR_EXCLUDE_CEDED,
)

# PROTEIN
#
# The protein subtrees of the D tree, which chemicals cedes:
#   D12.776  Proteins (entire subtree)
#   D05.500  Multiprotein Complexes
#   D05.875  Protein Aggregates
#   D08.811  Enzymes
#   D08.622  Enzyme Precursors
#   D08.244  Cytochromes
# D05 and D08 are narrowed to these subtrees, so that their non-protein subtrees (Micelles, Polymers,
# Smart Materials; Coenzymes) and the SCRs mapped to them stay with chemicals.
#
# Only SCR_Chemical records mapped to a descriptor in one of these trees are taken.
_PROTEIN = PipelinePartition(
    trees=(
        TreeAssignment("D12.776", PROTEIN, "Proteins"),
        TreeAssignment("D05.500", PROTEIN, "Multiprotein Complexes"),
        TreeAssignment("D05.875", PROTEIN, "Protein Aggregates"),
        TreeAssignment("D08.811", PROTEIN, "Enzymes"),
        TreeAssignment("D08.622", PROTEIN, "Enzyme Precursors"),
        TreeAssignment("D08.244", PROTEIN, "Cytochromes"),
    ),
    order=(PROTEIN,),
    extra_vocab=(("SCR_Chemical", PROTEIN),),
    scr_gating=SCR_INCLUDE_OWNED,
)

# FOOD
#
# J02 Food and Beverages, as FOOD. MeSH files many foods in J02 *and* in another pipeline's tree (Olive Oil in D10,
# Milk in A12, Vegetables in B01), and food takes those (takes_cross_listed). J02 also files classes that are
# nutrients or concepts rather than foods; these subtrees are carved out, and their descriptors stay with whatever
# other pipeline owns them, or none:
_FOOD = PipelinePartition(
    trees=(TreeAssignment("J02", FOOD, "Food and Beverages"),),
    order=(FOOD,),
    excluded_trees=(
        TreeAssignment("J02.500.428", EXCLUDE, "Dietary Proteins: protein classes, which protein's D12.776 owns"),
        TreeAssignment("J02.500.681", EXCLUDE, "Nutrients: Vitamins, Micronutrients, Trace Elements"),
        TreeAssignment("J02.500.514", EXCLUDE, "Food Ingredients: additives, preservatives, flavoring, sweeteners"),
        TreeAssignment("J02.500.362", EXCLUDE, "Dietary Carbohydrates: sugars, which chemicals' D09 owns"),
        TreeAssignment("J02.500.400", EXCLUDE, "Dietary Fiber: fiber, resistant starch, prebiotics"),
        TreeAssignment("J02.750", EXCLUDE, "Sustenance: Food Deserts and the like, concepts rather than foods"),
        TreeAssignment("J02.500.590", EXCLUDE, "Meals: Breakfast, Lunch, Snacks, which are occasions"),
    ),
    takes_cross_listed=True,
)

# The registry itself: each MeSH-owning pipeline's section, keyed by its config.yaml pipeline name.
# pipeline_spec() turns one section into mesh.write_ids() arguments; validate_partition() checks the whole.
MESH_PARTITION = {
    ANATOMY: _ANATOMY,
    CHEMICALS: _CHEMICALS,
    DISEASE_PIPELINE: _DISEASE,
    PROTEIN_PIPELINE: _PROTEIN,
    TAXON: _TAXON,
    FOOD_PIPELINE: _FOOD,
}

# Trees no pipeline claims because MeSH has no terms in them, as opposed to trees left out for a reason that
# still holds when they have terms (C02 and C03, D27). The pipeline test in tests/pipeline/test_mesh.py asserts
# each one is still empty, so a descriptor NLM files under one fails that test instead of silently dropping out
# of every compendium. If it fails, decide which pipeline should own the tree and move it into that section.
UNCLAIMED_EMPTY_TREES = (
    # Formerly Female Urogenital Diseases and Pregnancy Complications; empty since MeSH 2026 (see DISEASE).
    "C13",
)


def _is_within(tree, ancestor):
    """True if MeSH tree number ``tree`` is ``ancestor`` or lies below it."""
    return tree == ancestor or tree.startswith(ancestor + ".")


def ceded_trees(pipeline, partition=None):
    """The trees other pipelines own that lie strictly inside one of ``pipeline``'s, in their declared order."""
    partition = partition or MESH_PARTITION
    own = [t.tree for t in partition[pipeline].trees]
    ceded = []
    for other, section in partition.items():
        if other == pipeline:
            continue
        for assignment in section.trees:
            if assignment.tree not in ceded and any(
                _is_within(assignment.tree, mine) and assignment.tree != mine for mine in own
            ):
                ceded.append(assignment.tree)
    return ceded


def validate_partition(partition=None):
    """Raise ValueError unless every MeSH tree has a single owner that ceded_trees() can resolve.

    A tree inside another pipeline's tree is allowed: the outer pipeline excludes it (ceded_trees()).
    Two layouts can't be resolved that way, and are rejected:

    - The same tree owned twice, since neither pipeline would exclude it.
    - A pipeline owning a tree inside a tree it cedes, i.e. three levels of nesting (chemicals owns D12,
      protein D12.776, and chemicals D12.776.100). The ceded tree is EXCLUDE for the outer pipeline, and
      EXCLUDE ranks first in ``order``, so its own inner tree would be dropped there too; and the middle
      pipeline cedes that inner tree in turn, so its terms would end up in neither ids/MESH. Supporting this
      would need ceded_trees() to subtract the outer pipeline's own subtrees, which nothing needs today.
    """
    partition = partition or MESH_PARTITION
    for pipeline, section in partition.items():
        for excluded in section.excluded_trees:
            if not any(_is_within(excluded.tree, t.tree) and excluded.tree != t.tree for t in section.trees):
                raise ValueError(f"{pipeline} excludes MeSH tree {excluded.tree}, which is not inside one of its trees")
    owners = {}
    for pipeline, section in partition.items():
        for assignment in section.trees:
            previous = owners.setdefault(assignment.tree, pipeline)
            if previous != pipeline:
                raise ValueError(f"MeSH tree {assignment.tree} is owned by both {previous} and {pipeline}")
    for pipeline, section in partition.items():
        for ceded in ceded_trees(pipeline, partition):
            for assignment in section.trees:
                if assignment.tree != ceded and _is_within(assignment.tree, ceded):
                    raise ValueError(
                        f"{pipeline} owns MeSH tree {assignment.tree}, inside {ceded}, which it cedes to "
                        f"{owners[ceded]}; its terms would be excluded from both pipelines"
                    )


def pipeline_spec(pipeline, partition=None):
    """Return the mesh.write_ids() arguments for ``pipeline``, with ceded trees excluded."""
    partition = partition or MESH_PARTITION
    validate_partition(partition)
    section = partition[pipeline]
    meshmap = {}
    for assignment in section.trees:
        meshmap[assignment.tree] = assignment.biolink_type
    ceded = ceded_trees(pipeline, partition)
    for tree in ceded:
        meshmap[tree] = EXCLUDE
    for excluded in section.excluded_trees:
        meshmap[excluded.tree] = EXCLUDE
    ceded_to = tuple(
        (_own_meshmap(other_section), [EXCLUDE, *other_section.order])
        for other, other_section in partition.items()
        if other != pipeline and other_section.takes_cross_listed
    )
    # A ceded_to pipeline's descriptors are marked EXCLUDE by mesh.write_ids(), which ranks EXCLUDE first itself.
    order = [EXCLUDE, *section.order] if ceded or section.excluded_trees else list(section.order)
    owned = list(dict.fromkeys(a.tree for a in section.trees))
    if section.scr_gating == SCR_INCLUDE_OWNED:
        scr_include_trees, scr_exclude_trees = owned, None
    elif section.scr_gating == SCR_EXCLUDE_CEDED:
        scr_include_trees, scr_exclude_trees = None, ceded
    elif section.scr_gating == SCR_ALL:
        scr_include_trees = scr_exclude_trees = None
    else:
        raise ValueError(f"Unknown SCR gating {section.scr_gating!r} for {pipeline}")
    return MeshIdsSpec(
        pipeline=pipeline,
        meshmap=meshmap,
        order=order,
        extra_vocab=dict(section.extra_vocab),
        scr_include_trees=scr_include_trees,
        scr_exclude_trees=scr_exclude_trees,
        ceded_to=ceded_to,
    )


def _own_meshmap(section):
    """A section's own trees and excluded trees as a meshmap, ignoring what it cedes to others: the trees whose
    terms it selects, which is what a pipeline that cedes cross-listed descriptors to it must exclude."""
    meshmap = {a.tree: a.biolink_type for a in section.trees}
    for excluded in section.excluded_trees:
        meshmap[excluded.tree] = EXCLUDE
    return meshmap
