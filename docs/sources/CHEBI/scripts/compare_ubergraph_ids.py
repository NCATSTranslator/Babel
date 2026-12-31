"""
Compare the ChEBI entries UberGraph has with those in a release of ChEBI's own ontology.

Both ids/CHEBI files are written from ChEBI's ontology, but labels and synonyms still come from UberGraph, whose copy can be
older. This says how much older. For each branch of ChEBI that the ids writers read, it counts the entries only one
side has, and those that both have as chemical entities or roles but only one puts in that branch, which could get
a different Biolink type.

Usage:
    uv run python docs/sources/CHEBI/scripts/compare_ubergraph_ids.py babel_downloads/CHEBI/chebi_lite.obo.gz

The ontology file is in https://ftp.ebi.ac.uk/pub/databases/chebi/ontology/, and rule get_chebi downloads it. Queries UberGraph,
which takes a few seconds, and writes a Markdown report to stdout.
"""

import sys

from src.datahandlers.chebi import read_chebi_ontology
from src.ubergraph import UberGraph

# The first two are the ids files; the others are the classes chemicals.write_chebi_ids() types entries by.
BRANCHES = {
    "CHEBI:24431": "chemical entity",
    "CHEBI:50906": "role",
    "CHEBI:60911": "racemate",
    "CHEBI:16670": "peptide",
    "CHEBI:60004": "mixture",
}


def main(obo):
    ontology = read_chebi_ontology(obo)
    uber = UberGraph()
    in_chebi = {root: ontology.descendants(root) for root in BRANCHES}
    in_ubergraph = {
        root: {row["descendent"] for row in uber.get_subclasses_of(root) if row["descendent"].startswith("CHEBI:")}
        for root in BRANCHES
    }
    in_both = (in_chebi["CHEBI:24431"] | in_chebi["CHEBI:50906"]) & (
        in_ubergraph["CHEBI:24431"] | in_ubergraph["CHEBI:50906"]
    )

    print(f"# ChEBI entries in UberGraph and in {ontology.version}\n")
    print(
        "| Branch | ChEBI | UberGraph | Only in ChEBI | Only in UberGraph | In both, but in this branch in only one |"
    )
    print("| --- | ---: | ---: | ---: | ---: | ---: |")
    for root, name in BRANCHES.items():
        chebi, ubergraph = in_chebi[root], in_ubergraph[root]
        print(
            f'| `{root}` "{name}" | {len(chebi):,} | {len(ubergraph):,} | {len(chebi - ubergraph - in_both):,} '
            f"| {len(ubergraph - chebi - in_both):,} | {len((chebi ^ ubergraph) & in_both):,} |"
        )
    for title, curies in [
        ("Only in UberGraph", sorted(set().union(*in_ubergraph.values()) - set().union(*in_chebi.values()))),
        ("Roles only in ChEBI", sorted(in_chebi["CHEBI:50906"] - in_ubergraph["CHEBI:50906"])),
    ]:
        print(f"\n{title}: {', '.join(f'`{curie}`' for curie in curies) or 'none'}.")


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    main(sys.argv[1])
