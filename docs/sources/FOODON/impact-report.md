# Source impact report: FOODON

- Generated: 2026-12-16 02:55:25 UTC
- Babel commit: 5a4be6938bf7d014eb6379e9664f2a83986288b0
- Source pipelines: food
- Source prefixes: FOODON
- Source concords: FOODON_UMLS
- Comparison mode: synthetic

## 1. Identifiers added

Totals: 14,779 identifiers across 1 prefix(es) in 1 pipeline(s).

### By prefix

- FOODON: 14,779

### By pipeline

- food: 14,779

## 2. Biolink types

### Overall declared type breakdown

- biolink:Food: 14,779

### Source-declared (from each ids file)

- food / FOODON
  - biolink:Food: 14,779

### Final compendium-assigned (after glom)

- food / Food.txt: 14,779 FOODON identifiers

## 3. Cross-references added

Totals: 1,475 cross-reference rows across 1 concord file(s).

### By pipeline

- food / FOODON: 1,475

### Partner prefix breakdown (per pipeline)

- food
  - UMLS: 1,475

### Join pathways (every asserted cross-reference, not only this source's own)

`status` is `added` when one of FOODON's own concord files asserts the pathway and
`from_other_source` when another source's does — the latter may predate this addition. The prefix
pair is sorted, so `asserted_by` is what tells you which side declared it.

| pipeline | predicate | prefix pair | asserted by | status | xrefs |
|---|---|---|---|---|---|
| food | `skos:exactMatch` | FOODON ↔ UMLS | `FOODON_UMLS` | added | 1,475 |
| food | `skos:exactMatch` | FOODON ↔ foodb.food | `FOODB_FOODON` | from_other_source | 1,121 |

## 4. Clique impact

**Worst-case view.** This report is computed from the intermediate identifier and concord files and
cannot see downstream filtering that happens later in the build — most notably the Biolink Model's
per-class prefix restrictions, which drop identifiers whose prefix is not permitted for a clique's
biolink type. The counts and detail files below are therefore an *upper bound*: they show every
change the source could introduce before that filtering is applied.

### food

- 12,883 new cliques composed only of FOODON identifiers (a 136.95% increase over the 9,407
  pre-existing cliques)
- 1,213 existing cliques contain FOODON identifiers in the after state (12.89% of the 9,407
  pre-existing cliques). Of these, 0 cliques gain at least one structurally new identifier from
  FOODON, and 1,213 already contained the FOODON CURIE via an xref from another source — FOODON's
  ids file now also lists those existing CURIEs as first-class typed identifiers.
- 0 existing cliques will be merged because of new FOODON cross-references
- 0 structurally-new FOODON identifiers are added to existing cliques (0 via expansion, 0 via
  merges). This is distinct from the 0 existing cliques that change, since one clique can gain
  several identifiers.
- Total cliques in this pipeline go from 9,407 to 22,290

#### Sample pure-new cliques (up to 3)

- [`FOODON:00000070`](http://purl.obolibrary.org/obo/FOODON_00000070) "lobster tail food product"
- [`FOODON:00000072`](http://purl.obolibrary.org/obo/FOODON_00000072) "mammalian meat (ground)"
- [`FOODON:00000073`](http://purl.obolibrary.org/obo/FOODON_00000073) "cereal food fines
  (byproduct)"

#### Sample expanded cliques (up to 3)

Of the 1,213 cliques that contain FOODON identifiers in the after state, 0 would also see their
preferred identifier change as a result of adding FOODON. The sample below leads with
preferred-id-change cliques (if any), then structurally grown cliques, then cliques where FOODON
only adds CURIEs that were already present via xref. Within each clique, identifiers are listed in
the same order they would appear in the compendium (biolink prefix priority, then lexicographic
within prefix).

- Clique with 7 identifiers — typed as `biolink:Food` — FOODON CURIE already present via xref:
  - [`FOODON:00001131`](http://purl.obolibrary.org/obo/FOODON_00001131) "poultry meat food product"
    **(existing identifier, also added by FOODON)** **(preferred)**
  - [`FOODON:00001283`](http://purl.obolibrary.org/obo/FOODON_00001283) "poultry food product"
    **(existing identifier, also added by FOODON)**
  - [`FOODON:03307064`](http://purl.obolibrary.org/obo/FOODON_03307064) "poultry (raw)"
    **(existing identifier, also added by FOODON)**
  - [`FOODON:03315174`](http://purl.obolibrary.org/obo/FOODON_03315174) "poultry meat product"
    **(existing identifier, also added by FOODON)**
  - [`FOODON:03317345`](http://purl.obolibrary.org/obo/FOODON_03317345) "poultry meat product (raw)"
    **(existing identifier, also added by FOODON)**
  - [`UMLS:C0032852`](http://identifiers.org/umls/C0032852) "Poultry Products"
  - [`UMLS:C0452888`](http://identifiers.org/umls/C0452888) "Poultry Meat"
- Clique with 7 identifiers — typed as `biolink:Food` — FOODON CURIE already present via xref:
  - [`foodb.food:FOOD00206`](http://foodb.ca/foods/FOOD00206) "Ginger" **(preferred)**
  - [`FOODON:00001901`](http://purl.obolibrary.org/obo/FOODON_00001901) "ginger food product"
    **(existing identifier, also added by FOODON)**
  - [`FOODON:00003717`](http://purl.obolibrary.org/obo/FOODON_00003717) "ginger root"
    **(existing identifier, also added by FOODON)**
  - [`FOODON:03000220`](http://purl.obolibrary.org/obo/FOODON_03000220) "ginger root (whole or
    pieces)" **(existing identifier, also added by FOODON)**
  - [`FOODON:03309840`](http://purl.obolibrary.org/obo/FOODON_03309840) "ginger root (raw)"
    **(existing identifier, also added by FOODON)**
  - [`UMLS:C0162751`](http://identifiers.org/umls/C0162751) "Ginger (dietary)"
  - [`UMLS:C0936048`](http://identifiers.org/umls/C0936048) "Root ginger"
- Clique with 7 identifiers — typed as `biolink:Food` — FOODON CURIE already present via xref:
  - [`foodb.food:FOOD00025`](http://foodb.ca/foods/FOOD00025) "Common beet" **(preferred)**
  - [`FOODON:00002289`](http://purl.obolibrary.org/obo/FOODON_00002289) "sugar beet food product"
    **(existing identifier, also added by FOODON)**
  - [`FOODON:00003412`](http://purl.obolibrary.org/obo/FOODON_00003412) "sugar beet"
    **(existing identifier, also added by FOODON)**
  - [`FOODON:03302036`](http://purl.obolibrary.org/obo/FOODON_03302036) "sugar beet (raw)"
    **(existing identifier, also added by FOODON)**
  - [`FOODON:03304296`](http://purl.obolibrary.org/obo/FOODON_03304296) "sugar (beet)"
    **(existing identifier, also added by FOODON)**
  - [`FOODON:03315024`](http://purl.obolibrary.org/obo/FOODON_03315024) "beet sugar"
    **(existing identifier, also added by FOODON)**
  - [`UMLS:C3811919`](http://identifiers.org/umls/C3811919) "Sugar beet (substance)"
