# Per-source documentation

This folder holds documentation specific to an individual upstream data source — how Babel
downloads, parses, types, and routes that source's identifiers — as opposed to the
pipeline-wide documentation in the parent `docs/` folder.

## Layout

One directory per data source, usually named by the source's CURIE prefix (the same prefix used in
`src/prefixes.py` and in `babel_downloads/<PREFIX>/`). A source whose own name is spelled
differently from its prefix can use that name instead: `PubMed` (prefix `PMID`), `MeSH` (prefix
`MESH`) and `Orphanet` (prefix `ORDO`, named after an Orphanet ontology Babel does not read). A
source directory may contain multiple files when there is enough to say (ingestion, synonyms, known
issues, etc.).

`MeSH/` was `MESH/` until October 2026. On a case-insensitive filesystem (macOS by default),
pulling or switching branches does not rename a folder that already exists, so a checkout can keep
`MESH/` on disk while Git records `MeSH/`; `rumdl` then reports every link into it as missing
(`MD057`). Rename the folder on disk via a temporary name (`mv MESH tmp && mv tmp MeSH`), which
changes nothing in Git.

When you learn something non-obvious about how a source is ingested, add it here rather than
letting it accumulate in `AGENTS.md` — `AGENTS.md` should point here, not duplicate the detail.

## Sources documented so far

