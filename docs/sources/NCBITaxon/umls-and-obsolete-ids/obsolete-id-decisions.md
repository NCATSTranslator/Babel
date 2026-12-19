# What happens to obsolete and conflicting NCBITaxon links in the taxon concords

Inputs: raw taxon concords built locally on 2026-12-19 from UMLS 2026AA (CUIs selected without MeSH
ownership) and the MeSH 2026 registry, resolved with the NCBI taxdump of 2026-12-19.

Counts of rows per decision; see `update_obsolete_ncbitaxon_ids()` and
`resolve_obsolete_ncbitaxon_ids()` in `src/createcompendia/taxon.py` for what each one means.

| decision | NCBI_MESH | UMLS |
|---|---|---|
| remapped_merged | 54 | 1,034 |
| dropped_merged_already_linked | 562 | 0 |
| dropped_merged_conflicts_with_direct | 6 | 3 |
| dropped_merged_into_broader_taxon | 16 | 48 |
| dropped_merged_superseded_by_direct | 683 | 997 |
| dropped_merged_ambiguous | 0 | 25 |
| dropped_deleted | 3 | 62 |
| dropped_unknown | 0 | 0 |
| dropped_current_ambiguous | 33 | 277 |
| dropped_partner_conflict | 0 | 285 |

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

8 of 25, spread evenly over them in order of current taxon (all of them are in
`obsolete-id-decisions.csv`):

| identifier | obsolete | current |
|---|---|---|
| UMLS:C1008062 Dalyellioida | NCBITaxon:39220 | NCBITaxon:3092782 Dalytyphloplanida |
| UMLS:C5949940 Stenopsocus dactylinus | NCBITaxon:3074940 | NCBITaxon:3457878 Neostenopsocus maculosus |
| UMLS:C4776447 Yaetanytarsus iriomotensis | NCBITaxon:2050747 | NCBITaxon:3569711 Yaetanytarsus magnihamatus |
| UMLS:C4571274 Ernoporicus caucasicus | NCBITaxon:1971807 | NCBITaxon:3716124 Eidophelus caucasicus |
| UMLS:C1190016 Austrolebias cinereus | NCBITaxon:135332 | NCBITaxon:3740832 Cypholebias cinereus |
| UMLS:C2627771 Thomomys fulvus | NCBITaxon:496468 | NCBITaxon:3774382 Megascapheus fulvus |
| UMLS:C3766676 Thomomys nigricans | NCBITaxon:1387314 | NCBITaxon:3774384 Megascapheus nigricans |
| UMLS:C4429873 Neoplagioporus zacconis | NCBITaxon:1903917 | NCBITaxon:3903437 Urorchis zacconis |

## dropped_current_ambiguous

8 of 310, spread evenly over them in order of current taxon (all of them are in
`obsolete-id-decisions.csv`):

| identifier | obsolete | current |
|---|---|---|
| UMLS:C0999736 Ctenophora <Eumetazoa> |  | NCBITaxon:1003038 Ctenophora |
| UMLS:C0327697 Narcine brasiliensis |  | NCBITaxon:1343680 Narcine bancroftii |
| UMLS:C0314977 Bifidobacterium longum |  | NCBITaxon:1695 Bifidobacterium longum subsp. suis |
| UMLS:C1011102 Hazenia basiliensis |  | NCBITaxon:2202519 Hazenia broadyi |
| MESH:C000729618 Peziza violacea |  | NCBITaxon:2723809 [Peziza] violacea f. terricola |
| UMLS:C1018810 Bataguridae |  | NCBITaxon:328320 Geoemydidae |
| MESH:D016929 Rhodococcus equi |  | NCBITaxon:43767 Rhodococcus (subgen. Prescottella) equi |
| UMLS:C1011949 Family Chirodropidae |  | NCBITaxon:655440 Chirodropida |

## dropped_partner_conflict

8 of 285, spread evenly over them in order of current taxon (all of them are in
`obsolete-id-decisions.csv`):

| identifier | obsolete | current |
|---|---|---|
| MESH:C000690178 Cystodermella cinnabarina (row to UMLS:C2309983 Cystoderma cinnabarinum) |  | NCBITaxon:1032606 Cystodermella cinnabarina |
| UMLS:C3769452 Phallus serrata (row to MESH:C000699004 Phallus serrata) |  | NCBITaxon:1395494 Phallus serratus |
| MESH:C000649005 Bifidobacterium faecale (row to UMLS:C0314972 Bifidobacterium adolescentis) |  | NCBITaxon:1680 Bifidobacterium adolescentis |
| UMLS:C5434535 Diaporthe podocarpi-macrophyll (row to MESH:C000690687 Diaporthe podocarpi-macrophyll) |  | NCBITaxon:1968850 Diaporthe podocarpi-macrophylli |
| UMLS:C4806065 Microcystis sanguinea (row to MESH:C000643878 Microcystis sanguinea) |  | NCBITaxon:2170624 Lightfootiella montana |
| UMLS:C0325553 Hawks (bird) (row to MESH:D046428 Hawks) |  | NCBITaxon:30396 Buteo |
| UMLS:C2618974 Fusarium sinensis (row to MESH:C000692171 Fusarium sinensis) |  | NCBITaxon:460948 Fusarium sinense |
| UMLS:C1008110 Dracocephalum ruyschiana (row to MESH:C000718258 Dracocephalum argunense) |  | NCBITaxon:672817 Dracocephalum argunense |
