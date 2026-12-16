# Source impact report: foodb.food

- Generated: 2026-12-16 15:47:10 UTC
- Babel commit: cd4f201db0976f69663572d29f46300b7777fbe2
- Source pipelines: food
- Source prefixes: foodb.food
- Source concords: FOODB_FOODON
- Comparison mode: synthetic

## 1. Identifiers added

Totals: 992 identifiers across 1 prefix(es) in 1 pipeline(s).

### By prefix

- foodb.food: 992

### By pipeline

- food: 992

## 2. Biolink types

### Overall declared type breakdown

- biolink:Food: 992

### Source-declared (from each ids file)

- food / foodb.food
  - biolink:Food: 992

### Final compendium-assigned (after glom)

- food / Food.txt: 992 foodb.food identifiers

## 3. Cross-references added

Totals: 1,121 cross-reference rows across 1 concord file(s).

### By pipeline

- food / foodb.food: 1,121

### Partner prefix breakdown (per pipeline)

- food
  - FOODON: 1,121

### Join pathways (every asserted cross-reference, not only this source's own)

`status` is `added` when one of foodb.food's own concord files asserts the pathway and
`from_other_source` when another source's does — the latter may predate this addition. The prefix
pair is sorted, so `asserted_by` is what tells you which side declared it.

| pipeline | predicate | prefix pair | asserted by | status | xrefs |
|---|---|---|---|---|---|
| food | `skos:exactMatch` | FOODON ↔ foodb.food | `FOODB_FOODON` | added | 1,121 |

## 4. Clique impact

**Worst-case view.** This report is computed from the intermediate identifier and concord files and
cannot see downstream filtering that happens later in the build — most notably the Biolink Model's
per-class prefix restrictions, which drop identifiers whose prefix is not permitted for a clique's
biolink type. The counts and detail files below are therefore an *upper bound*: they show every
change the source could introduce before that filtering is applied.

### food

- 307 new cliques composed only of foodb.food identifiers (a 1.40% increase over the 21,997
  pre-existing cliques)
- 676 existing cliques contain foodb.food identifiers in the after state (3.07% of the 21,997
  pre-existing cliques). Of these, 0 cliques gain at least one structurally new identifier from
  foodb.food, and 676 already contained the foodb.food CURIE via an xref from another source —
  foodb.food's ids file now also lists those existing CURIEs as first-class typed identifiers.
- 0 existing cliques will be merged because of new foodb.food cross-references
- 0 structurally-new foodb.food identifiers are added to existing cliques (0 via expansion, 0 via
  merges). This is distinct from the 0 existing cliques that change, since one clique can gain
  several identifiers.
- Total cliques in this pipeline go from 21,997 to 22,304

#### Sample pure-new cliques (up to 3)

- [`foodb.food:FOOD00003`](http://foodb.ca/foods/FOOD00003) "Silver linden"
- [`foodb.food:FOOD00005`](http://foodb.ca/foods/FOOD00005) "Allium"
- [`foodb.food:FOOD00010`](http://foodb.ca/foods/FOOD00010) "Lemon verbena"

#### Sample expanded cliques (up to 3)

Of the 676 cliques that contain foodb.food identifiers in the after state, 0 would also see their
preferred identifier change as a result of adding foodb.food. The sample below leads with
preferred-id-change cliques (if any), then structurally grown cliques, then cliques where foodb.food
only adds CURIEs that were already present via xref. Within each clique, identifiers are listed in
the same order they would appear in the compendium (biolink prefix priority, then lexicographic
within prefix).

- Clique with 7 identifiers — typed as `biolink:Food` — foodb.food CURIE already present via xref:
  - [`foodb.food:FOOD00206`](http://foodb.ca/foods/FOOD00206) "Ginger"
    **(existing identifier, also added by foodb.food)** **(preferred)**
  - [`FOODON:00001901`](http://purl.obolibrary.org/obo/FOODON_00001901) "ginger food product"
  - [`FOODON:00003717`](http://purl.obolibrary.org/obo/FOODON_00003717) "ginger root"
  - [`FOODON:03000220`](http://purl.obolibrary.org/obo/FOODON_03000220) "ginger root (whole or
    pieces)"
  - [`FOODON:03309840`](http://purl.obolibrary.org/obo/FOODON_03309840) "ginger root (raw)"
  - [`UMLS:C0162751`](http://identifiers.org/umls/C0162751) "Ginger (dietary)"
  - [`UMLS:C0936048`](http://identifiers.org/umls/C0936048) "Root ginger"
- Clique with 7 identifiers — typed as `biolink:Food` — foodb.food CURIE already present via xref:
  - [`foodb.food:FOOD00148`](http://foodb.ca/foods/FOOD00148) "Almond"
    **(existing identifier, also added by foodb.food)** **(preferred)**
  - [`FOODON:00001587`](http://purl.obolibrary.org/obo/FOODON_00001587) "almond food product"
  - [`FOODON:00003523`](http://purl.obolibrary.org/obo/FOODON_00003523) "almond"
  - [`FOODON:03000218`](http://purl.obolibrary.org/obo/FOODON_03000218) "almond (whole or pieces)"
  - [`FOODON:03301355`](http://purl.obolibrary.org/obo/FOODON_03301355) "almond (raw)"
  - [`UMLS:C0440286`](http://identifiers.org/umls/C0440286) "Almond Nut"
  - [`UMLS:C1531498`](http://identifiers.org/umls/C1531498) "Almond product"
- Clique with 7 identifiers — typed as `biolink:Food` — foodb.food CURIE already present via xref:
  - [`foodb.food:FOOD00025`](http://foodb.ca/foods/FOOD00025) "Common beet"
    **(existing identifier, also added by foodb.food)** **(preferred)**
  - [`FOODON:00001638`](http://purl.obolibrary.org/obo/FOODON_00001638) "beet food product"
  - [`FOODON:00004137`](http://purl.obolibrary.org/obo/FOODON_00004137) "beetroot (raw)"
  - [`FOODON:03306696`](http://purl.obolibrary.org/obo/FOODON_03306696) "beet (raw)"
  - [`FOODON:03317254`](http://purl.obolibrary.org/obo/FOODON_03317254) "beetroot"
  - [`UMLS:C0453112`](http://identifiers.org/umls/C0453112) "Beetroot"
  - [`UMLS:C0600054`](http://identifiers.org/umls/C0600054) "Beets"
