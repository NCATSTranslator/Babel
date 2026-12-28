# NCBITaxon partner changes

- Before: main 6a2286c0
- After: claude/ncbitaxon-umls-cliques-d42abe 1449bfb9

| prefix | what happened to its NCBITaxon partner | identifiers |
|---|---|---|
| MESH | current partner lost (regression) | 2 |
| MESH | gained an NCBITaxon | 39 |
| MESH | obsolete partner removed | 700 |
| MESH | obsolete partner replaced by current | 621 |
| MESH | same partner | 67,857 |
| UMLS | current partner lost (regression) | 59 |
| UMLS | current partner replaced (regression) | 24 |
| UMLS | gained an NCBITaxon | 712,422 |
| UMLS | obsolete partner removed | 665 |
| UMLS | obsolete partner replaced by current | 635 |
| UMLS | same partner | 100,942 |

A random sample of 10 of the 85 regressions (all of them are in `partner-changes-regressions.csv`):

| identifier | before partner | after partner | before partner is now with |
|---|---|---|---|
| UMLS:C5434110 Acanthostigma patagonica | NCBITaxon:2719178 Camporesiomyces patagonicus |   | NCBITaxon:2719178; MESH:C000659300; UMLS:C3392649 |
| UMLS:C5434195 Ceratocystis pycnanthiformis | NCBITaxon:1580865 Huntiella pycnanthi |   | NCBITaxon:1580865; MESH:C000665962; UMLS:C3989250 |
| UMLS:C0314845 Achromobacter xylosoxidans | NCBITaxon:32002 Achromobacter denitrificans | NCBITaxon:85698 Achromobacter xylosoxidans | NCBITaxon:32002; MESH:D042441; UMLS:C0445806 |
| UMLS:C4424855 Haplosporangium gracile | NCBITaxon:1897643 Linnemannia camargensis | NCBITaxon:2779863 Haplosporangium gracile | NCBITaxon:1897643; MESH:C000692967; UMLS:C3334077 |
| UMLS:C5434573 Diaporthe thunbergii | NCBITaxon:1214579 Diaporthe thunbergiae |   | NCBITaxon:1214579; MESH:C000683071; UMLS:C3721495 |
| UMLS:C5434553 Diversimorbus metrosiderotis | NCBITaxon:1955149 Diversimorbus metrosideri |   | NCBITaxon:1955149; MESH:C000691065; UMLS:C4457971 |
| UMLS:C5434146 Calogaya altynis | NCBITaxon:2183531 Calogaya altynenis |   | NCBITaxon:2183531; MESH:C000664659; UMLS:C4813665 |
| UMLS:C5250459 Micarea aeruginoprasina | NCBITaxon:2528845 Micarea minuta | NCBITaxon:3394524 Micarea aeruginoprasina | NCBITaxon:2528845; MESH:C000696307 |
| UMLS:C5434549 Seimatosporium cornii | NCBITaxon:1699687 Seimatosporium corni |   | NCBITaxon:1699687; MESH:C000688479; UMLS:C4096966 |
| UMLS:C5433901 Colletotrichum bletillum | NCBITaxon:1349654 Colletotrichum bletillae |   | NCBITaxon:1349654; MESH:C000668106; UMLS:C3747939 |