- **PubMed** ([PubMed/README.md](./PubMed/README.md)) — the Publication compendium is built from the
  [pubmed2db](https://github.com/TranslatorSRI/pubmed2db) NDJSON export pinned by
  `config.yaml: pubmed2db_version` (check for a newer export whenever you touch the PubMed code):
  the export layout and record contract Babel relies on, the per-shard record-count check, how
  titles become labels, how a DOI shared by several PMIDs is resolved, and why Babel keeps writing
  `PMC:` while the `PMC:` vs `PMCID:` question
  ([#1044](https://github.com/NCATSTranslator/Babel/issues/1044)) is open.
- **COMPLEXPORTAL** ([COMPLEXPORTAL/Ingestion.md](./COMPLEXPORTAL/Ingestion.md)) — the
  `MacromolecularComplex` source: which ComplexTAB columns Babel reads, downloading all species
  files, the manifest-as-download-sentinel pattern, and the per-output cross-species
  deduplication rules (labels, IDs, synonyms, taxa, descriptions).
- **EFO** ([EFO/README.md](./EFO/README.md)) — which EFO classes the disease/phenotype pipeline
  ingests: the roots it walks (MONDO's, for disease, since EFO deprecated its own), how a class
  under two roots is typed, and why disease classes are concorded through `exactMatch` only. Also
  ([EFO/measurement/README.md](./EFO/measurement/README.md)) why its measurement classes are typed
  `biolink:ClinicalFinding`, with examples, and which cliques that leaves `PhenotypicFeature`; and
  ([EFO/label-matches/README.md](./EFO/label-matches/README.md)) how its unplaced disease classes
  are joined to existing cliques by label, and how often EFO's own xrefs agree.
- **CHEBI** ([CHEBI/README.md](./CHEBI/README.md)) — which files ChEBI is ingested from, why
  secondary IDs come from `secondary_ids.tsv` rather than the SDF, and why PubChem *substance* xrefs
  are deliberately left on the floor while compound xrefs are taken. Also
  ([CHEBI/sdf_tags/README.md](./CHEBI/sdf_tags/README.md)) the data-item tags Babel reads out of
  `ChEBI_complete.sdf`, the renames that silently emptied the secondary-ID and PubChem ingests in
  `babel-1.18`, the checks that now catch a rename, and how to re-audit a new SDF.
- **DOID** ([DOID/mappings.md](./DOID/mappings.md)) — why DOID's ICD xrefs are dropped where the
  concord is built: an ICD code names a whole disease family, so one code merged every subtype
  citing it (61 hereditary spastic paraplegia subtypes in a single clique), and *no* DOID→ICD row
  is an equivalence. Includes the measurement script, the full record of the 6,420 dropped rows,
  and the still-open question of DOID's remaining overused xref targets.
- **DRUGBANK** ([DRUGBANK/food-and-extracts/README.md](./DRUGBANK/food-and-extracts/README.md))
  — retyping DrugBank food-and-extract products (foods, pollens, danders) out of
  `biolink:ChemicalEntity`: foods become `biolink:Food` via their UNII's NCIt class, non-food
  allergens become `biolink:ComplexMolecularMixture`. The build-vs-build check that the retype
  became a vote without dropping anything is
  [DRUGBANK/food-and-extracts/clique-diff.md](./DRUGBANK/food-and-extracts/clique-diff.md).
- **EFO** ([EFO/pmid-xrefs/README.md](./EFO/pmid-xrefs/README.md)) — why EFO's xrefs to PMID, PMC
  and doi are dropped where the concord is built: EFO cites the paper a term was curated from as a
  plain `hasDbXref`, so 6,105 rows asserted that a measurement or phenotype *is* a publication.
  Includes the replay showing that no clique changes, which papers the rows cite, and EFO's
  other non-equivalence xref namespaces (UniProt, HMDB, ORCID, …) still left in.
- **EMAPA** ([EMAPA/README.md](./EMAPA/README.md)) — the Mouse Developmental Anatomy Ontology as
  an anatomy source: extracting identifiers from UberGraph via a `part_of` traversal, exporting
  xref concords, and how its terms are typed and routed into the anatomy compendia. The worked
  example for an OBO-from-UberGraph source, with an auto-generated source-impact report.
- **ENSEMBL** ([ENSEMBL/Download.md](./ENSEMBL/Download.md)) — how Ensembl gene and protein
  identifiers are downloaded from the new Ensembl platform's FTP site: which genomes are chosen
  (and which legacy ones are missed), why the GFF3 rather than the xref table is the ID list, how a
  failed run resumes, and why yeast protein IDs are not protein ids.
- **GARD** ([GARD/README.md](./GARD/README.md)) — the NCATS Genetic and Rare Diseases registry as
  a `biolink:Disease` source: a flat CSV of rare-disease terms (labels + pipe-separated synonyms,
  no cross-references), typed Disease and kept via `extra_prefixes=[GARD]` because GARD is not yet
  in the Biolink Model's `disease` `id_prefixes`. Its
  [clique diff](./GARD/clique-diff.md) is the worked example of an ingest that *joins* existing
  cliques instead of duplicating them — 16,214 identifiers for +258 cliques — and of a bug neither
  the impact report nor a main-vs-branch diff can see.
- **GO** ([GO/coverage/README.md](./GO/coverage/README.md)) — how many GO terms a build ingests
  (all current ones; the rest are obsolete), with a script that counts "labels minus ids" for any
  ontology read from UberGraph. The worked example in
  [`docs/IngestCoverage.md`](../IngestCoverage.md).
- **GTOPDB** ([GTOPDB/README.md](./GTOPDB/README.md)) — why GtoPdb ligand structures are read from
  GtoPdb's own `ligands.tsv` and not from UniChem, which began stripping their stereochemistry in
  2026 and put 5,728 ligands in the clique of the stereo-unspecified record; with the comparison
  script and its output for three builds.
- **HMDB** ([HMDB/README.md](./HMDB/README.md)) — what the metabolite fields Babel writes to
  TSV actually contain (empty values, tabs, line breaks), with the script that counts them.
- **HP** ([HP/README.md](./HP/README.md)) — the Human Phenotype Ontology as a disease/phenotype
  source: extracting identifiers from the [`HP:0000118`](http://purl.obolibrary.org/obo/HP_0000118)
  "Phenotypic abnormality" subtree, and tagging every ingested term with the taxon
  [`NCBITaxon:9606`](http://purl.obolibrary.org/obo/NCBITaxon_9606) "Homo sapiens". Also
  ([HP/pmid-xrefs/README.md](./HP/pmid-xrefs/README.md)) why HP's class-level citations (32 PMIDs on
  21 terms in hp.owl 2026-09-01) are dropped where its concord is built, with the replay showing
  they merged no clique.
- **MeSH** ([MeSH/Ingestion.md](./MeSH/Ingestion.md)) — how MeSH is partitioned across compendia
  by tree letter, how Supplementary Concept Records (SCRs) are typed and routed, the
  chemical/protein D-tree split, and which MeSH branches/SCR classes we deliberately skip.
- **MONDO** ([MONDO/README.md](./MONDO/README.md)) — which of MONDO's mappings the disease pipeline
  reads: `skos:exactMatch`/`closeMatch` only, plus the one deliberate `oboInOwl:hasDbXref`
  exception (`MONDO_GARD`) and why it is scoped to a single prefix. Includes an evidence table of
  all 39 `hasDbXref` namespaces MONDO carries, what each would cost to ingest, and which are worth
  revisiting.
- **MP** ([MP/README.md](./MP/README.md)) — the Mammalian Phenotype Ontology as a
  disease/phenotype source: extracting identifiers from UberGraph via a `subClassOf` walk from
  [`MP:0000001`](http://purl.obolibrary.org/obo/MP_0000001) "mammalian phenotype", typing every
  term as `biolink:PhenotypicFeature`, tagging each with the taxon
  [`NCBITaxon:40674`](http://purl.obolibrary.org/obo/NCBITaxon_40674) "Mammalia", exporting xref
  concords, and routing them into the disease compendia.
- **NCIT** ([NCIT/anatomy-exclusions/README.md](./NCIT/anatomy-exclusions/README.md)) — the
  NCIT branches the anatomy pipeline leaves out of `ids/NCIT` (genomic locations, chromosome
  structures, macromolecular structures, anatomic sites). Explains why the exclusion only applies
  to the ids file, so concord partners keep 1,144 of the 2,577 excluded CURIEs, and includes a
  replay that measures this over a finished build.
- **Orphanet** (prefix `ORDO`, written `ORDO:Orphanet_<n>`)
  ([Orphanet/README.md](./Orphanet/README.md)) — the rare-disease nomenclature pack from
  orphacode.org. Why Babel writes Orphanet as Biolink's `ORDO:Orphanet_<n>`, the spelling each
  source uses instead, and the one normalizer they all pass through; why its downloads live in
  `ORDO/`; which `Totalstatus` values are ingested and why the 1,544 inactive codes (obsolete,
  deprecated, non-rare) are left out, with Orphanet's definitions, the counting script and a list of
  every skipped code; and the layout checks that stop the build instead of writing empty labels.
- **PANTHER** ([PANTHER/README.md](./PANTHER/README.md)) — which PANTHER families,
  subfamilies and pathways Babel takes, why their releases are pinned, and how to compare a new
  family release before moving to it.
- **SO** ([SO/README.md](./SO/README.md)) — why the Sequence Ontology is *not* ingested: the
  Biolink Model uses SO terms to define its own classes and predicates, and the other ~2,400 terms
  are finer types, properties and lab artefacts that would join nothing. Includes the script that
  buckets every SO term against Biolink's mappings, and what would change the decision.
- **UMLS** ([UMLS/Leftover.md](./UMLS/Leftover.md)) — the "leftover UMLS" compendium: how
  unclaimed UMLS concepts are swept up and typed, the manual STY→Biolink override tables and the
  drift test that keeps them honest, and the coverage report under `reports/umls/`.
  [UMLS/CuiFollowsMesh.md](./UMLS/CuiFollowsMesh.md) — how a CUI is assigned to the pipeline that
  claims its MeSH descriptor when its semantic type says otherwise, the replay that measures the
  rule against a published build, and the duplicate-clique-leader control behind it.
  [UMLS/UmlsUnii.md](./UMLS/UmlsUnii.md) — the CUI-to-UNII concord from SPL substance codes and
  NCIt, its one-to-one guard, and the replay that measures the merges it causes.
  [UMLS/meddra-follows-cui/](./UMLS/meddra-follows-cui/README.md) — why a MedDRA code follows its
  CUI into whichever clique the CUI ends up in, and what that adds to a build.
  [UMLS/unclaimed-finding-cuis/](./UMLS/unclaimed-finding-cuis/README.md) — the `T033`/`T034` CUIs
  the disease pipeline doesn't claim that UMLS ties to an HP term, and how many of those links the
  next build loses.
  [UMLS/cuis-without-usable-atom/](./UMLS/cuis-without-usable-atom/README.md) — the CUIs whose
  English atoms are all suppressed, which no `ids/UMLS` includes because they have no name, and how
  many unnamed cliques they made in 2026jul22.
  [UMLS/ProteinChemicalDuplicates.md](./UMLS/ProteinChemicalDuplicates.md) — why 542 UMLS CUIs and
  17,631 MeSH descriptors are in both Protein and a chemical compendium in 2026jul22
  ([#308](https://github.com/NCATSTranslator/Babel/issues/308),
  [#513](https://github.com/NCATSTranslator/Babel/issues/513)), the last build before a CUI followed
  its MeSH descriptor, and which of them that rule should leave. Includes the tracer that says how
  each duplicated identifier reached each compendium, and the script behind the prediction.
- **UMLS / GO** ([UMLS/GO.md](./UMLS/GO.md)) — a summary of how UMLS's GO atoms reach the process
  and anatomy compendia (or are rejected), how duplicates are handled, and which atoms become UMLS
  synonyms, with the rejected alternatives and a replay script that measures each against a
  finished build.
- **PUBCHEM.COMPOUND** ([PUBCHEM.COMPOUND/README.md](./PUBCHEM.COMPOUND/README.md)) — how the
  PubChem CID that leads a clique is chosen when the clique holds several, why a tie goes to the
  lowest CID, and the script that checks a build's leaders don't depend on member order.
- **UniChem** ([UniChem/README.md](./UniChem/README.md)) — the structure mapping most chemical
  InChIKeys come from: what Babel reads from its dumps, how UniChem derives structures (RDKit,
  current and obsolete assignments), and how to check a source's structures when they look wrong.
  Also why PubChem's and GtoPdb's structures are not read from it: a 2026 UniChem change left its
  key different from PubChem's own for 2.47 million CIDs (about 800 before), which split sirolimus
  from its PubChem CID. With the comparison script and its output for three builds.
- **VO** ([VO/README.md](./VO/README.md)) — why the Vaccine Ontology is *not* ingested: only about
  1,000 of its ~14,000 terms join existing cliques. Most of the rest are obsolete RxNorm and OHDSI
  RxNorm Extension formulations, or pathogen genes and proteins with no identifiers, and VO is not
  in the Biolink Model. Includes a sampled check of whether the would-be singletons are clique
  misses or new concepts, the scripts behind every count, and what would change the decision.
- **NCBIGene** ([NCBIGene/quoting/README.md](./NCBIGene/quoting/README.md)) — an investigation into
  how the two free-text synonym columns (`Synonyms`/`otheraliases`, `Other_designations`/
  `otherdesignations`) in `gene_info.gz` are quoted, prompted by issue
  [#744](https://github.com/NCATSTranslator/Babel/issues/744)'s `''…''` fragments and the discovery
  that a trailing `''` is legitimate "double-prime" gene nomenclature.

## Cross-cutting patterns

- **Download patterns** ([DownloadPatterns.md](./DownloadPatterns.md)) — HTTP directory listing
  vs FTP for file discovery, and when to use each approach.
- **Vocabularies that span pipelines**
  ([CrossPipelineVocabularies.md](./CrossPipelineVocabularies.md)) — UMLS, MeSH, GO, NCIT, OMIM
  and ENSEMBL, which several pipelines claim: how each is split so that every identifier lands in
  one compendium, the mechanisms for keeping a shared vocabulary disjoint, the checks that catch a
  leak, and a checklist for changing a split.

See the data handlers in `src/datahandlers/` and the compendium builders in
`src/createcompendia/` for the code behind each source.
