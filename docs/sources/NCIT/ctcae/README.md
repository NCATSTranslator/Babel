# NCIt CTCAE terms

CTCAE (Common Terminology Criteria for Adverse Events) is NCI's vocabulary for recording an event
seen in a clinical trial and grading its severity from 1 to 5. NCIt carries each CTCAE line item as
its own class, labelled with a suffix: [`NCIT:C55060`](http://purl.obolibrary.org/obo/NCIT_C55060)
"Hypertension, CTCAE", [`NCIT:C221343`](http://purl.obolibrary.org/obo/NCIT_C221343)
"Hypertension, CTCAE 6.0". The suffix doesn't name a different disorder. NCIt defines
`NCIT:C55060` as "a disorder characterized by a pathological increase in blood pressure", and what
the CTCAE entry adds is the grading criteria.

Until the `CTCAE` concord, every one of these classes was a single-identifier clique, typed
`biolink:PhenotypicFeature`, beside the clique of the disease it names. Clinical-trials data
grounds a trial's condition to them, so those edges never met the disease's other edges.

## Why nothing placed them

The UMLS concord is what joins most NCIt codes to their disease. It can't reach the CTCAE classes:
each one has a CUI of its own (`NCIT:C55060` is C1963138), and in UMLS 2026AA the only other atoms
on any of those CUIs are Metathesaurus-generated ones (one also has a CST atom). No MedDRA, SNOMED
or MeSH atom shares a CTCAE CUI. The
Metathesaurus does relate them to the base concept (C1963138 `RO` C0020538 "Hypertensive
disease"), but loosely: about half of the CTCAE CUIs that have such a link have two to six of
them, some pointing at other CTCAE terms.

## The MedDRA map

NCIt maps each CTCAE term to a MedDRA lowest level term, in a `P375 Maps_To` axiom annotated with
the target code (`P395`), terminology (`P396`), relationship (`P393`), term type (`P394`) and
MedDRA version (`P397`). For `NCIT:C55060` that is MedDRA 10020772 "Hypertension", relationship
"Has Synonym". The UMLS concord already puts `MEDDRA:10020772` in the
[`MONDO:0005044`](http://purl.obolibrary.org/obo/MONDO_0005044) "hypertensive disorder" clique, so
the map carries the CTCAE term to the disease clique, and every version of a term to the same one.

CTCAE terms are MedDRA terms: for every row the concord writes, the MedDRA name is the CTCAE label
with its suffix removed. UberGraph keeps the axiom annotations, so `ncit.fetch_meddra_maps()`
(rule `get_ncit_meddra_maps`) reads all of NCIt's MedDRA maps in one query, and
`build_ctcae_meddra_concord()` (rule `disease_ctcae_concord`) chooses the rows.

## What the concord leaves out

NCIt has about 6,000 classes with a MedDRA map, and most of them should not be concorded through it:

- **Classes that aren't CTCAE terms.** A plain NCIt concept's map usually agrees with its clique
  already, but 78 would merge two existing cliques, among them
  [`NCIT:C28397`](http://purl.obolibrary.org/obo/NCIT_C28397) "Asthma" with
  [`MONDO:0100470`](http://purl.obolibrary.org/obo/MONDO_0100470) "reactive airway disease". The
  test is the label suffix (`CTCAE_LABEL_PATTERN`), not NCIt's `P322 Contributing_Source` "CTCAE",
  which also tags plain concepts such as "Heart Failure" and "Septicemia", whose maps would merge
  cliques too.
- **Grade terms**, such as [`NCIT:C54996`](http://purl.obolibrary.org/obo/NCIT_C54996) "Grade 1
  Hypertension, CTCAE". NCIt maps each grade to its term's MedDRA code, so 3,516 grade classes would
  otherwise join the disease clique as if they were synonyms of it.
- **"Other, Specify" catch-alls**, such as "Cardiac Disorders - Other, Specify, CTCAE". Each maps to
  a MedDRA system organ class, whose clique is the whole class ("heart disorder").
- **Relationships other than "Has Synonym"** ("Narrower Than", "Broader Than", "Related To").

A CTCAE term NCIt maps to two different MedDRA codes would bridge their cliques, so it is left out
and listed in the concord's metadata. No term does this now. The same code under two MedDRA versions
is one row.

## Measurement

[`scripts/measure_ctcae_concord.py`](scripts/measure_ctcae_concord.py) runs
`build_ctcae_meddra_concord()` over a MedDRA map file and looks up both sides of every row in the
development Node Normalization service, which serves the last released build. Its output for the
NCIt in UberGraph on 2026-12-16 is [`measure_ctcae_concord.txt`](measure_ctcae_concord.txt), with
one row per concord row in [`ctcae-meddra-joins.csv`](ctcae-meddra-joins.csv):

- 901 CTCAE terms are concorded: 784 join an existing clique, and 117 map to a MedDRA code that
  NodeNorm doesn't return.
- 556 of the cliques joined are Disease cliques and 228 PhenotypicFeature. A CTCAE term takes its
  clique's type, so "Chronic Kidney Disease, CTCAE" becomes a Disease.
- No row merges two existing cliques: the 784 terms join 747 cliques, at most three to a clique,
  and the three are versions of one term. Each of the 30 terms with more than one version has all
  its versions in one clique.
- The map covers about half of the non-grade CTCAE terms. 177 PRO-CTCAE and Ped-PRO-CTCAE terms
  have no MedDRA map, nor do most CTCAE 3.0 terms, many of them composites with no MedDRA
  counterpart ("Ureter Infection with Unknown Absolute Neutrophil Count, CTCAE"). 153 unmapped
  terms share a base name with a mapped one ("Anxiety, CTCAE 3.0"). Joining those would mean
  matching names, which this concord doesn't do.

The pipeline's own `ids/NCIT` decides which terms are eligible. The script defaults to the CTCAE
terms NodeNorm knows, which stands in for the released build's file; pass `--ncit-ids` to measure
against a finished build's instead.

## Known limitations

**117 MedDRA codes are missing from every clique.**
[`MEDDRA:10021097`](http://identifiers.org/meddra/10021097) "Hypotension" is in MRCONSO on CUI
C0020649, whose clique is [`HP:0002615`](http://purl.obolibrary.org/obo/HP_0002615) "Hypotension",
but the released build doesn't put the MedDRA code in it. Until that is fixed, each of these 117
CTCAE terms forms a two-identifier clique with its MedDRA code rather than joining the disease.

**A CTCAE term inherits wherever Babel puts its MedDRA code.** In 283 of the 784 joins the clique's
name differs from the CTCAE term's. Most are synonyms ("Dry Mouth, CTCAE" joins
[`HP:0000217`](http://purl.obolibrary.org/obo/HP_0000217) "Xerostomia"), but about two dozen land in
a broader or a different clique. In every one traced, the MedDRA code is on the right CUI and that
CUI has been merged into the wrong clique, so fixing the merge fixes the CTCAE term with it; a
bad-xref row for the CTCAE term would leave the MedDRA code where it is. The full list is the rows
of `ctcae-meddra-joins.csv` whose `clique_label` differs from the `ncit_label`.

The cases below were traced in 2026jul22 and then replayed on inputs modelled on the next build
([`../../HP/umls-term-types/README.md`](../../HP/umls-term-types/README.md) says which), once with
every HPO term type and once with `umls.HPO_CONCORD_TTYS`:

- **Fixed by `HPO_CONCORD_TTYS`.** An HPO synonym or entry-term atom tied the HP term to a second
  CUI. "Seizure, CTCAE 5.0" and "6.0" left
  [`MONDO:0005027`](http://purl.obolibrary.org/obo/MONDO_0005027) "epilepsy" (an entry term
  "Epilepsy" of [`HP:0001250`](http://purl.obolibrary.org/obo/HP_0001250)); they also need the
  visual-epilepsy bad-xref rows of [#1445](https://github.com/NCATSTranslator/Babel/issues/1445),
  without which they would move to visual epilepsy. "Colonic Ulcer, CTCAE" leaves
  [`HP:0012425`](http://purl.obolibrary.org/obo/HP_0012425) "Stercoral ulcer", "Urinary Urgency,
  CTCAE" leaves [`MONDO:0006624`](http://purl.obolibrary.org/obo/MONDO_0006624) "overactive
  bladder", and "Lung Infection, CTCAE" leaves
  [`MONDO:0005936`](http://purl.obolibrary.org/obo/MONDO_0005936) "recurrent pneumonia".
- **Separate either way in the replay.** Dizziness, Vertigo, Laryngospasm, Flushing, Conduction
  Disorder, Esophageal Ulcer, Dermatitis Psoriasiform, Peripheral Motor Neuropathy and Muscle Cramp
  stay out of the wrong clique with or without the HPO change. Several of these merges ran through
  HP's own UMLS and SNOMED xrefs, which HP 2026-09-01 removed
  ([#1203](https://github.com/NCATSTranslator/Babel/issues/1203)); the others weren't traced, and
  the replay uses January 2026 DOID and EFO concords, so check them in the next build.
- **Still merged**, each by a mapping in another source:

| CTCAE term | joins | through |
|---|---|---|
| "Ataxia, CTCAE 5.0" and "6.0" | [`HP:0010867`](http://purl.obolibrary.org/obo/HP_0010867) "Dyssynergia" | UMLS files HP:0010867's preferred term on C0004134 "Ataxia" |
| "Hyperkeratosis, CTCAE" | [`MONDO:0007758`](http://purl.obolibrary.org/obo/MONDO_0007758) "epidermolytic palmoplantar keratoderma, 1" | MONDO's SNOMEDCT:399955009, whose synonym "Tylosis" UMLS files on C0870082 "Hyperkeratosis" |
| "Hypomagnesemia, CTCAE" | [`MONDO:0018100`](http://purl.obolibrary.org/obo/MONDO_0018100) "familial primary hypomagnesemia" | MONDO's exactMatch to C0151723 "Hypomagnesemia" |
| "Allergic Reaction, CTCAE" | [`MONDO:0005271`](http://purl.obolibrary.org/obo/MONDO_0005271) "allergic disease" | MONDO's exactMatch to NCIT:C114476 "Allergic Reaction" |
| "Bronchospasm, CTCAE" | [`MONDO:0001358`](http://purl.obolibrary.org/obo/MONDO_0001358) "bronchial disorder" | MONDO's exactMatch to NCIT:C34439 "Bronchospasm" |
| "Eosinophilia, CTCAE" | [`MONDO:0015691`](http://purl.obolibrary.org/obo/MONDO_0015691) "hypereosinophilic syndrome" | DOID:999's xref to C0014457 "Eosinophilia" |
| "Joint Infection, CTCAE" | [`MONDO:0006816`](http://purl.obolibrary.org/obo/MONDO_0006816) "arthropathy" | DOID:381's xref to C0157749 "Arthropathy associated with infection" |
| "Encephalopathy, CTCAE" | [`MONDO:0005560`](http://purl.obolibrary.org/obo/MONDO_0005560) "brain disorder" | DOID:936's xref to C0085584 "Encephalopathies" |
| "Rhinitis Infective, CTCAE" | [`MONDO:0005709`](http://purl.obolibrary.org/obo/MONDO_0005709) "common cold" | UMLS files MedDRA's "Rhinitis infective" on C0009443 "Common Cold" |

**Merging drops the severity scale.** The grade is not in the CTCAE term's identity, and the grade
terms stay single-identifier cliques of their own. A grade recorded on an edge belongs there as a
qualifier.
