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

**A pipeline can also yield every descriptor it shares with another pipeline** (``yield_shared``).
MeSH files a descriptor in several trees, and a tree-level split can't decide which pipeline gets a
descriptor that is in two pipelines' trees side by side rather than one inside the other. Chemical
role uses this: it owns D27 (Chemical Actions and Uses), and MeSH files specific substances such as
High Fructose Corn Syrup under D27 next to their structural class in D01–D26, so a D27 descriptor in any other
pipeline's tree stays with that pipeline.

**A pipeline can also be given a single descriptor by name** (``descriptors``), whatever trees it is in, and every
other pipeline then leaves it out. This is for a descriptor MeSH files under what no tree rule can pick out:
``MESH:D015415`` "Biomarkers" is a role, but its tree, D23.101, also holds dozens of proteins and antigens. Only the
descriptor itself moves, not the ones below it or the SCRs mapped to it.

Two ownership rules are deliberately *not* modelled here, because they don't key on tree numbers:

- A record with an NCBI Taxon registry number goes to taxon whatever its tree (#1240). That is
  decided in ``mesh.write_ids()`` from ``mesh_registry``.
- A UMLS CUI follows its MeSH descriptor (``rule umls_mesh_ownership``), which reads the
  ``ids/MESH`` files this module shapes. See docs/sources/UMLS/CuiFollowsMesh.md.

The pipeline names are ``config.yaml: umls_mesh_owning_pipelines`` plus chemical role, whose UMLS CUIs are chosen
by chemical_role.write_umls_ids() instead of by ownership; they are the names ``mesh.write_ids()`` takes as
``pipeline=``. Docs: docs/sources/MeSH/Ingestion.md.
"""

from dataclasses import dataclass

from src.categories import (
    ANATOMICAL_ENTITY,
    CELL,
    CELLULAR_COMPONENT,
    CHEMICAL_ENTITY,
    CHEMICAL_ROLE,
    COMPLEX_MOLECULAR_MIXTURE,
    DISEASE,
    ORGANISM_TAXON,
    PHENOTYPIC_FEATURE,
    POLYPEPTIDE,
    PROTEIN,
)

# The marker mesh.write_ids() drops a term for. It must sort first in a pipeline's ``order`` so that
# it beats every real type a term also has.
EXCLUDE = "EXCLUDE"

# The six pipelines that write an ids/MESH, keyed as MESH_PARTITION is. Each name but chemical role's must equal the
# pipeline's entry in config.yaml's umls_mesh_owning_pipelines (rule umls_mesh_ownership reads ids/MESH by that name),
# and every name must equal the pipeline= that mesh.write_ids() takes; a unit test checks MESH_PARTITION's keys
# against config.yaml. Chemical
# role, disease and protein get a _PIPELINE suffix only so they don't shadow the Biolink class constants of the
# same name.
ANATOMY = "anatomy"
CHEMICAL_ROLE_PIPELINE = "chemical_role"
CHEMICALS = "chemicals"
DISEASE_PIPELINE = "disease"
PROTEIN_PIPELINE = "protein"
TAXON = "taxon"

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
class DescriptorAssignment:
    """One MeSH descriptor a pipeline is given by name, whatever its trees, the Biolink type it gets, and why."""

    descriptor: str  # A CURIE, e.g. "MESH:D015415"
    biolink_type: str
    rationale: str


@dataclass(frozen=True)
class PipelinePartition:
    """One pipeline's section: its trees, in the order ``meshmap`` is built, and how it ranks types.

    ``trees`` may list a tree twice, once in a range and once more specifically. The later entry
    then overrides the type but keeps the earlier position, exactly as reassigning a dict key does.
    That position matters: mesh.write_ids() writes terms in the order the trees first reach them.
    """

    trees: tuple
    order: tuple
    extra_vocab: tuple = ()  # (SCR class, biolink type) pairs
    scr_gating: str = SCR_ALL
    # True to leave out every descriptor that is also in a tree another pipeline owns (see the module docstring).
    # The other pipelines are unaffected: they keep such a descriptor as their own trees select it.
    yield_shared: bool = False
    # DescriptorAssignments: descriptors this pipeline takes by name. They override every pipeline's trees,
    # yield_shared included.
    descriptors: tuple = ()


@dataclass(frozen=True)
class MeshIdsSpec:
    """The arguments of mesh.write_ids() for one pipeline, apart from ``outfile`` and ``mesh_registry``."""

    pipeline: str
    meshmap: dict
    order: list
    extra_vocab: dict
    scr_include_trees: list | None
    scr_exclude_trees: list | None
    descriptors: dict  # CURIE -> biolink type: descriptors to write whatever their trees
    excluded_descriptors: frozenset  # CURIEs another pipeline is given by name, never to write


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
#   D27 (Chemical Actions and Uses) is left out by the range; chemical role owns it (CHEMICAL ROLE, below).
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

# CHEMICAL ROLE
#
# D27 Chemical Actions and Uses classifies chemicals by what they do ("Antidepressive Agents",
# "Fluorescent Dyes"), where D01–D26 classify them by what they are. A D27 descriptor is a role,
# typed CHEMICAL_ROLE, unless it is also in a tree another pipeline owns (yield_shared): MeSH files
# specific substances under D27 beside their structural class (High Fructose Corn Syrup is in D09
# and D27), and "Metabolic Side Effects of Drugs and Substances" is also a
# C25 disease. Such descriptors stay with the other pipeline, so headings that read like roles but
# are also in D01–D26 (Hormones, Glucocorticoids, Antioxidants) stay chemicals unless named in
# ``descriptors``; #1572 is to decide which should be. D27 descriptors that
# are otherwise only in E, G, J or N trees (Food Additives, Detergents, Culture Media) are roles: no
# pipeline takes those trees.
#
# No SCRs: an SCR mapped to a D27 descriptor is a substance (eglin c -> Serpins), and chemicals keeps
# it, since D27 is not inside any of chemicals' trees and so is not ceded by it.
_CHEMICAL_ROLE = PipelinePartition(
    trees=(TreeAssignment("D27", CHEMICAL_ROLE, "Chemical Actions and Uses"),),
    order=(CHEMICAL_ROLE,),
    yield_shared=True,
    # Roles that MeSH files outside D27. ChEBI has each one as a role, and Wikidata pairs the two.
    descriptors=(
        DescriptorAssignment("MESH:D015415", CHEMICAL_ROLE, "Biomarkers, in D23.101; CHEBI:59163 biomarker (#390)"),
        # In G07 and J02, which no pipeline takes, so without an entry here these two would be in no ids file.
        DescriptorAssignment("MESH:D000078622", CHEMICAL_ROLE, "Nutrients; CHEBI:33284 nutrient"),
        DescriptorAssignment("MESH:D019587", CHEMICAL_ROLE, "Dietary Supplements; CHEBI:50733 nutraceutical"),
    ),
)

# The registry itself: each MeSH-owning pipeline's section, keyed by its config.yaml pipeline name.
# pipeline_spec() turns one section into mesh.write_ids() arguments; validate_partition() checks the whole.
MESH_PARTITION = {
    ANATOMY: _ANATOMY,
    CHEMICAL_ROLE_PIPELINE: _CHEMICAL_ROLE,
    CHEMICALS: _CHEMICALS,
    DISEASE_PIPELINE: _DISEASE,
    PROTEIN_PIPELINE: _PROTEIN,
    TAXON: _TAXON,
}

# Trees no pipeline claims because MeSH has no terms in them, as opposed to trees left out for a reason that
# still holds when they have terms (C02 and C03). The pipeline test in tests/pipeline/test_mesh.py asserts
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


def yielded_trees(pipeline, partition=None):
    """Every tree another pipeline owns, if ``pipeline`` yields shared descriptors (``yield_shared``); else none.

    Marking each of them ``EXCLUDE`` for ``pipeline`` drops a descriptor that is in one of ``pipeline``'s trees and
    also in any of these, since ``EXCLUDE`` ranks first in ``order``.
    """
    partition = partition or MESH_PARTITION
    if not partition[pipeline].yield_shared:
        return []
    yielded = []
    for other, section in partition.items():
        if other != pipeline:
            for assignment in section.trees:
                if assignment.tree not in yielded:
                    yielded.append(assignment.tree)
    return yielded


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
    - A ``yield_shared`` pipeline owning a tree inside another pipeline's tree: it would yield every descriptor in
      that tree, so the tree would select nothing.

    A descriptor given by name must also have one owner, and a type its pipeline ranks in ``order``.
    """
    partition = partition or MESH_PARTITION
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
    descriptor_owners = {}
    for pipeline, section in partition.items():
        for assignment in section.descriptors:
            previous = descriptor_owners.setdefault(assignment.descriptor, pipeline)
            if previous != pipeline:
                raise ValueError(f"{assignment.descriptor} is given by name to both {previous} and {pipeline}")
            if assignment.biolink_type not in section.order:
                raise ValueError(
                    f"{pipeline} gives {assignment.descriptor} the type {assignment.biolink_type}, not in its order"
                )
    for pipeline, section in partition.items():
        if not section.yield_shared:
            continue
        for assignment in section.trees:
            for other_tree, other in owners.items():
                if other != pipeline and _is_within(assignment.tree, other_tree):
                    raise ValueError(
                        f"{pipeline} yields shared descriptors but owns MeSH tree {assignment.tree}, inside "
                        f"{other}'s {other_tree}; every descriptor in it would be yielded"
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
    yielded = yielded_trees(pipeline, partition)
    for tree in yielded:
        meshmap[tree] = EXCLUDE
    order = [EXCLUDE, *section.order] if ceded or yielded else list(section.order)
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
        descriptors={a.descriptor: a.biolink_type for a in section.descriptors},
        excluded_descriptors=frozenset(
            a.descriptor for other, s in partition.items() if other != pipeline for a in s.descriptors
        ),
    )
