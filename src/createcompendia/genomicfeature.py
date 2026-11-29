"""The genomic feature pipeline: NCIT gene features and DNA sequences with a concrete Biolink class.

NCIT files gene features (exons, promoters, enhancers) and DNA sequences under "Anatomic
Structure, System, or Substance". The anatomy pipeline therefore leaves them out of its ids/NCIT
(``anatomy.NCIT_ANATOMY_EXCLUDED_BRANCHES``, through NCIT:C13377 "Chromosome Structure" and
NCIT:C14134 "Macromolecular Structure"). This pipeline gives the ones that fit a concrete Biolink
class a home of their own, and types the rest of those branches with the ``biolink:GenomicEntity``
mixin as a placeholder. It is ids-only: every term is its own clique, written to one compendium per
type.

None of these Biolink classes registers a prefix, so ``write_compendium()`` would drop every NCIT
CURIE without ``extra_prefixes=[NCIT]``. Anatomy's compendium build skips concord pairs naming
these CURIEs (config.yaml: anatomy_ncit_rehoming_pipelines), so none is in two compendia. What
moves, with samples: docs/sources/NCIT/genomic-features/README.md.
"""

from collections import defaultdict

from src.babel_utils import glom, read_identifier_file, write_compendium
from src.categories import (
    CODING_SEQUENCE,
    EXON,
    GENOMIC_ENTITY,
    NUCLEIC_ACID_SEQUENCE_MOTIF,
    REGULATORY_REGION,
    TRANSCRIPTION_FACTOR_BINDING_SITE,
)
from src.metadata.provenance import write_download_metadata
from src.prefixes import NCIT
from src.ubergraph import UberGraph
from src.util import get_logger

logger = get_logger(__name__)

# NCIT branch roots this pipeline takes, each with the type its subclasses get. A term under several
# roots takes the type of the most specific one, i.e. the root with the fewest subclasses: the
# response elements are under "Regulatory Element" but are typed TranscriptionFactorBindingSite. A
# root mapped to None is left out along with its subclasses, unless a more specific root takes them.
NCIT_GENOMIC_FEATURE_ROOTS = {
    # Enhancers, promoters, and high-occupancy target regions: Biolink's "region of the genome that
    # contains known or putative regulatory elements that act in cis- or trans- to affect the
    # transcription of gene(s)".
    f"{NCIT}:C13734": REGULATORY_REGION,  # "Regulatory Element"
    f"{NCIT}:C13370": REGULATORY_REGION,  # "Cis-Acting Sequence"
    # Androgen, cAMP, hypoxia and retinoic acid response elements are binding sites for the
    # transcription factor each one names.
    f"{NCIT}:C13372": TRANSCRIPTION_FACTOR_BINDING_SITE,  # "Response Element"
    # Biolink's own example of a NucleicAcidSequenceMotif is the TATA box; the polyadenylation signal
    # (AATAAA) is the same kind of short consensus sequence.
    f"{NCIT}:C13293": NUCLEIC_ACID_SEQUENCE_MOTIF,  # "TATA Box"
    f"{NCIT}:C13639": NUCLEIC_ACID_SEQUENCE_MOTIF,  # "Poly-A Addition Site"
    f"{NCIT}:C13231": EXON,  # "Exon"
    # Biolink defines a CodingSequence as running from a start codon to a stop codon, which is an
    # open reading frame as much as a coding region.
    f"{NCIT}:C48691": CODING_SEQUENCE,  # "Coding Region"
    f"{NCIT}:C13292": CODING_SEQUENCE,  # "Open Reading Frame"
    # An internal ribosome entry site regulates translation, not transcription, so it is not a
    # RegulatoryRegion, and no other Biolink class fits it.
    f"{NCIT}:C13716": GENOMIC_ENTITY,  # "Internal Ribosome Entry Site"
    # PLACEHOLDER: everything else in these three branches has no concrete Biolink class, so it is
    # typed with the GenomicEntity mixin until someone decides where it belongs. These are the
    # least specific roots, so every root above still wins inside them.
    f"{NCIT}:C64389": GENOMIC_ENTITY,  # "Genomic Feature Physical Location": genomic coordinates
    f"{NCIT}:C13377": GENOMIC_ENTITY,  # "Chromosome Structure": bands, arms, loci, other gene features
    f"{NCIT}:C13299": GENOMIC_ENTITY,  # "DNA Sequence": repeats, restriction sites and the like
}

# Every type this pipeline writes, in config.yaml: genomicfeature_outputs order (one file each).
GENOMIC_FEATURE_TYPES = sorted({t for t in NCIT_GENOMIC_FEATURE_ROOTS.values() if t})


def ncit_genomic_feature_types(uber=None):
    """Return ``{NCIT CURIE: biolink type}`` for every term NCIT_GENOMIC_FEATURE_ROOTS gives a type."""
    uber = uber or UberGraph()
    closures = {
        root: {row["descendent"] for row in uber.get_subclasses_of(root) if row["descendent"].startswith(f"{NCIT}:")}
        for root in NCIT_GENOMIC_FEATURE_ROOTS
    }
    types = {}
    for curie in set().union(*closures.values()):
        # The most specific root is the one with the smallest closure; ties break on the CURIE.
        root = min((r for r in closures if curie in closures[r]), key=lambda r: (len(closures[r]), r))
        if NCIT_GENOMIC_FEATURE_ROOTS[root]:
            types[curie] = NCIT_GENOMIC_FEATURE_ROOTS[root]
    return types


def write_ncit_ids(outfile, metadata_yaml):
    """Write ids/NCIT for this pipeline from UberGraph, and a provenance file for it."""
    types = ncit_genomic_feature_types()
    with open(outfile, "w") as outf:
        for curie in sorted(types):
            outf.write(f"{curie}\t{types[curie]}\n")
    logger.info("Wrote %d NCIT genomic features to %s", len(types), outfile)
    write_download_metadata(
        metadata_yaml,
        name="NCIT genomic features",
        url="https://ubergraph.apps.renci.org/sparql",
        description="Subclasses of the NCIT roots in genomicfeature.NCIT_GENOMIC_FEATURE_ROOTS, typed by root.",
        counts={"identifiers": len(types)},
    )


def build_compendia(identifiers, metadata_yamls, icrdf_filename):
    """Write one compendium per GENOMIC_FEATURE_TYPES entry, one clique per identifier."""
    dicts, types = {}, {}
    for ifile in identifiers:
        new_identifiers, new_types = read_identifier_file(ifile)
        # Ids files only, so nothing merges: see validate_unique_prefixes().
        glom(dicts, new_identifiers, unique_prefixes=())
        types.update(new_types)
    cliques_by_type = defaultdict(set)
    for clique in {frozenset(x) for x in dicts.values()}:
        (curie,) = clique
        cliques_by_type[types[curie]].add(clique)
    unexpected = set(cliques_by_type) - set(GENOMIC_FEATURE_TYPES)
    if unexpected:
        raise ValueError(f"ids files carry types this pipeline does not write: {sorted(unexpected)}")
    # Every configured output is written, even an empty one, so Snakemake sees all of them.
    for biolink_type in GENOMIC_FEATURE_TYPES:
        write_compendium(
            metadata_yamls,
            cliques_by_type[biolink_type],
            f"{biolink_type.split(':')[-1]}.txt",
            biolink_type,
            {},
            extra_prefixes=[NCIT],
            icrdf_filename=icrdf_filename,
        )
