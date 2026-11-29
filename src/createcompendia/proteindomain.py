"""The protein domain pipeline: NCIT protein domains, typed ``biolink:ProteinDomain``.

NCIT files its protein domains under "Anatomic Structure, System, or Substance". The anatomy
pipeline therefore leaves them out of its ids/NCIT (``anatomy.NCIT_ANATOMY_EXCLUDED_BRANCHES``
covers them through NCIT:C14134 "Macromolecular Structure"), and this pipeline gives them a home of
their own. It is ids-only: every term is its own clique.

The Biolink Model registers no prefixes at all for ``biolink:ProteinDomain``, so
``write_compendium()`` would drop every NCIT CURIE without ``extra_prefixes=[NCIT]``. Anatomy's
compendium build skips concord pairs naming these CURIEs (config.yaml: anatomy_ncit_rehoming_pipelines),
so a domain with a UMLS or MeSH partner leaves that anatomy clique rather than being in two
compendia. What moves, with samples: docs/sources/NCIT/protein-domains/README.md.
"""

from src.babel_utils import glom, read_identifier_file, write_compendium
from src.categories import PROTEIN_DOMAIN
from src.datahandlers import obo
from src.metadata.provenance import write_download_metadata
from src.prefixes import NCIT
from src.util import get_logger

logger = get_logger(__name__)

# The NCIT branch this pipeline takes, every subclass typed ProteinDomain. Most of it is named
# domains (SH2 Domain, Bromodomain, Kringle Domain); it also holds short motifs (KDEL Motif, RGD
# Motif), binding and active sites, and immunoglobulin regions and fragments, which have no closer
# Biolink class. The SME sign-off on those is tracked in the docs (see the module docstring).
NCIT_PROTEIN_DOMAIN_ROOT = f"{NCIT}:C13379"  # "Protein Domain"

# Branches under NCIT_PROTEIN_DOMAIN_ROOT that are not protein domains, so they stay out of every
# compendium, as anatomy.NCIT_ANATOMY_EXCLUDED_BRANCHES already leaves them.
NCIT_PROTEIN_DOMAIN_EXCLUDED_BRANCHES = {
    # An epitope is defined by what an antibody binds, not by protein structure, and this branch
    # also holds NCIT:C13239 "Hapten", which is a small molecule.
    f"{NCIT}:C13189": "Epitope",
}


def write_ncit_ids(outfile, metadata_yaml):
    """Write ids/NCIT for this pipeline from UberGraph, and a provenance file for it."""
    obo.write_obo_ids(
        [(NCIT_PROTEIN_DOMAIN_ROOT, PROTEIN_DOMAIN)],
        outfile,
        [PROTEIN_DOMAIN],
        exclude=list(NCIT_PROTEIN_DOMAIN_EXCLUDED_BRANCHES),
    )
    with open(outfile) as inf:
        count = sum(1 for line in inf if line.strip())
    logger.info("Wrote %d NCIT protein domains to %s", count, outfile)
    write_download_metadata(
        metadata_yaml,
        name="NCIT protein domains",
        url="https://ubergraph.apps.renci.org/sparql",
        description=(
            f"Subclasses of {NCIT_PROTEIN_DOMAIN_ROOT} 'Protein Domain' in UberGraph, except "
            f"{', '.join(NCIT_PROTEIN_DOMAIN_EXCLUDED_BRANCHES)}, typed {PROTEIN_DOMAIN}."
        ),
        counts={"identifiers": count},
    )


def build_compendia(identifiers, metadata_yamls, icrdf_filename):
    """Write ProteinDomain.txt, one clique per identifier in the ``identifiers`` ids files."""
    dicts = {}
    for ifile in identifiers:
        new_identifiers, _ = read_identifier_file(ifile)
        # Ids files only, so nothing merges: see validate_unique_prefixes().
        glom(dicts, new_identifiers, unique_prefixes=())
    cliques = {frozenset(x) for x in dicts.values()}
    write_compendium(
        metadata_yamls,
        cliques,
        f"{PROTEIN_DOMAIN.split(':')[-1]}.txt",
        PROTEIN_DOMAIN,
        {},
        extra_prefixes=[NCIT],
        icrdf_filename=icrdf_filename,
    )
