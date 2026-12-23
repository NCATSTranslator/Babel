# SNOMED CT atoms in the UMLS concord

The disease and anatomy pipelines' UMLS concords (`build_disease_umls_relationships()` and
`build_anatomy_umls_relationships()`, through `umls.build_sets()`) pair a CUI with every SNOMED CT
code that MRCONSO files under it as a `SNOMEDCT_US` atom. `umls.SNOMEDCT_CONCORD_TTYS` restricts
the atoms that count to SNOMED CT's preferred term (`PT`) and fully specified name (`FN`). This
page says why, and what the restriction does to the cliques.

## Why only the preferred term and fully specified name

A `SNOMEDCT_US` atom carries the SNOMED CT code whatever its term type, and UMLS files SNOMED CT's
synonyms under whichever CUI they mean. Counting MRCONSO from UMLS 2026AA (English, unsuppressed
atoms, as `umls.check_mrconso_line()` keeps them):

- all 386,110 codes have their `PT` on exactly one CUI, and their `FN` on that same CUI;
- 1,835 codes also have atoms on a second CUI, and every one of those atoms is a synonym-type
  atom: 1,997 `SY`, 173 `SYGB`, 24 `SB`, 10 `MTH_SY`, 5 `PTGB`, 2 `XM`, 1 `MTH_SYGB`;
- 673 of those codes are on two or more CUIs the disease pipeline claims, and 72 on two or more
  anatomy CUIs.

Taking every atom ties each of those codes to all its CUIs. In disease, that merges the concepts:

