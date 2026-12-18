# OMIM atoms in the UMLS concord

The disease pipeline's UMLS concord (`build_disease_umls_relationships()`, through
`umls.build_sets()`) pairs a CUI with every OMIM code that MRCONSO files under it as an `OMIM` atom.
`umls.OMIM_CONCORD_TTYS` restricts the atoms that count to OMIM's preferred term (`PT`). This page
says why, and what the restriction does to the cliques. No other pipeline concords OMIM atoms:
the gene pipeline reads them only to decide which CUIs are genes.

## Why only the preferred term

An `OMIM` atom carries the OMIM code whatever its term type, and UMLS files OMIM's other names under
whichever CUI they mean. Counting MRCONSO from UMLS 2026AA (English, unsuppressed atoms, as
`umls.check_mrconso_line()` keeps them), over the 10,301 OMIM codes in the disease pipeline's
`ids/OMIM`:

- every code has its `PT` on exactly one CUI;
- 994 codes also have atoms on other CUIs: entry terms (`ET`, 893 atoms), allelic-variant entry
  terms (`ETAL`, 575), acronyms (`ACR`, 488) and phenotype names (`PHENO`, 33; `PHENO_ET`, 15).

Taking every atom ties each of those codes to all its CUIs, and so merges the concepts:

- [`OMIM:240200`](http://purl.obolibrary.org/obo/OMIM_240200) "Hypoadrenocorticism, familial" has
  its `PT` on C1868690, and `ETAL` atoms "Adrenal aplasia" on C0266273 "Congenital absence of
  adrenal gland" and "Addison disease" on C0001403. That put
  [`HP:0011743`](http://purl.obolibrary.org/obo/HP_0011743) "Adrenal gland agenesis" in
  [`MONDO:0015129`](http://purl.obolibrary.org/obo/MONDO_0015129) "chronic primary adrenal
  insufficiency".
- [`OMIM:108800`](http://purl.obolibrary.org/obo/OMIM_108800) "Atrial septal defect 1", the secundum
  type, has an `ET` "Atrial septal defect, primum type" on C0344735, which put
  [`HP:0010445`](http://purl.obolibrary.org/obo/HP_0010445) "Primum atrial septal defect" in
  [`MONDO:0007172`](http://purl.obolibrary.org/obo/MONDO_0007172) "atrial septal defect 1".
- [`OMIM:146110`](http://purl.obolibrary.org/obo/OMIM_146110) "Hypogonadotropic hypogonadism 7 with
  or without anosmia" has an `ETAL` atom on C3489396 "Hypogonadism, Isolated Hypogonadotropic",
  which put the whole condition in the clique of one of its genetic forms.

These three are the joins
[`../../HP/umls-term-types/README.md`](../../HP/umls-term-types/README.md) lists as coming through
OMIM entry terms. This is the same choice Babel makes for MeSH (`MESH_CONCORD_TTYS`), HP
(`HPO_CONCORD_TTYS`), SNOMED CT ([`../snomed-term-types/README.md`](../snomed-term-types/README.md))
and GO in the process pipeline (`GO_PREFERRED_TTYS`, [`../GO.md`](../GO.md)). Keeping `ET` or
`ETAL` was not measured, since the atoms behind these merges are `ET` and `ETAL` ones.

## Measurement

[`scripts/replay_omim_term_types.py`](scripts/replay_omim_term_types.py) regenerates the disease
UMLS concord twice from MRCONSO, once taking every OMIM term type and once with
`OMIM_CONCORD_TTYS`, with every other source on its default term types, gloms each with the
pipeline's other concords in `config.yaml`'s order, and diffs the two. Its output is
[`replay_omim_term_types.txt`](replay_omim_term_types.txt), with every split clique in
[`splits.csv`](splits.csv) and every newly formed one in [`merges.csv`](merges.csv).

It reads the inputs the HP replay does, which
[`../../HP/umls-term-types/scripts/assemble_inputs.py`](../../HP/umls-term-types/scripts/assemble_inputs.py)
builds to look like the next build's, with MRCONSO from UMLS 2026AA:

```bash
uv run python docs/sources/HP/umls-term-types/scripts/assemble_inputs.py data/hp-replay/intermediate/disease
uv run python docs/sources/UMLS/omim-term-types/scripts/replay_omim_term_types.py \
    --intermediate data/hp-replay/intermediate/disease --mrconso babel_downloads/UMLS/MRCONSO.RRF \
    --labels babel_downloads/MONDO/labels babel_downloads/HP/labels babel_downloads/UMLS/labels \
    > docs/sources/UMLS/omim-term-types/replay_omim_term_types.txt
```

### Results

- **560 cliques split**, into 1,379 pieces. Of the 819 pieces separated from the larger part:
  - 441 are a single UMLS CUI and 311 a CUI with its other codes, nearly all a subtype, an allelic
    variant, a susceptibility locus or a chromosome region separated from the disease it was filed
    under: "Glycogen Storage Disease IIID" from glycogen storage disease III, "Acetylation, fast"
    from "acetylation, slow", "Down syndrome critical region" from Down syndrome, "Polysplenia
    syndrome" (left isomerism) from right atrial isomerism;
  - 32 hold an HP term, a phenotype separated from a syndrome that has it as one feature:
    "Abdominal wall defect" from gastroschisis, "Facial asymmetry" from hemifacial hypertrophy,
    "Micropenis" from 5-alpha-reductase 2 deficiency;
  - 33 hold an OMIM code, usually a susceptibility or subtype entry ("Melanoma, cutaneous
    malignant, susceptibility to, 1" from cutaneous melanoma, "Tuberous sclerosis 1" from tuberous
    sclerosis);
  - 2 hold a MONDO term ("Cowden syndrome 1" from PTEN hamartoma tumor syndrome, "Pelvic organ
    prolapse, susceptibility to" from vaginal prolapse).
- **All three joins above come apart.**
- **25 cliques form that didn't before**, mostly an HP term or CUI meeting its MONDO twin once a
  unique-prefix conflict lifts: "Gastroschisis", "Glioblastoma multiforme", "Hemifacial
  hypertrophy", "Arylsulfatase A deficiency" with metachromatic leukodystrophy, and
  `HP:0010445` "Primum atrial septal defect" with
  [`MONDO:0015275`](http://purl.obolibrary.org/obo/MONDO_0015275) "partial atrioventricular canal",
  its right home. Three follow older wrong mappings, which the restriction exposes but doesn't
  cause:
  - C1449843 "Pseudohypoaldosteronism, Type I, Autosomal Recessive" joins
    [`MONDO:0008329`](http://purl.obolibrary.org/obo/MONDO_0008329) "autosomal dominant
    pseudohypoaldosteronism type 1", through
    [`DOID:0060855`](http://purl.obolibrary.org/obo/DOID_0060855)'s UMLS xref;
  - [`HP:0001645`](http://purl.obolibrary.org/obo/HP_0001645) "Sudden cardiac death" joins
    [`MONDO:0014974`](http://purl.obolibrary.org/obo/MONDO_0014974) "sudden cardiac failure,
    alcohol-induced", through [`EFO:0004278`](http://www.ebi.ac.uk/efo/EFO_0004278) "sudden
    cardiac arrest"'s xref to OMIM:617223
    ([#1487](https://github.com/NCATSTranslator/Babel/issues/1487));
  - [`HP:0009914`](http://purl.obolibrary.org/obo/HP_0009914) "Cyclopia" joins
    [`MONDO:0009349`](http://purl.obolibrary.org/obo/MONDO_0009349) "holoprosencephaly 1", through
    MONDO's xref to C0266667 "Cyclopia".
- **18 OMIM codes lose their UMLS link**: their `PT` is on a CUI the disease pipeline doesn't
  claim, and only another atom was on one it does.

The cost is a few names UMLS gave a CUI of their own that are near-synonyms of the disease, which
now become single-identifier cliques: "Wittwer syndrome" from Wolf-Hirschhorn syndrome,
"Humeroradial multiple synostosis syndrome" from autosomal recessive humeroradial synostosis.

[`../../HP/umls-term-types/scripts/trace_concord_paths.py`](../../HP/umls-term-types/scripts/trace_concord_paths.py)
prints the concord rows behind any join over the same inputs.
