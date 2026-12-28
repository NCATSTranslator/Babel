"""The CURIE prefixes that name a publication, in one list for everything that keeps citations out of concords.

Nothing is equivalent to a publication except another publication, but ontologies cite the paper a term was curated
from as an ``oboInOwl:hasDbXref``, in the same shape as a mapping. The pipelines that write such a source's concord
exclude these prefixes, and the build fails on any concord row that pairs one with something else
(``src.reports.duckdb_reports.assert_no_unexpected_publication_xrefs()``). Both read this list, so a spelling the check
rejects is always one the pipelines drop, and the analysis scripts in ``docs/sources/EFO/pmid-xrefs/`` and
``docs/sources/HP/pmid-xrefs/`` count as citations exactly what the build drops. See ``docs/publication-xrefs/README.md``.

It isn't in ``src/prefixes.py`` because ``Text.prefixmap`` takes every value in that module to be a prefix string.
"""

from src.prefixes import DOI, PMC, PMID

# Every spelling of a publication identifier a source might use as an xref target, upper-cased as
# Text.get_prefix_or_none() returns them: Babel's PMID, PMC and doi, which its Publication compendium uses, plus
# "PMCID", PMC's other common spelling. An ignore_list fails open, so a spelling missing here would reach glom() as an
# equivalence.
PUBLICATION_XREF_PREFIXES = [PMID.upper(), PMC.upper(), DOI.upper(), "PMCID"]
