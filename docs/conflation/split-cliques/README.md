# Cliques claimed by two conflation groups

`conflate_synonyms()` (`src/synonyms/synonymconflation.py`) merges the synonym records of each
conflated group into one record. A group claims every member of a compendium clique that one of its
listed IDs belongs to. If two groups claim one clique — its members are listed in two conflation
lines, or it shares a CURIE with a conflated clique of another group — its records would be split
between two conflated records, so the function raises `RuntimeError` naming every such clique.

That error stops a multi-hour rule, so before making it an error we checked that no real build
would hit it. [`scripts/check_split_cliques.py`](scripts/check_split_cliques.py) counts the cases
from a finished build's conflation files and DuckDB `Edge` Parquet exports, read in place.

A shared CURIE that *leads* one of its cliques is not such a case. Synonym records are keyed on
clique leaders, so that CURIE's record is its own clique's, and `conflate_synonyms()` gives the
CURIE to that clique alone. Giving it to every clique that lists it would merge a second clique's
names into the group and leave that clique with no record.

## 2026jul22

Run with the compendia each rule passes to `conflate_synonyms()` (`config.yaml`:
`chemical_outputs` for DrugChemical, `gene_outputs` and `protein_outputs` for GeneProtein):

| Conflation   | Conflation IDs | Conflated cliques | Clique listed in two groups | CURIE in two groups' cliques |
|--------------|---------------:|------------------:|----------------------------:|-----------------------------:|
| DrugChemical |        104,863 |           104,863 |                           0 |                            0 |
| GeneProtein  |     35,199,861 |        35,199,861 |                           0 |                            0 |

Every conflation ID is the leader of its own clique, and no conflated clique leader appears in more
than one of the compendia passed in. No ID is named by two conflation lines with different primary
IDs. The DrugChemical run takes about a minute; GeneProtein downloads an 800 MB conflation file and
two large `Edge` tables, and takes considerably longer.

## CURIEs in two cliques

[`scripts/count_shared_curies.py`](scripts/count_shared_curies.py) lists the CURIEs that a build
puts in two cliques with different leaders. It needs no conflation file, so its answer holds for any
grouping, including the salts and hydrates of ChemicalParent, which 2026jul22 predates.

| Compendia in 2026jul22                |       Edges | Shared CURIEs | ... that lead neither clique |
|---------------------------------------|------------:|--------------:|-----------------------------:|
| `chemical_outputs`                    | 256,445,675 |             5 |                            0 |
| `gene_outputs` and `protein_outputs`  | 258,958,827 |             2 |                            2 |

All five chemical CURIEs lead one of their two cliques, so none can make two groups claim one
clique:

| Shared CURIE   | Also in the clique of |
|----------------|-----------------------|
| [`CHEBI:47343`](http://purl.obolibrary.org/obo/CHEBI_47343) (no label in this build) | [`CHEBI:8673`](http://purl.obolibrary.org/obo/CHEBI_8673) "Pyrimethamine" |
| [`CHEBI:80509`](http://purl.obolibrary.org/obo/CHEBI_80509) "trans-Geranyl-CoA" | [`CHEBI:747450`](http://purl.obolibrary.org/obo/CHEBI_747450) "trans-geranoyl-CoA" |
| [`CHEBI:165612`](http://purl.obolibrary.org/obo/CHEBI_165612) "2E-Hexadecenoyl-CoA" | [`CHEBI:28935`](http://purl.obolibrary.org/obo/CHEBI_28935) "(E)-hexadec-2-enoyl-CoA" |
| [`CHEBI:165616`](http://purl.obolibrary.org/obo/CHEBI_165616) "CoA(12:0(3Ke))" | [`CHEBI:27868`](http://purl.obolibrary.org/obo/CHEBI_27868) "3-oxolauroyl-CoA" |
| [`CHEBI:165617`](http://purl.obolibrary.org/obo/CHEBI_165617) "Dimethylnonanoyl-CoA" | [`CHEBI:63856`](http://purl.obolibrary.org/obo/CHEBI_63856) "4,8-dimethylnonanoyl-CoA" |

All five are IDs that ChEBI has retired in favour of the entry on the right, but that another source
still gives a clique of its own. `write_compendium()` adds each to its replacement's clique as a
secondary ID ([#1125](https://github.com/NCATSTranslator/Babel/issues/1125)). For the four
acyl-CoAs, the two cliques' InChIKeys differ in stereochemistry. Babel now replaces or drops retired
ChEBI IDs before they can get a clique
([`docs/sources/CHEBI/README.md`](../../sources/CHEBI/README.md#retired-ids-that-other-sources-still-use)),
so a later build should have none.

`CHEBI:47343`'s own clique has no name, so it has no synonym record to lose, and
`DrugChemicalConflated` in 2026jul22 is not affected by this. The other four have names, and none is
in DrugChemical.

The two gene and protein CURIEs are `UMLS:C1415153`, in the cliques of `NCBIGene:2790` and
`UniProtKB:P50151`, and `UMLS:C1418632`, in those of `NCBIGene:26472` and `UniProtKB:Q96C90`. In
both cases GeneProtein puts the two cliques in one group, so no two groups claim either. A shared
CURIE that leads neither clique would still stop the rule if the cliques were in different groups.

## DrugChemical and ChemicalParent merged

[`scripts/replay_merged_conflation.py`](scripts/replay_merged_conflation.py) builds ChemicalParent's
charge-state groups from 2026jul22, merges them with its DrugChemical, and runs
`conflate_synonyms()` over all 2,541,066 cliques that are in a group or share a CURIE with one that
is. Salts and hydrates are not covered. It takes about a minute:

- `conflate_synonyms()` accepts the merged conflation, and every clique's record ends up in its own
  group's record.
- The five cliques led by the shared CURIEs above are in no group, and each keeps its own record.
  Claiming records by member CURIE alone would merge all five into the other clique's group.
- The merge joins 1,221,011 groups into 1,219,501. Of these, 1,435 hold groups from both files. In
  68 of them, two to four ChemicalParent groups join one DrugChemical group, and in one, a
  ChemicalParent group joins two DrugChemical groups. So `merged_groups_within_one_file` is 69.
