"""
Count the information content values that UberGraph gives retired ChEBI IDs, and the replacements it gives none.

write_compendium() falls back to a clique's retired IDs for its information content. This shows why that is only a
fallback (UberGraph gives the IDs it knows to be retired 100, the maximum) and whether any replacement needs it.

Usage:
    uv run python docs/sources/CHEBI/scripts/count_retired_ic.py <icRDF.tsv> <secondary_ids.tsv[.gz]> <compounds.tsv[.gz]>

The pipeline downloads all three: babel_downloads/icRDF.tsv, and the other two in babel_downloads/CHEBI/. Takes a few
seconds, since it reads only the ChEBI rows of icRDF.tsv.
"""

import sys
from collections import Counter

from src.createcompendia.chemicals import read_chebi_replacements
from src.datahandlers.chebi import read_chebi_secondary_ids
from src.prefixes import CHEBI

CHEBI_IRI = "http://purl.obolibrary.org/obo/CHEBI_"


def main(icrdf, secondary_ids_tsv, compounds_tsv):
    information_content = {}
    with open(icrdf) as inf:
        for line in inf:
            if line.startswith(CHEBI_IRI):
                iri, value = line.split("\t")[:2]
                information_content[f"{CHEBI}:{iri.removeprefix(CHEBI_IRI)}"] = float(value)
    if not information_content:
        raise ValueError(f"{icrdf} has no rows starting with {CHEBI_IRI}.")

    retired = {secondary for _, secondary in read_chebi_secondary_ids(secondary_ids_tsv)}
    values = Counter(information_content[curie] for curie in retired if curie in information_content)
    print(f"Retired IDs with an information content: {values.total():,} of {len(retired):,}")
    for value, count in values.most_common(10):
        print(f"- {value:g}: {count:,}")

    replacements = set(read_chebi_replacements(secondary_ids_tsv, compounds_tsv).values())
    missing = sorted(replacements - information_content.keys())
    print(f"Published replacements without one: {len(missing):,} of {len(replacements):,} {missing[:10]}")


if __name__ == "__main__":
    if len(sys.argv) != 4:
        sys.exit(__doc__)
    main(*sys.argv[1:])
