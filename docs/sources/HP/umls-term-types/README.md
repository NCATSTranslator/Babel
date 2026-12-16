# HPO atoms in the UMLS concord

The disease pipeline's UMLS concord (`build_disease_umls_relationships()`, through
`umls.build_sets()`) pairs a CUI with every HP term MRCONSO files under it as an HPO atom. Since HP
2026-09-01 dropped its own UMLS and SNOMED CT xrefs
([#1203](https://github.com/NCATSTranslator/Babel/issues/1203)), these atoms are nearly Babel's only
link between an HP term and a UMLS concept, and through the CUI to MONDO and the other disease
vocabularies.

`umls.HPO_CONCORD_TTYS` restricts the atoms that count to HP's preferred term (`PT`). This page
says why, and what the restriction does to the cliques.

## Why only the preferred term

An HPO atom carries the HP term's code whatever its term type, and UMLS files HP's synonyms (`SY`)
and entry terms (`ET`) under whichever CUI they mean. In UMLS 2026AA every HP term has exactly one
`PT` atom, but 1,337 HP terms also have `SY` or `ET` atoms on other CUIs (1,454 `ET`, 458 `SY`).
Taking every atom ties each of those terms to two or more CUIs, and so merges the concepts:

- [`HP:0001250`](http://purl.obolibrary.org/obo/HP_0001250) "Seizure" has its `PT` on C0036572
  "Seizures" and an `ET` "Epilepsy" on C0014544, which put seizure in
  [`MONDO:0005027`](http://purl.obolibrary.org/obo/MONDO_0005027) "epilepsy".
- [`HP:0002099`](http://purl.obolibrary.org/obo/HP_0002099) "Asthma" has an `ET` "Reactive airway
  disease" on C3714497, one of the links behind
  [#1384](https://github.com/NCATSTranslator/Babel/issues/1384).
- [`HP:0100754`](http://purl.obolibrary.org/obo/HP_0100754) "Mania" has "Hypomania" on its own
  CUI, and [`HP:0001249`](http://purl.obolibrary.org/obo/HP_0001249) "Intellectual disability"
  has "Poor school performance".

This is the same choice Babel makes for MeSH (`MESH_CONCORD_TTYS`, the one main heading per entry)
and for GO in the process pipeline (`GO_PREFERRED_TTYS`, [`../../UMLS/GO.md`](../../UMLS/GO.md)).

Keeping `SY` as well was measured and rejected. With `PT` and `SY`, 928 cliques split rather than
1,203 (in an earlier run of the same replay without MP's bad xrefs), and the `SY`-only splits went
both ways. Some removed a merge ("IgE-mediated dairy allergy" from "Dairy allergy", "Urgency of
micturition" from "Overactive bladder"), and some lost a real synonym ("Emotionally unstable
personality disorder" from "Borderline personality disorder", "Swollen Lymph Node" from
"Lymphadenopathy").

## Measurement

[`scripts/replay_hpo_term_types.py`](scripts/replay_hpo_term_types.py) regenerates the disease UMLS
concord twice from MRCONSO, once taking every HPO term type and once with `HPO_CONCORD_TTYS`, gloms
each with the pipeline's other concords through `compute_cliques_for_impact_report()`, and diffs the
two. Only the UMLS concord differs between the runs. Its output is
[`replay_hpo_term_types.txt`](replay_hpo_term_types.txt), with every split clique in
[`splits.csv`](splits.csv) and every newly formed one in [`merges.csv`](merges.csv).

No finished build carries HP without its UMLS xrefs, so the inputs were assembled to look like the
next build's:

- MRCONSO from UMLS 2026AA;
- HP, MONDO, MONDO_close, MONDO_GARD and MP concords regenerated from UberGraph on 2026-12-16
  (HP 2026-12-09, with no UMLS or SNOMED xrefs);
- DOID, EFO and Manual concords, and every ids file, from the January 2026 build on
  `stars.renci.org`, the newest there.

So the counts are close to, not exactly, what the next build will show. The replay over a finished
build's `intermediate/disease` will give that build's own numbers.

### Results

- **1,200 cliques split**, into 2,803 pieces. Of the 1,603 pieces separated from the larger part:
  - 1,082 are a single UMLS CUI, usually an `ET` or `SY` concept narrower or broader than the HP
    term ("Hypomania", "Persistent Vegetative State" from "Coma", "Dilatation of aorta" from
    "Aortic aneurysm");
  - 308 are a CUI with its SNOMED CT, MedDRA, NCIt or MeSH codes;
  - 212 hold an HP term, nearly all a phenotype separated from a disease that has it as one feature:
    "Acral overgrowth" from acromegaly, "Reduced factor XI activity" from congenital factor XI
    deficiency, "Rootless teeth" from dentin dysplasia type I, "Seizure" from epilepsy.
- **56 cliques form that didn't before.** Most are an HP term joining its MONDO twin ("Sinusitis",
  "Erysipelas", "Congestive heart failure", "Periodontitis"): with its extra CUIs gone, the HP term
  no longer brings a second HP term into the clique, which `disease_unique_prefixes` had refused.
- **11 HP terms lose their UMLS link**: their `PT` is on a CUI the disease pipeline doesn't claim,
  and only an `SY` or `ET` atom was on one it does.

The cost is mostly HP's layperson synonyms. HP adds names such as "Missing all teeth" and "Pinched
bridge of nose" as `ET` atoms, and UMLS often gives each its own CUI, so those CUIs now become
single-identifier cliques beside the HP term rather than joining it. A few real synonyms go the same
way ("Mondini defect" from "Incomplete partition of the cochlea type II", "Broca Aphasia" from
"Expressive aphasia").

## Seizure needs two bad xrefs as well

Without the `ET` atom, `HP:0001250` and C0036572 "Seizures" would join
[`MONDO:0001386`](http://purl.obolibrary.org/obo/MONDO_0001386) "visual epilepsy" instead of
epilepsy, because both it and [`DOID:11832`](http://purl.obolibrary.org/obo/DOID_11832) "visual
epilepsy" map to [`MESH:D012640`](http://id.nlm.nih.gov/mesh/D012640) "Seizures" (MONDO in
UberGraph on 2026-12-16, DOID 2026-11-30), a code the UMLS concord puts on C0036572. Both mappings
are dropped, in `input_data/mondo_badxrefs.txt` and `input_data/doid_badxrefs.txt`
([#1445](https://github.com/NCATSTranslator/Babel/issues/1445)). The replay applies them on both
sides, so with them seizure is a clique of its own: `HP:0001250`, C0036572 and `MESH:D012640`.

## What it doesn't fix

- **Asthma and reactive airway disease stay merged.** The remaining link is MONDO's SNOMED mapping
  ([#1386](https://github.com/NCATSTranslator/Babel/issues/1386)).
- **HP's lost SNOMED CT links** ([#1203](https://github.com/NCATSTranslator/Babel/issues/1203))
  are unaffected: no `SY` or `ET` atom carried them.
