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
  disease" on C3714497, one of the links that merged the two
  ([#1384](https://github.com/NCATSTranslator/Babel/issues/1384)).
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

**These results are out of date, and should be redone before the counts are relied on.** They show
what kinds of clique split and form, but were measured over inputs that differ from what a build now
makes:

- the ids files are from before [#818](https://github.com/NCATSTranslator/Babel/pull/818), when the
  disease pipeline still claimed `T033` "Finding" and `T034` "Laboratory or Test Result" CUIs, so
  many of the splits are of CUIs it no longer claims;
- there was no `UMLS_followers` concord, which puts most of those CUIs back in their HP term's
  clique ([#1493](https://github.com/NCATSTranslator/Babel/issues/1493)), and no MeSH ownership
  file, so pairs naming a CUI another pipeline owns were counted;
- they predate the bad-xref rows of
  [#1385](https://github.com/NCATSTranslator/Babel/pull/1385),
  [#1461](https://github.com/NCATSTranslator/Babel/pull/1461) and
  [#1466](https://github.com/NCATSTranslator/Babel/pull/1466), and the MONDO mappings #1466 gave
  back.

The script now reads a `UMLS_followers` concord and a MeSH ownership file if there are any, so run
it over a disease build made with the current code (the command is in its docstring).

[`scripts/replay_hpo_term_types.py`](scripts/replay_hpo_term_types.py) regenerates the disease UMLS
concord twice from MRCONSO, once taking every HPO term type and once with `HPO_CONCORD_TTYS`, gloms
each with the pipeline's other concords through `compute_cliques_for_impact_report()`, and diffs the
two. Only the UMLS concord differs between the runs; both take only SNOMED CT's `PT` and `FN` atoms
(`SNOMEDCT_CONCORD_TTYS`). Concords and ids files go to `glom()` in `config.yaml`'s order, as in the
build, because that order decides which HP term a clique keeps when two compete. Its output is
[`replay_hpo_term_types.txt`](replay_hpo_term_types.txt), with every split clique in
[`splits.csv`](splits.csv) and every newly formed one in [`merges.csv`](merges.csv).

When this was measured, no finished build carried HP without its UMLS xrefs, so the inputs were
assembled to look like the next build's:

- MRCONSO from UMLS 2026AA;
- HP, MONDO, MONDO_close, MONDO_GARD and MP concords regenerated from UberGraph on 2026-12-17
  (HP and MONDO 2026-09-01; HP has no UMLS or SNOMED CT xrefs);
- DOID, EFO and Manual concords, and every ids file, from the
  [2025dec11 build](https://stars.renci.org/var/babel/2025dec11/intermediate/disease/), the newest
  on `stars.renci.org`, with the padding stripped from three EFO rows.

[`scripts/assemble_inputs.py`](scripts/assemble_inputs.py) builds that directory. It is kept to
show where these results came from, not for a new measurement.

### Results

- **1,209 cliques split**, into 2,832 pieces. Of the 1,623 pieces separated from the larger part:
  - 1,083 are a single UMLS CUI, usually an `ET` or `SY` concept narrower or broader than the HP
    term ("Hypomania", "Persistent Vegetative State" from "Coma", "Dilatation of aorta" from
    "Aortic aneurysm");
  - 322 are a CUI with its SNOMED CT, MedDRA, NCIt or MeSH codes;
  - 217 hold an HP term, nearly all a phenotype separated from a disease that has it as one feature:
    "Acral overgrowth" from acromegaly, "Reduced factor XI activity" from congenital factor XI
    deficiency, "Rootless teeth" from dentin dysplasia type I, "Seizure" from epilepsy.
- **61 cliques form that didn't before.** In 50 of them an HP term joins the clique that already
  holds its `PT` CUI. It had been kept out because another HP term's `ET` or `SY` atom was on one
  of the clique's CUIs, and `disease_unique_prefixes` allows one HP term per clique. In 27 of the
  50 the clique gives up that other HP term in exchange. Most of these joins are an HP term meeting
  its MONDO twin ("Sinusitis", "Erysipelas", "Congestive heart failure", "Neoplasm"), and most
  exchanges are improvements: sialorrhea takes "Excessive salivation" instead of "Drooling", and
  dyschezia takes "Painful defecation" instead of "Constipation". The other 11 join pieces that
  have no lone HP term.

The cost is mostly HP's layperson synonyms. HP adds names such as "Missing all teeth" and "Pinched
bridge of nose" as `ET` atoms, and UMLS often gives each its own CUI, so those CUIs now become
single-identifier cliques beside the HP term rather than joining it. A few real synonyms go the same
way ("Mondini defect" from "Incomplete partition of the cochlea type II", "Broca Aphasia" from
"Expressive aphasia").

### HP terms that lose their UMLS link

An HP term whose `PT` is on a CUI the disease pipeline doesn't claim, with only an `SY` or `ET` atom
on one it does, gets no row in the UMLS concord any more. With the ids files of a disease build made
on 2026-12-02, there are 151. `UMLS_followers` links 147 of them to their `PT` CUI instead, which is
the better link: "Drooling" was tied to C0037036 "Sialorrhea", and now goes with its own C0013132.
**4 lose their link:** "Irritability", "Euphoria", "Lewy bodies" and "Dysregulated negative
emotional state". [`lost_links.tsv`](lost_links.tsv) lists all 151, and
[`list_lost_links.py`](../../UMLS/snomed-term-types/scripts/list_lost_links.py) makes it. (The
replay's own count, 11, is from the older ids files.)

### Joins into cliques that were already wrong

Some joins follow a CUI or HP term into a clique that an older, wrong mapping had already
over-merged. The HP term goes where its `PT` CUI already was, so the error isn't new, but now an HP
term carries it too:

| Joins | Clique | Edge that was already there |
| --- | --- | --- |
| [`HP:0011743`](http://purl.obolibrary.org/obo/HP_0011743) "Adrenal gland agenesis" | [`MONDO:0015129`](http://purl.obolibrary.org/obo/MONDO_0015129) "chronic primary adrenal insufficiency" | UMLS files OMIM:240200 on C0266273 "Congenital absence of adrenal gland" as an `ETAL` atom |
| [`HP:0010445`](http://purl.obolibrary.org/obo/HP_0010445) "Primum atrial septal defect" | [`MONDO:0007172`](http://purl.obolibrary.org/obo/MONDO_0007172) "atrial septal defect 1" (secundum type) | UMLS files OMIM:108800 on C0344735 as an `ET` atom |
| C3489396 "Hypogonadism, Isolated Hypogonadotropic" | [`MONDO:0007794`](http://purl.obolibrary.org/obo/MONDO_0007794) "hypogonadotropic hypogonadism 7 with or without anosmia" | UMLS files OMIM:146110 on C3489396 as an `ETAL` atom |
| [`HP:0011565`](http://purl.obolibrary.org/obo/HP_0011565) "Common atrium" | [`MONDO:0020290`](http://purl.obolibrary.org/obo/MONDO_0020290) "familial atrioventricular septal defect" | HP and [`DOID:0050651`](http://purl.obolibrary.org/obo/DOID_0050651) "atrioventricular septal defect" both xref ICD10:Q21.2 ([#1205](https://github.com/NCATSTranslator/Babel/issues/1205)) |
| [`HP:0011793`](http://purl.obolibrary.org/obo/HP_0011793) "Neoplasm by anatomical site" | [`MONDO:0004992`](http://purl.obolibrary.org/obo/MONDO_0004992) "cancer" | MONDO exactMatches [`DOID:0050686`](http://purl.obolibrary.org/obo/DOID_0050686) "organ system cancer", which xrefs MESH:D009371 "Neoplasms by Site" (2026jul22 already has this join). Now cut by a row in `input_data/doid_badxrefs.txt` ([#1582](https://github.com/NCATSTranslator/Babel/issues/1582)), which these results predate |
| C0009398 "Color vision defect" | [`MONDO:0008610`](http://purl.obolibrary.org/obo/MONDO_0008610) "blue color blindness" | [`DOID:11661`](http://purl.obolibrary.org/obo/DOID_11661) "blue color blindness" xrefs MESH:D003117 "Color Vision Defects", as do five other DOID terms ([#1488](https://github.com/NCATSTranslator/Babel/issues/1488)) |
| C0011053 "Deafness" | [`MONDO:0044702`](http://purl.obolibrary.org/obo/MONDO_0044702) "X-linked external auditory canal atresia-dilated internal auditory canal-facial dysmorphism syndrome" | [`EFO:0001063`](http://www.ebi.ac.uk/efo/EFO_0001063) "deafness" xrefs OMIM:301018 "Deafness, X-linked 7" ([#1487](https://github.com/NCATSTranslator/Babel/issues/1487)) |

The first three come through OMIM entry-term atoms (`ET`, `ETAL`) in MRCONSO, the pattern that
`HPO_CONCORD_TTYS` and `SNOMEDCT_CONCORD_TTYS` remove for HP and SNOMED CT.
[#1545](https://github.com/NCATSTranslator/Babel/issues/1545) is to restrict OMIM's too. Taking `PT`
alone ([#1491](https://github.com/NCATSTranslator/Babel/pull/1491)) removes all three; also keeping
`ETAL` removes only the second. [`scripts/trace_concord_paths.py`](scripts/trace_concord_paths.py)
prints the chain of concord rows behind each join, over the inputs `assemble_inputs.py` builds.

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

- **HP's lost SNOMED CT links** ([#1203](https://github.com/NCATSTranslator/Babel/issues/1203))
  are unaffected: no `SY` or `ET` atom carried them.