- [`SNOMEDCT:399955009`](http://snomed.info/id/399955009) "Diffuse palmoplantar keratoderma of
  Thost-Unna" has its `PT` on C4048704 and a synonym "Tylosis" on C0870082 "Hyperkeratosis", which
  put hyperkeratosis and [`HP:0000962`](http://purl.obolibrary.org/obo/HP_0000962)
  "Hyperkeratosis" in [`MONDO:0007758`](http://purl.obolibrary.org/obo/MONDO_0007758)
  "epidermolytic palmoplantar keratoderma, 1".
- Anatomy's filters drop such a code instead, so it is lost rather than merging anything (see
  [Anatomy](#anatomy)): "Rough endoplasmic reticulum" carries "Endoplasmic Reticulum" as a synonym
  on the whole organelle's CUI, "Cerebral cortex" carries "Gray Matter", and
  [`SNOMEDCT:52268002`](http://snomed.info/id/52268002) "Structure of free surface of gingiva" has a
  synonym on C0224527 "Structure of coronal suture of skull".

`{PT}` alone gives exactly the same concord as `{PT, FN}`, since the two are always on one CUI. `FN`
is kept so that a code whose `PT` atom is suppressed in some later release still names its own CUI.
Keeping `SY` was rejected: every extra CUI comes from a synonym-type atom, so keeping `SY` would
keep every one of these merges.

This is the same choice Babel makes for MeSH (`MESH_CONCORD_TTYS`), for HP
([`../../HP/umls-term-types/README.md`](../../HP/umls-term-types/README.md)) and for GO in the
process pipeline (`GO_PREFERRED_TTYS`, [`../GO.md`](../GO.md)).

## Measurement

### Disease

**These results are out of date, and should be redone before the counts are relied on.** The inputs
are the HP replay's, whose
[README](../../HP/umls-term-types/README.md#measurement) says how they differ from what a build now
makes. This replay also read the concords in alphabetical order, with UMLS last, rather than in
`config.yaml`'s. The script now reads them as a build does.

[`scripts/replay_snomed_term_types.py`](scripts/replay_snomed_term_types.py) regenerates the
disease UMLS concord from MRCONSO twice, once taking every SNOMED CT term type and once with
`SNOMEDCT_CONCORD_TTYS`. It gloms each with the pipeline's other concords through
`compute_cliques_for_impact_report()` and diffs the two. Every other source's term types are as
`DEFAULT_ACCEPTABLE_TTYS` has them in both runs (HP restricted to `PT`), so every difference is the
SNOMED CT restriction's. Its output is
[`replay_snomed_term_types.txt`](replay_snomed_term_types.txt), with every split clique in
[`splits.csv`](splits.csv) and every newly formed one in [`merges.csv`](merges.csv).

The inputs are the ones the HP replay assembled: MRCONSO from UMLS 2026AA; HP, MONDO, MONDO_close,
MONDO_GARD and MP concords regenerated from UberGraph on 2026-12-16; DOID, EFO and Manual concords
and every ids file from the 2025dec11 build on `stars.renci.org`.

- **461 cliques split**, into 978 pieces. Of the 517 pieces separated from the larger part, 362 are
  a CUI with its SNOMED CT, MedDRA, NCIt or MeSH codes, 139 a lone CUI, 14 hold an HP term and 2 a
  MONDO term.
- **43 cliques form that didn't before.** Most are an HP term joining its UMLS twin (Ageusia, Toe
  syndactyly, Trichodiscoma, Taussig-Bing anomaly) or a SNOMED CT code joining its `PT` CUI's
  clique (`SNOMEDCT:30721006` with Intention tremor), once the extra CUI that had brought a
  conflicting member is gone.

The separated HP and MONDO pieces are nearly all a broader, narrower or merely related concept that
the shared code had merged:

- "Hyperkeratosis" from epidermolytic palmoplantar keratoderma, 1;
- "Memory impairment" from amnestic disorder;
- "Subcutaneous emphysema" from interstitial emphysema;
- "Sclerodactyly" from limited cutaneous systemic sclerosis;
- "Scarring" from severe cutaneous adverse reaction;
- "Episcleritis" from episcleritis periodica fugax;
- "Esophageal diverticulum" from congenital esophageal diverticulum;
- dyschromatosis universalis hereditaria from "Freckling".

A few are close to synonyms: "Asthenia" from "Weakness", and "Visual impairment" from "Abnormal
vision".

A random sample of 40 of the other separated pieces (seed 1) came out as:

- 21 wrong merges removed: "Depressed mood" from depressive disorder, "Pithomycotoxicosis" from
  "Facial eczema", "Congenital stenosis of aorta" from aortic valve stenosis, "Juvenile
  angiofibroma" from "Angiofibromas", "Neoplasm of endocrine pancreas" from insulinoma, "Manic
  psychosis" from "Manic".
- 5 SNOMED CT codes moved from the clique of a synonym's CUI to the clique of their own `PT`.
- 14 real or near synonyms lost: "Nettle rash" from urticaria, "Ametropia" from refractive error,
  "Endemic oriental hemoptysis" from paragonimiasis, "Disorders of sexual preference" from
  paraphilic disorder.

The lost synonyms cost less than the merges they come with. Each is a CUI UMLS chose to keep apart
from the SNOMED CT concept, and it becomes a singleton clique (a missed join) rather than pulling
another concept into the wrong clique.

### Codes that lose their UMLS link

A code whose `PT` and `FN` are on a CUI that neither pipeline claims, with only a synonym on one
that is, gets no row in either UMLS concord any more. With the ids files of a disease build made on
2026-12-02 and an anatomy build made on 2026-11-18, there are 25, listed in
[`lost_links.tsv`](lost_links.tsv) by [`scripts/list_lost_links.py`](scripts/list_lost_links.py).
Two are still reached through another concord (MONDO's or DOID's).
**The other 23 stop normalizing**, since SNOMED CT has no ids file: "Stress", "Drowsiness", "Serum
potassium level below reference range".

Their old link was to the wrong concept ("Stress" to C0038443 "Stress, Psychological"), so it isn't
worth keeping. The fix is to let a SNOMED CT code follow its `PT` CUI wherever Babel puts it, as
MedDRA codes do ([#1500](https://github.com/NCATSTranslator/Babel/issues/1500)). That isn't done
here because it reaches far beyond these 25: about 240,000 codes have their `PT` on a CUI that
neither pipeline claims.

### Anatomy

The restriction does something different in anatomy: it adds links. Anatomy passes every concord
through `remove_overused_xrefs()`, which drops a code paired with two CUIs, so while every term type
counted, a code with synonyms on a second anatomy CUI joined nothing. Now it is paired only with its
`PT` CUI, survives the filter, and joins that CUI's clique.

- **72 codes gain a link**, each to the CUI holding its `PT`:
  [`SNOMEDCT:52268002`](http://snomed.info/id/52268002) "Structure of free surface of gingiva" had
  been dropped for a synonym filed under a coronal suture. They are in
  [`anatomy_multi_cui.tsv`](anatomy_multi_cui.tsv), with the CUIs they are no longer paired with.
- **3 codes lose their link**, because their `PT` is on a CUI anatomy doesn't claim.

**No two concepts merge.** A SNOMED CT code reaches anatomy only through the UMLS concord, so a code
paired with one CUI can only be added to that CUI's clique, not join it to another. UBERON has
SNOMED CT xrefs too, but they are written with the prefix `SCTID`, which matches nothing.
[#1135](https://github.com/NCATSTranslator/Babel/pull/1135) renames them to `SNOMEDCT`; once it
lands, a code named by both UBERON and UMLS joins their cliques, so check these 72 codes in its
replay.

[`scripts/anatomy_snomed_codes.py`](scripts/anatomy_snomed_codes.py) makes the list and counts
([`anatomy_snomed_codes.txt`](anatomy_snomed_codes.txt)). It selects anatomy's CUIs by semantic type
without the MeSH ownership file, so a few CUIs may be missed.

## What it doesn't fix

- MONDO's own SNOMED CT mappings are a separate concord (`MONDO`), and are unaffected. A wrong
  merge they cause stays.
- Wrong merges from a CUI's other sources (MedDRA, NCIt, OMIM) are unaffected.
