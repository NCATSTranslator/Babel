# How UMLS decorates the names in its taxon labels

Among the labels of the 852,135 MeSH and UMLS records in the raw taxon concords,
255 of which have a contested link to NCBITaxon. Written by
`scripts/label_decorations.py`; `undecorated_label()` in `src/createcompendia/taxon.py` says
which of these are removed before a label is compared with a taxon's names, and why.

## Leading rank

| value | labels | contested | removed | example |
|---|---:|---:|---|---|
| genus | 2,572 | 8 | yes | `UMLS:C0002642` `Genus Amoeba` |
| family | 482 | 4 | yes | `UMLS:C0005759` `Family Meloidae - blister beetle` |
| order | 87 | 3 | yes | `UMLS:C0000890` `Order Acarina` |
| subfamily | 72 | 0 | yes | `UMLS:C0003146` `Subfamily Antilopinae (organism)` |
| class | 37 | 0 | yes | `UMLS:C0320854` `Class Perkinsea` |
| suborder | 27 | 0 | yes | `UMLS:C0323581` `Suborder Mesostigmata` |
| phylum | 25 | 0 | yes | `UMLS:C0003965` `Phylum Ascomycota` |
| superfamily | 23 | 0 | yes | `UMLS:C0040946` `Superfamily Trichostrongyloidea` |
| subclass | 16 | 1 | yes | `UMLS:C0322377` `Subclass Polyopisthocotylea` |
| infraorder | 11 | 0 | yes | `UMLS:C0023300` `Infraorder Lemuriformes` |
| superorder | 9 | 0 | yes | `UMLS:C0024852` `Superorder Marsupalia (organism)` |
| subphylum | 5 | 0 | yes | `UMLS:C0010395` `Subphylum Crustacea` |
| tribe | 4 | 0 | yes | `UMLS:C1011085` `Tribe Stomoxyini` |
| infraclass | 2 | 0 | yes | `UMLS:C1055762` `Infraclass Neocopepoda` |
| subgenus | 2 | 0 | no | `UMLS:C3669610` `Subgenus Osphranter` |
| superclass | 1 | 0 | yes | `UMLS:C0682499` `Superclass Asterozoa` |

## Trailing "(...)"

| value | labels | contested | removed | example |
|---|---:|---:|---|---|
| organism | 261 | 6 | yes | `UMLS:C0003146` `Subfamily Antilopinae (organism)` |
| plant | 36 | 0 | no | `UMLS:C0004953` `Belladonna (plant)` |
| fungus | 8 | 0 | no | `UMLS:C0040933` `Trichophyton (fungus)` |
| fish | 5 | 0 | no | `UMLS:C0037246` `Skates (Fish)` |
| bacteria | 3 | 0 | no | `UMLS:C0315073` `Clostridium bifermentans (bacteria)` |
| ex tamarit et al. 2024 | 3 | 0 | no | `UMLS:C5857293` `Candidatus Asgardarchaeia (ex Tamarit et al. 2024)` |
| nom. illeg. | 3 | 0 | no | `UMLS:C5579976` `Bacillus oceani (ex Liu et al. 2013) (nom. illeg.)` |
| nom. nud. | 3 | 0 | no | `UMLS:C4445506` `Neofamilia (nom. nud.)` |
| prunus dulcis x prunus persica | 3 | 0 | no | `UMLS:C5279188` `(Prunus dulcis x Prunus persica) x (Prunus dulcis x Prunus persica)` |
| b-austria-1359417-2021 | 2 | 0 | no | `MESH:C000726932` `Influenza B virus (B-Austria-1359417-2021)` |
| b-brisbane-60-2008 | 2 | 0 | no | `MESH:C000726940` `Influenza B virus (B-Brisbane-60-2008)` |
| b-colorado-06-2017 | 2 | 0 | no | `MESH:C000726941` `Influenza B virus (B-Colorado-06-2017)` |
| b-hubei-wujiagang-158-2009 | 2 | 0 | no | `MESH:C000726942` `Influenza B virus (B-Hubei-Wujiagang-158-2009)` |
| b-massachusetts-2-2012 | 2 | 0 | no | `MESH:C000726944` `Influenza B virus (B-Massachusetts-2-2012)` |
| b-panama-45-1990 | 2 | 0 | no | `MESH:C000726935` `Influenza B virus (B-Panama-45-1990)` |
| b-phuket-3073-2013 | 2 | 0 | no | `MESH:C000726946` `Influenza B virus (B-Phuket-3073-2013)` |
| b-singapore-222-79 | 2 | 0 | no | `MESH:C000726936` `Influenza B virus (B-Singapore-222-79)` |
| b-yamagata-16-1988 | 2 | 0 | no | `MESH:C000726930` `Influenza B virus (B-Yamagata-16-1988)` |
| bird | 2 | 0 | no | `UMLS:C0325553` `Hawks (bird)` |
| eukaryote | 2 | 1 | no | `UMLS:C0012518` `Dipetalonema perstans (eukaryote)` |
| heliconius erato favorinus x heliconius erato petiverana | 2 | 0 | no | `UMLS:C3589515` `Heliconius erato petiverana x (Heliconius erato favorinus x Heliconius erato petiverana)` |
| invertebrate | 2 | 0 | no | `UMLS:C0020045` `Musca domestica (invertebrate)` |
| megalobrama amblycephala x megalobrama terminalis | 2 | 0 | no | `UMLS:C4397430` `(Megalobrama amblycephala x Megalobrama terminalis) x (Megalobrama amblycephala x Megalobrama terminalis)` |
| megalobrama amblycephala x parabramis pekinensis | 2 | 0 | no | `UMLS:C4397431` `(Megalobrama amblycephala x Parabramis pekinensis) x (Megalobrama amblycephala x Parabramis pekinensis)` |
| sebastes trivittatus x sebastes schlegelii | 2 | 0 | no | `UMLS:C5804226` `Sebastes schlegelii x (Sebastes trivittatus x Sebastes schlegelii)` |
| (97 others) | 99 | 0 | 0 of them | |

