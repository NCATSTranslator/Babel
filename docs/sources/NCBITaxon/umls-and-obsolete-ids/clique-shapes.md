# OrganismTaxon clique shapes

- Before: main 6a2286c0
- After: claude/ncbitaxon-umls-cliques-d42abe 1449bfb9

| | before | after |
|---|---|---|
| cliques | 3,792,746 | 3,079,762 |
| cliques holding only a UMLS identifier | 745,560 | 33,234 |
| cliques with two identifiers of one prefix | 0 | 0 |
| largest clique | 3 | 3 |

In the after build, 780,446 cliques hold both an NCBITaxon and a UMLS identifier. 721,601 have the
same label on both. Of the other 58,845, 49,022 have the UMLS label among NCBITaxon's own synonyms.
