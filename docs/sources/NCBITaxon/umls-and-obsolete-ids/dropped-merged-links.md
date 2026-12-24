# What dropping merged NCBITaxon links costs

Inputs: raw taxon concords built locally on 2026-12-19 from UMLS 2026AA (CUIs selected without MeSH
ownership) and the MeSH 2026 registry, resolved with the NCBI taxdump of 2026-12-19.

Before: the raw concords without UMLS's NCBITaxon rows, as Babel read them before this change.
After: the raw concords resolved by `update_obsolete_ncbitaxon_ids()`. The rules are in
`src/createcompendia/taxon.py`.

## Cliques led by an obsolete NCBITaxon ID before

1,324 cliques, each of which gets a new preferred identifier. The decisions are those on the rows of
its MeSH record.

| after | decisions | cliques |
|---|---|---|
| left without a taxon | dropped_merged_superseded_by_direct | 646 |
| joins a current taxon |  | 639 |
| left without a taxon | dropped_merged_superseded_by_direct, dropped_partner_conflict | 21 |
| left without a taxon | dropped_merged_into_broader_taxon | 16 |
| left without a taxon | dropped_deleted | 2 |

## Records two of the rules leave without that taxon

The 88 records with a row dropped by `dropped_merged_into_broader_taxon` or
`dropped_merged_ambiguous`, by the NCBITaxon their clique held:

| prefix | before | after | records |
|---|---|---|---|
| MESH | obsolete ID | none | 16 |
| UMLS | none | none | 70 |
| UMLS | obsolete ID | none | 2 |

## Links that could be restored

A clique holds one MeSH and one UMLS identifier, so a dropped link could only be restored where no
other record has the taxon:

| decision | rows | taxon has no record |
|---|---|---|
| dropped_merged_into_broader_taxon | 64 | 10 |
| dropped_merged_ambiguous | 25 | 25 |

Records compete for 12 taxa under `dropped_merged_ambiguous`. Choosing the one whose label ends in
the same species epithet as the taxon's scientific name:

| competitors with that epithet | taxa |
|---|---|
| one | 8 |
| several | 2 |
| none | 2 |
