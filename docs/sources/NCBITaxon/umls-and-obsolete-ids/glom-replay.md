# glom() replay of the taxon concords

Before: this change's base, 5037c44a. After: this change. Both resolve the same raw concords, built
locally on 2026-12-19 from UMLS 2026AA (CUIs selected without MeSH ownership), the MeSH 2026
registry and the NCBI taxdump of 2026-12-19.

Concord components that hold two CURIEs of one prefix, so that glom() decides by row order:

| prefix | before | after |
|---|---|---|
| MESH | 42 | 0 |
| NCBITaxon | 50 | 0 |
| UMLS | 264 | 0 |

Records whose NCBITaxon changed (all of them are in `glom-replay.csv`):

| prefix | gained | lost | changed |
|---|---|---|---|
| MESH | 2 | 1 | 28 |
| UMLS | 189 | 181 | 16 |

## MESH changed

10 of 28, spread evenly over them in CURIE order:

| record | before | after |
|---|---|---|
| MESH:C000640204 Sphingomonas agrestis | NCBITaxon:48503 Sphingomonas sp. HV3 | NCBITaxon:3080540 Sphingomonas agrestis |
| MESH:C000648366 Altererythrobacter flavus | NCBITaxon:2055955 Tsuneonella flava | NCBITaxon:2781856 Altererythrobacter flavalbus |
| MESH:C000671173 Geastrum hansagiensis | NCBITaxon:2654643 Geastrum hansagiense | NCBITaxon:68764 Geastrum |
| MESH:C000690573 Desmidiospora myrmecophila | NCBITaxon:2698353 Sclerophomella vincetoxici | NCBITaxon:2753540 Ophiocordyceps desmidiospora |
| MESH:C000694226 Inocybe mallocyboides | NCBITaxon:1589203 Inocybe fulvotomentosa | NCBITaxon:3412563 Inocybe mallocyboides |
| MESH:C000696308 Micarea azorica | NCBITaxon:2528846 Micarea pseudotsugae | NCBITaxon:3394523 Micarea azorica |
| MESH:C000701407 Rhodofomitopsis monomitica | NCBITaxon:2358161 Pseudoantrodia monomitica | NCBITaxon:1932320 Fomitopsis monomitica |
| MESH:C000729618 Peziza violacea | NCBITaxon:2723809 [Peziza] violacea f. terricola | NCBITaxon:2831873 Geoscypha violacea |
| MESH:D003041 Coca | NCBITaxon:13511 Erythroxylum | NCBITaxon:289672 Erythroxylum coca (coca) |
| MESH:D014422 Turkeys | NCBITaxon:9005 Phasianidae (turkeys) | NCBITaxon:466552 Meleagridinae |

## MESH gained

2 of 2, spread evenly over them in CURIE order:

| record | before | after |
|---|---|---|
| MESH:C000681234 Mortierella camargensis |   | NCBITaxon:1897643 Linnemannia camargensis |
| MESH:C000690889 Didymella vincetoxici |   | NCBITaxon:2698353 Sclerophomella vincetoxici |

## MESH lost

1 of 1, spread evenly over them in CURIE order:

| record | before | after |
|---|---|---|
| MESH:C000702061 Scolecobasidium podocarpi | NCBITaxon:2654161 Scolecobasidium podocarpicola |   |

## UMLS changed

10 of 16, spread evenly over them in CURIE order:

