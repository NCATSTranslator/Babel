# UMLS CUIs whose direct and MeSH paths to NCBITaxon disagree

46 of the 66,215 UMLS CUIs that reach a current NCBITaxon both directly and through MeSH in the raw
taxon concords reach a different one each way (all of them are in `path-disagreements.csv`). Where
the CUI and its MeSH heading ended up in the final concords:

| outcome | CUIs |
|---|---|
| both with the CUI's taxon | 26 |
| each with its own taxon; the row between them dropped | 10 |
| both with the MeSH heading's taxon | 8 |
| other: CUI with none, MeSH with a taxon | 2 |

A random sample of 12:

| CUI | direct NCBITaxon | MeSH | NCBITaxon via MeSH | CUI's NCBITaxon after | MeSH's NCBITaxon after |
|---|---|---|---|---|---|
| UMLS:C0013268 Ducks | NCBITaxon:8835 Anas | MESH:D004372 Ducks | NCBITaxon:2068716 Anatinae | NCBITaxon:8835 Anas | NCBITaxon:8835 Anas |
| UMLS:C0085274 human parvovirus B19 virus | NCBITaxon:3052189 Erythroparvovirus primate1 | MESH:D016732 Parvovirus B19, Human | NCBITaxon:10798 Human parvovirus B19 | NCBITaxon:3052189 Erythroparvovirus primate1 | NCBITaxon:10798 Human parvovirus B19 |
| UMLS:C0319623 Geotrichum galactomycetum | NCBITaxon:27317 Geotrichum galactomycetum | MESH:C000682231 Geotrichum candidum | NCBITaxon:1173061 Geotrichum candidum | NCBITaxon:27317 Geotrichum galactomycetum | NCBITaxon:1173061 Geotrichum candidum |
| UMLS:C0330209 Magnoliopsida | NCBITaxon:2986937 Oncothecales | MESH:D019684 Magnoliopsida | NCBITaxon:3398 Magnoliopsida | (none) | NCBITaxon:3398 Magnoliopsida |
| UMLS:C0376574 GB virus C | NCBITaxon:3052608 Pegivirus hominis | MESH:D029407 GB virus C | NCBITaxon:54290 GB virus C | NCBITaxon:54290 GB virus C | NCBITaxon:54290 GB virus C |
| UMLS:C0751990 Epsilonproteobacteria | NCBITaxon:3031852 Epsilonproteobacteria | MESH:D020565 Epsilonproteobacteria | NCBITaxon:29547 Campylobacterota | NCBITaxon:3031852 Epsilonproteobacteria | NCBITaxon:3031852 Epsilonproteobacteria |
| UMLS:C0993566 Daboia | NCBITaxon:42188 Daboia | MESH:D017840 Daboia | NCBITaxon:8707 Daboia russelii | NCBITaxon:42188 Daboia | NCBITaxon:42188 Daboia |
| UMLS:C1008110 Dracocephalum ruyschiana | NCBITaxon:39297 Dracocephalum ruyschiana | MESH:C000718258 Dracocephalum argunense | NCBITaxon:672817 Dracocephalum argunense | NCBITaxon:39297 Dracocephalum ruyschiana | NCBITaxon:672817 Dracocephalum argunense |
| UMLS:C1060600 Russula cremoricolor | NCBITaxon:2860945 Russula cremoricolor | MESH:C000701688 Russula cremoricolor | NCBITaxon:125791 Russula cremicolor | NCBITaxon:2860945 Russula cremoricolor | NCBITaxon:2860945 Russula cremoricolor |
| UMLS:C1070335 Goose circovirus | NCBITaxon:3047842 Circovirus goose | MESH:C000623807 Goose circovirus | NCBITaxon:146032 Goose circovirus | NCBITaxon:146032 Goose circovirus | NCBITaxon:146032 Goose circovirus |
| UMLS:C1084975 Geastrum hansagiensis | NCBITaxon:68764 Geastrum | MESH:C000671173 Geastrum hansagiensis | NCBITaxon:2654643 Geastrum hansagiense | NCBITaxon:68764 Geastrum | NCBITaxon:68764 Geastrum |
| UMLS:C4619746 Altererythrobacter flavus | NCBITaxon:2781856 Altererythrobacter flavalbus | MESH:C000648366 Altererythrobacter flavus | NCBITaxon:2055955 Tsuneonella flava | NCBITaxon:2781856 Altererythrobacter flavalbus | NCBITaxon:2781856 Altererythrobacter flavalbus |