## Trailing "<...>"

| value | labels | contested | removed | example |
|---|---:|---:|---|---|
| eudicots | 471 | 0 | yes | `UMLS:C0330390` `Beta <eudicots>` |
| genus | 139 | 0 | yes | `UMLS:C0001692` `Aedes <genus>` |
| subgenus | 139 | 0 | no | `UMLS:C0322986` `Bironella <subgenus>` |
| monocots | 132 | 0 | yes | `UMLS:C0331575` `Setaria <monocots>` |
| moths | 122 | 0 | yes | `UMLS:C0323247` `Arctiinae <moths>` |
| gastropods | 101 | 0 | yes | `UMLS:C0323929` `Stagnicola <gastropods>` |
| beetles | 98 | 0 | yes | `UMLS:C0040882` `Tribolium <beetles>` |
| flies | 78 | 0 | yes | `UMLS:C0323156` `Hypoderma <flies>` |
| ascomycete fungi | 59 | 0 | yes | `UMLS:C0320054` `Volutella <ascomycete fungi>` |
| bony fishes | 56 | 0 | yes | `UMLS:C1002257` `Rivulinae <bony fishes>` |
| bugs | 49 | 0 | yes | `UMLS:C0998625` `Urostylidae <bugs>` |
| crustaceans | 44 | 0 | yes | `UMLS:C0998329` `Branchiura <crustaceans>` |
| red algae | 36 | 0 | yes | `UMLS:C1002534` `Chondracanthus <red algae>` |
| basidiomycete fungi | 31 | 0 | yes | `UMLS:C0319673` `Lactarius <basidiomycete fungi>` |
| flatworms | 31 | 0 | yes | `UMLS:C0013279` `Dugesia <flatworms>` |
| mosses | 31 | 0 | yes | `UMLS:C1017045` `Bartramia <mosses>` |
| birds | 29 | 0 | yes | `UMLS:C0999312` `Bambusicola <birds>` |
| wasps, ants & bees | 26 | 0 | yes | `UMLS:C1016323` `Urolepis <wasps, ants & bees>` |
| green algae | 25 | 0 | yes | `UMLS:C0996472` `Bryopsis <green algae>` |
| bivalves | 24 | 0 | yes | `UMLS:C1002501` `Lucina <bivalves>` |
| butterflies | 24 | 0 | yes | `UMLS:C0998454` `Pieris <butterflies>` |
| segmented worms | 22 | 0 | yes | `UMLS:C0524675` `Eisenia <segmented worms>` |
| flowering plants | 21 | 0 | yes | `UMLS:C0997110` `Euryale <flowering plants>` |
| scale insects | 21 | 0 | yes | `UMLS:C1470541` `Geococcus <scale insects>` |
| hydrozoans | 18 | 0 | yes | `UMLS:C1006913` `Liriope <hydrozoans>` |
| (1,122 others) | 1,616 | 3 | 1,117 of them | |