| record | before | after |
|---|---|---|
| UMLS:C0009169 Coca | NCBITaxon:13511 Erythroxylum | NCBITaxon:289672 Erythroxylum coca (coca) |
| UMLS:C0013268 Ducks | NCBITaxon:2068716 Anatinae | NCBITaxon:8835 Anas (ducks) |
| UMLS:C0026914 Mycobacterium avium Complex | NCBITaxon:37162 Mycobacterium avium complex sp. | NCBITaxon:120793 Mycobacterium avium complex (MAC) |
| UMLS:C0037144 Sarcoma Virus, Woolly Monkey | NCBITaxon:11970 Woolly monkey sarcoma virus | NCBITaxon:3428962 Gammaretrovirus woomonsar |
| UMLS:C0042338 herpesvirus 3, human | NCBITaxon:10335 Human alphaherpesvirus 3 (Varicella-zoster virus) | NCBITaxon:3050294 Varicellovirus humanalpha3 |
| UMLS:C0043041 Wasps | NCBITaxon:7438 Vespidae (wasps) | NCBITaxon:7443 Vespa |
| UMLS:C0085274 human parvovirus B19 virus | NCBITaxon:10798 Human parvovirus B19 | NCBITaxon:3052189 Erythroparvovirus primate1 |
| UMLS:C0600450 Blattellidae | NCBITaxon:1049651 Ectobiidae (German cockroach family) | NCBITaxon:3046527 Blattellidae |
| UMLS:C0751990 Epsilonproteobacteria | NCBITaxon:29547 Campylobacterota (e-proteobacteria) | NCBITaxon:3031852 Epsilonproteobacteria |
| UMLS:C1031468 Wasabia | NCBITaxon:98005 Eutrema | NCBITaxon:75806 Eutrema japonicum (wasabe) |

## UMLS gained

10 of 189, spread evenly over them in CURIE order:

| record | before | after |
|---|---|---|
| UMLS:C0032098 Plants |   | NCBITaxon:33090 Viridiplantae (green plants) |
| UMLS:C1621298 Macaca fuscata |   | NCBITaxon:9542 Macaca fuscata (Japanese macaque) |
| UMLS:C5455886 Neofavolus mikawae |   | NCBITaxon:1260787 Neofavolus mikawae |
| UMLS:C5456416 Aspergillus stercorarius |   | NCBITaxon:1810892 Aspergillus stercorarius |
| UMLS:C5457032 Hydnum minus |   | NCBITaxon:2138103 Hydnum minus |
| UMLS:C5479671 Dactylella panlongana |   | NCBITaxon:384585 Dactylella panlongana |
| UMLS:C5480231 Mycena rutilantiformis |   | NCBITaxon:71906 Mycena rutilantiformis |
| UMLS:C5580122 Lasiodiplodia euphorbiaceicola |   | NCBITaxon:1451148 Lasiodiplodia euphorbiaceicola |
| UMLS:C5581454 Lophiostoma rosae-ecae |   | NCBITaxon:2135272 Lophiostoma rosae-ecae |
| UMLS:C5664754 Megalodesulfovibrio gigas |   | NCBITaxon:879 Megalodesulfovibrio gigas |

## UMLS lost

10 of 181, spread evenly over them in CURIE order:

| record | before | after |
|---|---|---|
| UMLS:C0003181 Haplorhini | NCBITaxon:376913 Haplorrhini |   |
| UMLS:C0317825 Mycoplasma gateae | NCBITaxon:35769 Metamycoplasma gateae |   |
| UMLS:C1004661 Vairimorpha ephistiae | NCBITaxon:33698 Vairimorpha ephestiae |   |
| UMLS:C1224071 Gymnopus pseudo-omphalodes | NCBITaxon:206331 Collybiopsis pseudomphalodes |   |
| UMLS:C2618974 Fusarium sinensis | NCBITaxon:460948 Fusarium sinense |   |
| UMLS:C3381058 Russula khanchanjungae | NCBITaxon:1070997 Russula kangchenjungae |   |
| UMLS:C3900951 Talaromyces ptychoconidium | NCBITaxon:561226 Talaromyces ptychoconidius |   |
| UMLS:C4151838 Paradonghicola geojensis | NCBITaxon:1729711 Marivivens geojensis |   |
| UMLS:C4435696 Coprinopsis rugosomacrospora | NCBITaxon:1915173 Coprinopsis rugosomagnispora |   |
| UMLS:C4677902 Burkholderia hayleyella | NCBITaxon:2152889 Paraburkholderia hayleyella |   |
