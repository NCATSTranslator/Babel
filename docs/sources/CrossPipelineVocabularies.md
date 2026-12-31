# Vocabularies that span pipelines

Most prefixes belong to one pipeline: every `UBERON` identifier is anatomy's, every `CHEBI` one is
chemicals'. A few vocabularies name things of several kinds, so more than one pipeline writes an
`ids/<PREFIX>` file for them. This page covers how Babel keeps each of their identifiers in exactly
one compendium, and what to check when you change how one is split. Each source's own page has
the detail; this one collects what they have in common.

The invariant is the one in the root `AGENTS.md`: two compendia must never share an identifier.
NodeNorm answers one CURIE with one clique, so an identifier in two compendia gets whichever loaded
last ([#276](https://github.com/NCATSTranslator/Babel/issues/276)), and a clique leader in two
fails the build ("Build controls" in [`docs/Architecture.md`](../Architecture.md#build-controls)).

## Which vocabularies, and how each is split

A prefix is on this list when it appears in more than one `*_ids` list in `config.yaml`. A unit
test (`tests/test_shared_prefixes.py`) fails if that set and this table disagree, prefixes or
pipelines, so a prefix can't become shared without a row here. To regenerate the list after a
change:

```bash
uv run python -c "
import yaml, collections
by = collections.defaultdict(list)
for key, prefixes in yaml.safe_load(open('config.yaml')).items():
    if key.endswith('_ids') and isinstance(prefixes, list):
        for prefix in prefixes: by[prefix].append(key.removesuffix('_ids'))
for prefix, pipelines in by.items():
    if len(pipelines) > 1: print(prefix, pipelines)"
```

| Prefix    | Pipelines                                                  | Split by                                                                 | Details                                                                                  |
|-----------|------------------------------------------------------------|--------------------------------------------------------------------------|------------------------------------------------------------------------------------------|
| `UMLS`    | anatomy, chemical, disease, gene, process, protein, taxon  | Semantic type, then the CUI's MeSH descriptor; leftovers to `umls.txt`   | [`UMLS/CuiFollowsMesh.md`](UMLS/CuiFollowsMesh.md), [`UMLS/Leftover.md`](UMLS/Leftover.md) |
| `MESH`    | anatomy, chemical, disease, protein, taxon                 | Tree number; any record with an NCBI Taxon registry number goes to taxon | [`MeSH/Ingestion.md`](MeSH/Ingestion.md#how-mesh-is-split-across-compendia)              |
| `GO`      | anatomy, process                                           | GO aspect (root term)                                                    | below                                                                                    |
| `NCIT`    | anatomy, disease                                           | Root term, with excluded branches                                        | below                                                                                    |
| `OMIM`    | disease, gene                                              | `mim2gene.txt` entry type                                                | below                                                                                    |
| `ENSEMBL` | gene, protein                                              | Gene vs protein stable ID                                                | below                                                                                    |

`tests/pipeline/conftest.py`'s `VOCABULARY_REGISTRY` lists the vocabularies the partitioning test
checks (see "Checks" below). ENSEMBL isn't in it, so its split is tested only on fixture rows
(`tests/createcompendia/test_protein.py`), not on real Ensembl data
([#1248](https://github.com/NCATSTranslator/Babel/issues/1248)).

### GO

Anatomy takes [`GO:0005575`](http://purl.obolibrary.org/obo/GO_0005575) "cellular_component"
(`anatomy.ANATOMY_OBO_SOURCES`). Process takes
[`GO:0008150`](http://purl.obolibrary.org/obo/GO_0008150) "biological_process" and
[`GO:0003674`](http://purl.obolibrary.org/obo/GO_0003674) "molecular_function", with
[`GO:0007165`](http://purl.obolibrary.org/obo/GO_0007165) "signal transduction" typed as a
pathway (`processactivitypathway.write_go_ids()`). GO's three aspects don't share terms, so the
split is disjoint by construction, though no code checks it outside the partitioning test.
[`UMLS/GO.md`](UMLS/GO.md) covers how UMLS CUIs are mapped to each side.

### NCIT

Anatomy takes the subtrees under
[`NCIT:C12219`](http://purl.obolibrary.org/obo/NCIT_C12219) "Anatomic Structure, System, or
Substance", [`NCIT:C12508`](http://purl.obolibrary.org/obo/NCIT_C12508) "Cell" and
[`NCIT:C34070`](http://purl.obolibrary.org/obo/NCIT_C34070) "Cell Part"
(`anatomy.NCIT_ANATOMY_ROOTS`), minus the branches in `anatomy.NCIT_ANATOMY_EXCLUDED_BRANCHES`:
genomic coordinates, chromosome structures, macromolecular structures and procedure sites. Disease
takes [`NCIT:C2991`](http://purl.obolibrary.org/obo/NCIT_C2991) "Disease or Disorder" and
[`NCIT:C3367`](http://purl.obolibrary.org/obo/NCIT_C3367) "Finding"
(`diseasephenotype.write_ncit_ids()`). NCIt allows several parents, so these subtrees aren't
disjoint by construction. The partitioning test is what shows they don't overlap.

The exclusion only shapes anatomy's `ids/NCIT`, which is the third mechanism below in miniature. An
excluded term that anatomy's UMLS concord pairs with a kept CUI still joins that CUI's clique. In
2026jul22 that kept 1,144 of the 2,577 excluded terms, mostly chromosome bands that UMLS types
"Cell Component" ([`NCIT/anatomy-exclusions/`](NCIT/anatomy-exclusions/README.md)). No other
pipeline's ids file claims them, so the partitioning test passes; only a concord could also put
one in a second compendium (Protein's, below). They are still in anatomy, though, so don't read
the exclusion list as a list of what anatomy leaves out.

Protein writes no `ids/NCIT` but concords NCIT twice (`NCIT_UMLS` and `NCIT_UniProtKB`), so an
NCIT identifier can reach Protein through a concord alone. Nothing filters those pairs against
anatomy's or disease's `ids/NCIT`, and anatomy's UMLS concord isn't filtered either; the resulting
duplicates are [#1126](https://github.com/NCATSTranslator/Babel/issues/1126).

### OMIM

Both pipelines read `mim2gene.txt`'s entry-type column. Gene takes `gene`
(`gene.write_omim_ids()`). Disease takes any type containing `phenotype`, which in the
2026-10-19 file means `phenotype` and `predominantly phenotypes`
(`diseasephenotype.write_omim_ids()`). Neither takes `moved/removed`. Retabulate the column when
OMIM adds a type: `gene/phenotype`, if it appeared, would go to disease.

```bash
grep -v '^#' babel_downloads/OMIM/mim2gene.txt | cut -f2 | sort | uniq -c
```

UMLS links disease CUIs to gene OMIM entries, so disease's UMLS concord accepts an OMIM (or NCIT)
partner only if disease's own `ids/OMIM` (or `ids/NCIT`) lists it: the `acceptable_identifiers`
argument to `umls.build_sets()` in `diseasephenotype.build_disease_umls_relationships()`.

### ENSEMBL

Gene takes every gene stable ID in a genebuild's GFF3 (`ENSG…` in human) and protein takes every
translation stable ID (`ENSP…`). Ensembl's yeast annotation reuses one systematic name as gene and
protein ID, so `protein.write_ensembl_protein_ids()` skips a protein ID that is also a gene ID and
leaves it to gene. Its docstring explains why gene wins.

## How to keep a shared vocabulary disjoint

In rough order of preference:

1. **Split at the ids file, on something the source itself states**: a tree number, a root term, a
   type column, an ID pattern. Then the split is a property of the source, and it can be checked by
   reading the ids files alone. The writers for one vocabulary live in different pipeline modules,
   so the split is safest declared once, for all of them. MeSH's is:
   `src/datahandlers/mesh/tree_numbers.py` lists every pipeline's trees, and a tree one pipeline
   owns inside another's (protein's subtrees of the chemicals D range) is excluded from the other
   automatically
   ([`MeSH/Ingestion.md`](MeSH/Ingestion.md#a-tree-inside-another-pipelines-tree-is-ceded-automatically)).
   Other vocabularies' writers still declare their halves separately, so change them together.

2. **When two signals disagree, decide once, for every pipeline.** UMLS semantic types and MeSH
   trees can put one concept in two pipelines. `rule umls_mesh_ownership` resolves that once, in
   `intermediate/umls/mesh_ownership.tsv`, which every MeSH-owning pipeline reads. A rule each
   pipeline applies on its own loses identifiers: a pipeline drops what another claims, but no
   pipeline is sure to add it. That was the second of three failed drafts recorded in
   [`UMLS/CuiFollowsMesh.md`](UMLS/CuiFollowsMesh.md#the-rule). The same file gives taxon every
   MeSH record with an NCBI Taxon registry number, so a rule about one vocabulary can settle
   another's ownership too.

3. **Filter the concords as well as the ids files.** Leaving an identifier out of an `ids` file
   doesn't keep it out of that pipeline's compendium: a concord alone can put a CURIE there
   ([#1109](https://github.com/NCATSTranslator/Babel/issues/1109)). There are three filters to
   copy:
   - `acceptable_identifiers` limits one concord's partners for a prefix to this pipeline's ids
     (disease's UMLS concord, above).
   - A `concord_pair_filter` passed to `glom_from_files()` can drop a pair unless both CURIEs are
     already in the clique state. Process applies one to its whole UMLS concord
     (`processactivitypathway.py`), and anatomy to its UMLS-GO pairs (`anatomy.py`). It is what
     keeps a GO term from the other pipeline's branch, or an obsolete one, out of each.
   - `umls.read_cuis_owned_elsewhere()` and `skip_pairs_owned_elsewhere()` drop any pair that
     names a UMLS CUI, or a MeSH record with an NCBI Taxon registry number, that the ownership
     file gives to another pipeline, whichever concord it came from. Only the compendium builds
     of the pipelines in `config.yaml: umls_mesh_owning_pipelines` apply it. Gene and process
     don't, so a new concord there that can name an owned CUI needs a filter of its own.

   `unique_prefixes` doesn't help here: it limits same-prefix identifiers within one clique, not
   across compendia.

   These identifiers still reach a second pipeline through a concord alone, with no filter yet
   ([#1126](https://github.com/NCATSTranslator/Babel/issues/1126) for the first three,
   [#1534](https://github.com/NCATSTranslator/Babel/issues/1534) for MeSH D27,
   [#308](https://github.com/NCATSTranslator/Babel/issues/308) for the rest of MeSH and
   [#1287](https://github.com/NCATSTranslator/Babel/issues/1287) for UMLS; all are tracked under
   [#276](https://github.com/NCATSTranslator/Babel/issues/276)):
   - **`SNOMEDCT`** has no ids file anywhere. It comes from anatomy's UMLS concord and HP's xrefs in
     disease.
   - **`NCIT`** reaches Protein through `NCIT_UMLS` and `NCIT_UniProtKB`, and anatomy through its
     UMLS concord (above).
   - **`OMIM`** phenotype entries, which disease claims, reach gene through its `medgen` concord:
     NCBI's `mim2gene_medgen` calls them genes and `mim2gene.txt` doesn't
     ([#110](https://github.com/NCATSTranslator/Babel/issues/110)).
   - **`MESH`** descriptors only in tree D27 (role descriptors such as "Protein Kinase
     Inhibitors") are in no `ids/MESH`, since no pipeline claims D27. Chemicals' Wikipedia and
     PubChem MeSH concords and protein's UMLS concord both reach some of them.
   - **`MESH`** records that protein claims reach chemicals through concords that name them
     directly: mostly PubChem's MeSH links, and also Wikipedia and DrugCentral. The ownership file
     decides CUIs, so it doesn't touch these pairs.
   - **`UMLS`** CUIs that process or gene claim reach anatomy and disease through the UMLS xrefs
     of UBERON, CL, HP and MONDO. Protein's CUIs with no owner reach chemicals through DrugCentral
     ([#308](https://github.com/NCATSTranslator/Babel/issues/308)).

4. **Relate across compendia with conflation, never with a shared identifier.** A gene and its
   protein, or a drug and its active ingredient, are different cliques in different compendia.
   [`docs/Conflation.md`](../Conflation.md) is how Babel links them.

5. **Let leftovers fall to `umls.txt`.** A CUI that no pipeline claims is written by
   `rule leftover_umls` as a clique of its own, so its label survives. That is a fallback
   for CUIs no pipeline claims, not a fix for one that two pipelines claim.

## Finding out how an identifier was duplicated

`reports/duckdb/duplicate_curies.tsv` says that an identifier is in two compendia, not how it got
there. Apart from ChEBI's secondary IDs, which are added as a compendium is written, an identifier
gets into one by being in one of the pipeline's ids files or concords, and a build's
`Identifier.parquet` and `Concord.parquet` hold both. Run this in the build's directory to group one
prefix's duplicates by the files that carry them:

```sql
WITH duplicated AS (
  SELECT DISTINCT curie FROM read_csv('reports/duckdb/duplicate_curies.tsv', delim = '\t', header = true)
  WHERE curie LIKE 'OMIM:%'
), named AS (
  SELECT curie, filename FROM 'duckdb/Identifier.parquet'
  UNION ALL SELECT subj, filename FROM 'duckdb/Concord.parquet'
  UNION ALL SELECT obj, filename FROM 'duckdb/Concord.parquet'
), routes AS (
  SELECT curie, list(DISTINCT regexp_extract(filename, '/intermediate/(.+)$', 1)) AS files
  FROM named SEMI JOIN duplicated USING (curie) GROUP BY curie
)
SELECT list_sort(files) AS files, count(*) AS curies, min(curie) AS example
FROM routes GROUP BY ALL ORDER BY curies DESC;
```

In 2026jul22, all 47 `OMIM` duplicates are in `disease/ids/OMIM` and `gene/concords/medgen`. A file
in the list may not be the cause, because the build can filter out a pair that the concord holds.
For UMLS and MeSH, `src/reports/duplicate_curie_routes.py` writes a fuller report on any two
compendia, with example pairs.

Then look at some of the identifiers and decide what is wrong, since each answer needs a different
fix. The UMLS and MeSH identifiers shared by Protein and the chemical compendia
([`UMLS/ProteinChemicalDuplicates.md`](UMLS/ProteinChemicalDuplicates.md)) have examples of all
three:

- **The pair is right and one pipeline's claim is wrong.** Protein claimed
  [`UMLS:C0000608`](https://uts.nlm.nih.gov/uts/umls/concept/C0000608) "Aminocaproic Acid" for its
  semantic type, and its concord correctly joined it to a MeSH record that chemicals claims. Move
  the claim (steps 1 and 2 above). Filtering the pair would leave two cliques for one concept.
- **The pair is wrong.** PubChem links
  [`MESH:D053244`](https://meshb.nlm.nih.gov/record/ui?ui=D053244) "Osteoprotegerin", a protein, to
  7-octadecynoic acid ([#1600](https://github.com/NCATSTranslator/Babel/issues/1600)). Drop the
  pair, with a rule if there is one or a bad-xref file if not ([`AGENTS.md`](AGENTS.md), "Bad-xref
  files").
- **The pair is right, and the pipelines disagree about what kind of thing it is.** Most of
  PubChem's other links to MeSH records that protein claims are peptides with their real structure.
  Filtering the concord would lose correct mappings, so one pipeline has to be chosen as the owner.

**An ownership rule settles only the vocabulary it names.** Applied to 2026jul22, the rule that a
CUI follows its MeSH descriptor is predicted to take the MeSH records shared by Protein and the
chemical compendia from 17,631 to 1,061, not to zero, because chemical concords name nearly all the
rest without going through a CUI. After adding a rule, run the query again for every prefix the
moved identifiers were joined to, not only for their own.

## Checks

- **`tests/pipeline/test_vocabulary_partitioning.py`** (`--pipeline`) builds every registered
  vocabulary's ids files and fails if an identifier is in two of them. Its `KNOWN_DUPLICATES`
  lists the UMLS and MeSH identifiers still accepted, under
  [#729](https://github.com/NCATSTranslator/Babel/issues/729) and
  [#730](https://github.com/NCATSTranslator/Babel/issues/730). Remove an entry once it's fixed. To
  check a new vocabulary, add its fixture to `conftest.py` and its prefix to `VOCABULARY_REGISTRY`.

- **`tests/pipeline/test_mesh.py`** checks MeSH's taxon rule over a real download, and that every
  tree the MeSH registry depends on is still populated.

- **`tests/datahandlers/test_mesh_tree_numbers.py`** checks the MeSH registry offline: no tree is
  owned twice, and chemicals excludes exactly what protein owns.

- **Duplicate clique leaders fail the build**, unless
  `input_data/known_duplicate_clique_leaders.tsv` lists the leader with the issue that accepts it.

- **Duplicate members are reported only.** `reports/duckdb/duplicate_curies.tsv` lists every CURIE
  in more than one clique. A shared vocabulary that leaks through concords shows up here first. To
  count its rows by prefix:

  ```bash
  tail -n +2 babel_outputs/reports/duckdb/duplicate_curies.tsv | cut -f1 | cut -d: -f1 \
    | sort | uniq -c | sort -rn
  ```

  Nothing fails on it, and it isn't archived with a release
  ([#1288](https://github.com/NCATSTranslator/Babel/issues/1288) proposes a ratchet). The 2026jul22
  build had 26,288 CURIEs in it. The fixes named below came after that build and haven't been
  measured on one yet ([#1158](https://github.com/NCATSTranslator/Babel/issues/1158)).

  | Prefix     | CURIEs | Largest pair of compendia                  | Since 2026jul22                                                                         |
  |------------|-------:|--------------------------------------------|-----------------------------------------------------------------------------------------|
  | `MESH`     | 17,808 | ChemicalEntity + Protein (9,814)           | CUIs follow their MeSH descriptor (#1124); cross-listed descriptors (#730, #1123), D27 (#1534) and protein's records that chemical concords name (#308) remain |
  | `ENSEMBL`  |  6,600 | Gene + Protein (6,600)                     | Protein skips yeast protein IDs that equal the gene ID                                  |
  | `DRUGBANK` |  1,145 | ChemicalEntity + Protein (678)             | They followed their CUIs (#1124); protein drugs remain (#308)                           |
  | `UMLS`     |    577 | Protein + SmallMolecule (268)              | #1124; the process and gene CUIs (#1287) and some with no owner (#308) remain                                         |
  | `NCIT`     |    100 | AnatomicalEntity + PhenotypicFeature (49)  | Open (#1126)                                                                            |
  | `OMIM`     |     47 | Disease + Gene (47)                        | Open (#1126)                                                                            |
  | `SNOMEDCT` |      6 | CellularComponent + PhenotypicFeature (4)  | Open (#1126)                                                                            |
  | `CHEBI`    |      5 | SmallMolecule, twice (4)                   | Not investigated                                                                        |

- **`tests/pipeline/test_compendia_duplicates.py`** (`--pipeline`) limits how many UMLS CUIs and
  MeSH records a finished build has in both Protein and a chemical compendium. To write one for
  another pair, set the limit to what the latest fix should leave, not to the last build's count:
  under the old count, the fix could stop working for most identifiers and the test would still
  pass. `UMLS/protein-chemical-duplicates/scripts/predict_remaining_duplicates.py` shows how to work
  that out before a build.

- **Identifiers that reach no compendium** are counted per pipeline and prefix in
  `reports/completeness_summary.tsv`. Nothing fails on it either
  ([#1289](https://github.com/NCATSTranslator/Babel/issues/1289)); see
  [`docs/IngestCoverage.md`](../IngestCoverage.md).

The ids-file checks don't see identifiers that arrive through concords alone, such as NCIT in
Protein. Only a finished build's compendia and `duplicate_curies.tsv` show those.

## Checklist for changing how a shared vocabulary is split

Work through these before a build, in this order. Each is cheaper than finding the problem in a
finished one.

1. **Check the ids files stay apart.** Run
   `uv run pytest tests/pipeline/test_vocabulary_partitioning.py --pipeline --no-cov -k <PREFIX>`.
2. **Check nothing falls between the pipelines.** An identifier one pipeline stops claiming has to
   be claimed by another, or be left out on purpose. For UMLS, leftover UMLS catches what nobody
   claims; no other prefix has that.
3. **Check every concord that names the prefix**, in every pipeline, not only the one you changed.
   Count the pairs whose identifier is in another pipeline's ids file, or in none
   (`cut -f1,3 <concord> | tr '\t' '\n' | grep '^<PREFIX>:' | sort -u`, compared with each ids
   file). A pair like that needs one of the filters in "How to keep a shared vocabulary disjoint".
4. **Check the Biolink class of every clique the identifier can join.** A clique takes one type,
   and `write_compendium()` drops a member whose prefix that class doesn't register. Process CUIs
   that joined a GO term typed `biolink:Pathway` were dropped this way until
   `process_extra_prefixes_by_biolink_class` allowed them
   ([#1285](https://github.com/NCATSTranslator/Babel/issues/1285)), and DOID and OMIM identifiers in
   `biolink:PhenotypicFeature` cliques still are
   ([#1042](https://github.com/NCATSTranslator/Babel/issues/1042)). Look the prefixes up with
   `get_biolink_model_toolkit(version).get_element(<class>).id_prefixes`.
5. **After a build, read `reports/completeness_summary.tsv`** for identifiers in an ids file that
   reached no compendium, and count the prefix's rows in `reports/duckdb/duplicate_curies.tsv`.
6. **Measure before building** where a replay exists:
   `docs/sources/UMLS/cui-follows-mesh/scripts/replay_mesh_ownership.py` for MeSH and CUI ownership,
   `docs/sources/UMLS/GO/scripts/go_atoms_report.py` for UMLS-GO.

## Adding a pipeline to a shared vocabulary

Before giving a second pipeline an `ids/<PREFIX>` file, or giving a new pipeline UMLS or MeSH,
work through the checklist above, and:

- Decide what splits the identifiers, and write it in both writers' docstrings. For MeSH, give the
  new pipeline a section in `src/datahandlers/mesh/tree_numbers.py` instead, add its name to
  `config.yaml: umls_mesh_owning_pipelines`, and have its `write_mesh_ids()` call
  `mesh.write_pipeline_ids()`.
- If both pipelines can claim the same identifier, decide who owns it before any compendium is
  built: either split on a property the source states, or extend the ownership file. Don't let a
  pipeline decide ownership on its own by reading the others' ids files. That is the second
  failed draft in [`UMLS/CuiFollowsMesh.md`](UMLS/CuiFollowsMesh.md#the-rule), which
  `umls_mesh_ownership` replaced. The central rule can read any pipeline's ids file: it reads
  gene's and process's `ids/UMLS` so that their CUIs get no owner.
- Check every concord that can bring the prefix into the new pipeline, not only the one built from
  its ids file.
- Add the vocabulary to `VOCABULARY_REGISTRY` (`tests/pipeline/conftest.py`), with a fixture that
  calls each pipeline's `write_*_ids()`, and add its row to the table above.
  `tests/test_shared_prefixes.py` fails until it has both.
