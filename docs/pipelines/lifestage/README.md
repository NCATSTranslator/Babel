# Life stages

The `lifestage` pipeline (`src/createcompendia/lifestage.py`, `src/snakefiles/lifestage.snakefile`)
writes `LifeStage.txt`: stages of an organism's life cycle, typed `biolink:LifeStage`. Build it with
`uv run snakemake -c all lifestage`. Because it owns MeSH descriptors, it needs every MeSH-owning
pipeline's `ids/MESH` and the UMLS download (`UMLS_API_KEY`), like the other five.

## Why Babel has it

Translator uses life stages as qualifier values, not as edge subjects or objects. The Alliance
ingest in `translator-ingests` writes `biolink:stage_qualifier` on `expressed_in` edges, from
Alliance's UBERON stage slim (e.g. [`UBERON:0000068`](http://purl.obolibrary.org/obo/UBERON_0000068)
"embryo stage"). Before this pipeline, Node Normalization returned nothing for any UBERON, HsapDv,
MmusDv, ZFS, FBdv or WBls stage, and MeSH's stage descriptors were typed `biolink:OrganismTaxon`.

## What goes in

| Prefix | Terms | Read from | Taxon | Root(s) |
| ------ | ----: | --------- | ----- | ------- |
| UBERON | 54 | UberGraph | none (pan-species) | [`UBERON:0000105`](http://purl.obolibrary.org/obo/UBERON_0000105) "life cycle stage" |
| HsapDv | 239 | UberGraph | `NCBITaxon:9606` | [`HsapDv:0000000`](http://purl.obolibrary.org/obo/HsapDv_0000000) "life cycle stage" |
| MmusDv | 134 | UberGraph | `NCBITaxon:10090` | [`MmusDv:0000000`](http://purl.obolibrary.org/obo/MmusDv_0000000) "life cycle stage" |
| ZFS | 53 | `zfs.owl` | `NCBITaxon:7955` | [`ZFS:0100000`](http://purl.obolibrary.org/obo/ZFS_0100000) "zebrafish stage" |
| FBdv | 184 | UberGraph | `NCBITaxon:7227` | [`FBdv:00005259`](http://purl.obolibrary.org/obo/FBdv_00005259) "developmental stage", [`FBdv:00007012`](http://purl.obolibrary.org/obo/FBdv_00007012) "life stage", [`FBdv:00007013`](http://purl.obolibrary.org/obo/FBdv_00007013) "age" |
| WBls | 773 | UberGraph | `NCBITaxon:6239` | [`WBls:0000075`](http://purl.obolibrary.org/obo/WBls_0000075) "worm life stage" |
| MESH | 6 | `mesh.nt` | none | tree `B05.500` "Life Cycle Stages" |
| UMLS | — | MRCONSO | none | the CUIs that follow the MeSH descriptors |

Counts are from 2026-11-30, after leaving out two placeholders that are not stages:
[`ZFS:0000000`](http://purl.obolibrary.org/obo/ZFS_0000000) "unknown" and
[`WBls:0000002`](http://purl.obolibrary.org/obo/WBls_0000002) "all stages Ce", which model organism
databases use when a stage is unknown or unrestricted (`lifestage.PLACEHOLDER_STAGES`). Each root
set covers every live class its ontology defines, except FBdv, whose roots leave out its process
terms (the embryonic mitotic cycles under GO's "biological_process", "oogenesis",
"spermatogenesis"). Babel's UberGraph does not load ZFS (its terms appear there only as references,
with no label or hierarchy), so `src/datahandlers/zfs.py` reads ZFIN's `zfs.owl` instead and writes
ZFS's labels too.

UBERON's stage branch lies outside the "anatomical entity" root the anatomy pipeline walks, so no
other pipeline took these terms. Biolink registers UBERON and the five species prefixes for
`LifeStage`, but not MESH or UMLS, so `config.yaml: lifestage_extra_prefixes_by_biolink_class`
exempts those two until [#1485](https://github.com/NCATSTranslator/Babel/issues/1485) gets them
registered.

## Species stages stay their own cliques

Each species ontology describes one species, and every one of its terms carries that species in its
`taxa` file (`rule lifestage_taxa`). They are not merged into the UBERON stage they correspond to:

- UBERON's own mapping file, `uberon.sssom.tsv` (release v2026-11-05), records the species links as
  `semapv:crossSpeciesExactMatch`, not `skos:exactMatch`. None of the 54 stages has a
  `skos:exactMatch` to anything.
- The concepts differ. A species' stage has its own boundaries
  ([`HsapDv:0000258`](http://purl.obolibrary.org/obo/HsapDv_0000258) "adult stage" is not
  [`UBERON:0000113`](http://purl.obolibrary.org/obo/UBERON_0000113) "post-juvenile adult stage"),
  and each species ontology resolves stages its own way (Carnegie, Theiler, week and year stages).
- The mappings are not 1:1. `UBERON:0000105` maps to the root of every species ontology, and
  [`UBERON:0000092`](http://purl.obolibrary.org/obo/UBERON_0000092) "post-embryonic stage" to three
  WBls terms. Merging would make cliques spanning many species under one label, with no taxon.

The UBERON-to-species relationship is a hierarchy, and belongs in a knowledge graph or a future
conflation, not in a clique.

## UBERON's dbxrefs are not read

UBERON's stage dbxrefs (`oboInOwl:hasDbXref`, 402 of them) are mostly the species links above. The
rest point at things that are not stages: zygote stage xrefs
[`NCIT:C12601`](http://purl.obolibrary.org/obo/NCIT_C12601) (the zygote *cell*, in Babel's Cell
compendium), late adult stage xrefs `UMLS:C0001792` (the "Elderly" population), and the mapping file
calls both `skos:narrowMatch`. Reading them would pull stages into cell and population cliques.

## MeSH and UMLS

MeSH files its stage descriptors under `B05.500` "Life Cycle Stages", inside B05 "Organism Forms",
so they used to go to taxon. lifestage now owns `B05.500` (`src/datahandlers/mesh/tree_numbers.py`).
Three subtrees of it are protozoan cell forms, not stages (Oocysts with Sporozoites, Schizonts with
Merozoites, Trophozoites); every descriptor in them is also under `A11.870` Protozoan cells, so
anatomy owns those subtrees as `Cell`. That also fixes a duplicate: they used to be in both
anatomy's and taxon's `ids/MESH` (seen in the 2025dec11 build).

What lifestage takes from MeSH, with MeSH's scope note:

- [`MESH:D008018`](https://meshb.nlm.nih.gov/record/ui?ui=D008018) "Life Cycle Stages"
- [`MESH:D007814`](https://meshb.nlm.nih.gov/record/ui?ui=D007814) "Larva": "Wormlike or grublike
  stage, following the egg in the life cycle of insects, worms, and other metamorphosing animals."
- [`MESH:D009758`](https://meshb.nlm.nih.gov/record/ui?ui=D009758) "Nymph"
- [`MESH:D011679`](https://meshb.nlm.nih.gov/record/ui?ui=D011679) "Pupa"
- [`MESH:D058487`](https://meshb.nlm.nih.gov/record/ui?ui=D058487) "Cercaria" and
  [`MESH:D058488`](https://meshb.nlm.nih.gov/record/ui?ui=D058488) "Metacercariae", trematode larval
  forms under Larva. These are the most debatable members: MeSH describes them as larval *forms*.

MeSH's embryo stages are not here: MeSH files "Cleavage Stage, Ovum" as an embryonic structure
(`A16.166`), and Blastula is in Babel's blastoderm anatomy clique. lifestage is the sixth pipeline
in `config.yaml: umls_mesh_owning_pipelines`, so each descriptor's UMLS CUI follows it here
(`docs/sources/UMLS/CuiFollowsMesh.md`). No UMLS semantic type selects stages cleanly, so
lifestage's `ids/UMLS` holds only those CUIs. UBERON is not a UMLS source vocabulary, so UMLS has no
link to it.

### The manual concord

No source links the MeSH stages to UBERON: UBERON xrefs only `MESH:D008018`, and its mapping file
has no MeSH rows for stages. `input_data/manual_concords/lifestage.txt` (four rows, read by
`rule lifestage_manual_concord`) joins Life Cycle Stages, Larva, Nymph and Pupa to
[`UBERON:0000105`](http://purl.obolibrary.org/obo/UBERON_0000105) "life cycle stage",
[`UBERON:0000069`](http://purl.obolibrary.org/obo/UBERON_0000069) "larval stage",
[`UBERON:0014405`](http://purl.obolibrary.org/obo/UBERON_0014405) "nymph stage" and
[`UBERON:0000070`](http://purl.obolibrary.org/obo/UBERON_0000070) "pupal stage".
`lifestage_unique_prefixes` restricts UBERON and MESH, so a bad row can never merge two stages.

## What the first build produced

A local `lifestage` build on 2026-11-30 (UMLS 2026AA, MeSH 2026, UberGraph and `zfs.owl` of that
day) wrote 1,439 cliques with no missing identifiers (`reports/lifestage_completeness.txt`): 1,433
single-identifier cliques (50 UBERON, 239 HsapDv, 134 MmusDv, 53 ZFS, 184 FBdv, 773 WBls), four
UBERON+MESH+UMLS cliques from the manual concord, and two MESH+UMLS cliques (Cercaria,
Metacercariae). Every node has a label, and every species-stage node carries its taxon.

What moved out of other compendia, compared with the released build in Node Normalization:

- Larva, Nymph, Pupa, Cercaria and Metacercariae were each a two-member `OrganismTaxon` clique
  (the MeSH descriptor and its CUI). Each moves whole; nothing is split or left behind in taxon.
- `MESH:D008018` "Life Cycle Stages" was a one-member `OrganismTaxon` clique, and its CUI
  `UMLS:C0023675` a leftover-UMLS `InformationContentEntity`. They are now one clique with
  `UBERON:0000105`.
- The five protozoan cell forms leave taxon's `ids/MESH` and stay in anatomy as `Cell`.

`intermediate/umls/mesh_ownership.tsv` gives lifestage exactly these six CUIs.

## Not included

- Species stage ontologies Biolink does not register for `LifeStage` (RnorDv, GgalDv, XAO and about
  20 others UBERON maps to): `write_compendium()` would drop their identifiers.
- UMLS stage concepts with no MeSH descriptor here, such as `UMLS:C4323854` "Adult stage", which
  stay in the leftover UMLS compendium.
- MeSH age groups (`M01.060`: Infant, Adult, Aged): these name populations of people, not stages.
