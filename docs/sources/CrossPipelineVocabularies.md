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

A prefix is on this list when it appears in more than one `*_ids` list in `config.yaml`. To
regenerate the list after a change:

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
split is disjoint by construction.

### NCIT

Anatomy takes the subtrees under
[`NCIT:C12219`](http://purl.obolibrary.org/obo/NCIT_C12219) "Anatomic Structure, System, or
Substance", [`NCIT:C12508`](http://purl.obolibrary.org/obo/NCIT_C12508) "Cell" and
[`NCIT:C34070`](http://purl.obolibrary.org/obo/NCIT_C34070) "Cell Part"
(`anatomy.NCIT_ANATOMY_ROOTS`), minus the branches in `anatomy.NCIT_ANATOMY_EXCLUDED_BRANCHES`:
genomic coordinates, chromosome structures, macromolecular structures and procedure sites. It also
takes the plant structures under [`NCIT:C79611`](http://purl.obolibrary.org/obo/NCIT_C79611) "Plant
Part", chosen by annotation ([`PO/README.md`](PO/README.md#which-ncit-terms-are-plant-anatomy)).
Disease takes [`NCIT:C2991`](http://purl.obolibrary.org/obo/NCIT_C2991) "Disease or Disorder" and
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
duplicates are [#1126](https://github.com/NCATSTranslator/Babel/issues/1126). One pair is blocked by
hand: UMLS puts [`NCIT:C79671`](http://purl.obolibrary.org/obo/NCIT_C79671) "Silk", which is corn
silk, on the silk protein's CUI, so `protein.PROTEIN_UMLS_NCIT_BAD_MAPPINGS` leaves it to anatomy
([#1558](https://github.com/NCATSTranslator/Babel/issues/1558)).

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
   ([#1109](https://github.com/NCATSTranslator/Babel/issues/1109)). There are two filters:
   - `acceptable_identifiers` limits one concord's partners for a prefix to this pipeline's ids
     (disease's UMLS concord, above).
   - `umls.read_cuis_owned_elsewhere()` and `skip_pairs_owned_elsewhere()` drop any pair that
     names a UMLS CUI, or a MeSH record with an NCBI Taxon registry number, that the ownership
     file gives to another pipeline, whichever concord it came from. Only the compendium builds
     of the pipelines in `config.yaml: umls_mesh_owning_pipelines` apply it. Gene and process
     don't, so a new concord there that can name an owned CUI needs a filter of its own.

   `unique_prefixes` doesn't help here: it limits same-prefix identifiers within one clique, not
   across compendia.

4. **Relate across compendia with conflation, never with a shared identifier.** A gene and its
   protein, or a drug and its active ingredient, are different cliques in different compendia.
   [`docs/Conflation.md`](../Conflation.md) is how Babel links them.

5. **Let leftovers fall to `umls.txt`.** A CUI that no pipeline claims is written by
   `rule leftover_umls` as a clique of its own, so its label survives. That is a fallback
   for CUIs no pipeline claims, not a fix for one that two pipelines claim.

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
  in more than one clique. A shared vocabulary that leaks through concords shows up here first.
  To count its rows by prefix:

  ```bash
  tail -n +2 babel_outputs/reports/duckdb/duplicate_curies.tsv | cut -f1 | cut -d: -f1 \
    | sort | uniq -c | sort -rn
  ```

The ids-file checks don't see identifiers that arrive through concords alone, such as NCIT in
Protein. Only a finished build's compendia and `duplicate_curies.tsv` show those.

## Adding a pipeline to a shared vocabulary

Before giving a second pipeline an `ids/<PREFIX>` file, or giving a new pipeline UMLS or MeSH:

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
- Add the vocabulary to `VOCABULARY_REGISTRY`, and update the table above.
