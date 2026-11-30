# What happens to obsolete and conflicting NCBITaxon links in the taxon concords

Inputs: raw taxon concords built locally from UMLS 2026AA, MeSH mesh.nt downloaded 2026-06-29 and
the NCBI Taxonomy taxdump downloaded 2026-11-30, with the UMLS taxon CUIs selected by
write_umls_ids() without MeSH ownership.

Counts of rows per decision; see `update_obsolete_ncbitaxon_ids()` and
`resolve_obsolete_ncbitaxon_ids()` in `src/createcompendia/taxon.py` for what each one means.

| decision | NCBI_MESH | UMLS |
|---|---|---|
| remapped_merged | 62 | 1,007 |
| dropped_merged_already_linked | 600 | 0 |
| dropped_merged_conflicts_with_direct | 6 | 3 |
| dropped_merged_into_broader_taxon | 16 | 48 |
| dropped_merged_superseded_by_direct | 1,233 | 979 |
| dropped_merged_ambiguous | 2 | 26 |
| dropped_deleted | 36 | 115 |
| dropped_unknown | 0 | 0 |
| dropped_current_ambiguous | 10 | 267 |

## dropped_merged_conflicts_with_direct

8 of 9, spread evenly over them in order of current taxon (all of them are in
`obsolete-id-decisions.csv`):

| identifier | obsolete | current |
|---|---|---|
| MESH:C000692128 Fusarium fuckelii | NCBITaxon:1053133 | NCBITaxon:1053132 Fusarium cicatricum |
| MESH:D000164 Acremonium | NCBITaxon:5043 | NCBITaxon:159075 Acremonium |
| UMLS:C1683789 Sibangea | NCBITaxon:300957 | NCBITaxon:20145 Drypetes |
| MESH:C000659638 Agaricus annae | NCBITaxon:2507606 | NCBITaxon:2507607 Alnicola paludosa |
| MESH:C000682721 Polyporus leptocephalus | NCBITaxon:507467 | NCBITaxon:2922229 Boletus leptocephalus (nom. illeg.) |
| MESH:C000649335 Beijerinckia fluminensis | NCBITaxon:513651 | NCBITaxon:358 Agrobacterium tumefaciens |
| UMLS:C0997376 Williopsis | NCBITaxon:604195 | NCBITaxon:3713381 Petasospora |
| UMLS:C2637085 Oryzomys melanotis | NCBITaxon:1499497 | NCBITaxon:3774378 Casiomys melanotis |

## dropped_merged_into_broader_taxon

8 of 64, spread evenly over them in order of current taxon (all of them are in
`obsolete-id-decisions.csv`):

| identifier | obsolete | current |
|---|---|---|
| UMLS:C5756795 Amicia micrantha var. micrantha | NCBITaxon:762973 | NCBITaxon:1219488 Amicia micrantha subsp. micrantha |
| UMLS:C4460777 Caesalpinia clade | NCBITaxon:1963084 | NCBITaxon:163090 Caesalpinieae |
| MESH:D019213 Rubulavirus | NCBITaxon:39744 | NCBITaxon:2560080 Rubulavirinae |
| UMLS:C5810221 Miconia sect. Miconiastrum | NCBITaxon:3026381 | NCBITaxon:263288 Miconia |
| MESH:D052679 Luteoviridae | NCBITaxon:119163 | NCBITaxon:2732548 Tolivirales |
| UMLS:C5267691 Rumex subgen. Acetosa | NCBITaxon:2732585 | NCBITaxon:3618 Rumex |
| UMLS:C5065096 Poa subgen. Pseudopoa | NCBITaxon:2495925 | NCBITaxon:4544 Poa |
| UMLS:C3323250 Bolitocharini | NCBITaxon:878117 | NCBITaxon:619365 Homalotini |

## dropped_merged_ambiguous

8 of 28, spread evenly over them in order of current taxon (all of them are in
`obsolete-id-decisions.csv`):

| identifier | obsolete | current |
|---|---|---|
| UMLS:C1008062 Dalyellioida | NCBITaxon:39220 | NCBITaxon:3092782 Dalytyphloplanida |
| UMLS:C5949940 Stenopsocus dactylinus | NCBITaxon:3074940 | NCBITaxon:3457878 Neostenopsocus maculosus |
| UMLS:C4776447 Yaetanytarsus iriomotensis | NCBITaxon:2050747 | NCBITaxon:3569711 Yaetanytarsus magnihamatus |
| UMLS:C4571274 Ernoporicus caucasicus | NCBITaxon:1971807 | NCBITaxon:3716124 Eidophelus caucasicus |
| UMLS:C1076794 Exidiopsis grisea | NCBITaxon:160905 | NCBITaxon:3735854 Ulocolla grisea |
| UMLS:C1190016 Austrolebias cinereus | NCBITaxon:135332 | NCBITaxon:3740832 Cypholebias cinereus |
| UMLS:C2627771 Thomomys fulvus | NCBITaxon:496468 | NCBITaxon:3774382 Megascapheus fulvus |
| UMLS:C3766676 Thomomys nigricans | NCBITaxon:1387314 | NCBITaxon:3774384 Megascapheus nigricans |

## dropped_current_ambiguous

8 of 277, spread evenly over them in order of current taxon (all of them are in
`obsolete-id-decisions.csv`):

| identifier | obsolete | current |
|---|---|---|
| UMLS:C0999736 Ctenophora <Eumetazoa> |  | NCBITaxon:1003038 Ctenophora |
| MESH:C000637881 [OBSOLETE] Streptococcus sanguinis |  | NCBITaxon:1305 Streptococcus sanguinis |
| UMLS:C4105986 Psilolemma |  | NCBITaxon:1629733 Psilolemma jaegeri |
| UMLS:C1485185 Microryzomys altissimus |  | NCBITaxon:218796 Neacomys minutus |
| UMLS:C0206381 Podoviridae |  | NCBITaxon:2731619 Caudoviricetes |
| UMLS:C0325391 Pelecanidae |  | NCBITaxon:33582 Balaenicipitidae |
| MESH:D016929 Rhodococcus equi |  | NCBITaxon:43767 Rhodococcus (subgen. Prescottella) equi |
| UMLS:C0522432 Nitzschia |  | NCBITaxon:651811 Nitzschia |
