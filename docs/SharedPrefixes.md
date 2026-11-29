# Prefixes shared between pipelines

Two different compendia must never share an identifier. Most prefixes can't break that rule, because
one pipeline writes all of their identifiers. A few are written by several pipelines, each taking a
subset, and for those the rule holds only as long as the subsets stay apart. This page lists them,
says how each is split and what keeps the parts apart, and gives a checklist for changing one.

An identifier reaches a pipeline's compendia in two ways:

- **Through an ids file.** A rule writes `intermediate/<pipeline>/ids/<PREFIX>`, with a Biolink
  type per row. This is the pipeline *claiming* the identifier.
- **Through a concord alone.** `glom()` adds any CURIE a concord pair names, whether or not an ids
  file has it. Such a CURIE has no declared type, and it is written if the clique's Biolink class
  registers its prefix.

Both have to be kept apart: two ids files that overlap, and a concord in one pipeline that names an
identifier another pipeline claims.

## Prefixes in more than one ids list

These are the prefixes in more than one `*_ids` list in `config.yaml`. A unit test
(`tests/test_shared_prefixes.py`) fails if that set and this table disagree, so a prefix can't
become shared without a row here.

| Prefix | Pipelines | How each picks its subset | What keeps the subsets apart |
| --- | --- | --- | --- |
| `UMLS` | anatomy, chemicals, disease, gene, process, protein, taxon | UMLS semantic type, each pipeline's own list in its `write_umls_ids()` | The lists don't overlap, but a CUI can have several semantic types. `rule umls_mesh_ownership` then gives a CUI to the pipeline that claims its MeSH descriptor, for the five pipelines that write `ids/MESH`. Gene's and process's CUIs can't be given away. See [`sources/UMLS/CuiFollowsMesh.md`](sources/UMLS/CuiFollowsMesh.md). |
| `MESH` | anatomy, chemicals, disease, protein, taxon | MeSH tree number, each pipeline's own map passed to `mesh.write_ids()` | Chemicals excludes the subtrees protein takes, by hand. A record with an NCBI Taxon registry number goes to taxon only. A descriptor MeSH lists in two trees is in both pipelines. See [`sources/MeSH/Ingestion.md`](sources/MeSH/Ingestion.md#how-mesh-is-split-across-compendia). |
| `GO` | anatomy, process | UberGraph subclasses of a root: `cellular_component` for anatomy; `signal transduction`, `biological_process` and `molecular_function` for process | GO's three namespaces don't overlap. No code enforces it. See [`sources/UMLS/GO.md`](sources/UMLS/GO.md) for the UMLS mappings to each side. |
| `NCIT` | anatomy, disease | UberGraph subclasses of roots: three anatomy roots less an exclusion list, two disease roots | Nothing. NCIt is a polyhierarchy, so a term can sit under roots on both sides. |
| `OMIM` | disease, gene | The type column of `mim2gene.txt`: gene takes `gene`, disease takes any type containing `phenotype` | The two tests can't both be true of one row. |
| `ENSEMBL` | gene, protein | The gene stable ID or the protein stable ID of each BioMart row | The two kinds of ID differ, except in yeast, where protein skips a protein ID equal to its gene ID. |

There is no shared function that partitions any of these. Each pipeline writes its own ids file by
its own rule, and the parts stay apart because the rules were written to. The exceptions are the
two places where one decision is made for every pipeline: `umls.compute_mesh_owners()` for CUIs,
and the NCBI Taxon rule in `mesh.write_ids()`. Make a new cross-pipeline decision in one place like
those, not once per pipeline: a pipeline deciding for itself drops identifiers that no other
pipeline adds.

## Prefixes that arrive through concords

Some identifiers are claimed by no ids file, or by one pipeline's, and reach another pipeline
through a concord:

- **`SNOMEDCT`** has no ids file anywhere. It comes from the anatomy and disease UMLS concords.
- **`NCIT`** reaches protein through `NCIT_UMLS` and `NCIT_UniProtKB`, and anatomy through its UMLS
  concord, as well as through the two ids files above.
- **`OMIM`** gene entries, which gene claims, reach disease through MONDO's xrefs.
- **`UMLS`** CUIs that process or gene claim reach anatomy and disease through the UMLS xrefs of
  UBERON, CL, HP and MONDO.

The first three are [#1126](https://github.com/NCATSTranslator/Babel/issues/1126), the last is
[#1287](https://github.com/NCATSTranslator/Babel/issues/1287). The remedy is the same for each:
gate the concord on an ids file. Three gates exist to copy:

- `umls.build_sets(acceptable_identifiers=...)`, which disease uses to keep its UMLS concord's OMIM
  and NCIT targets to the ones in its own ids files.
- A `concord_pair_filter` that drops a pair unless both CURIEs are already in the clique state. The
  process pipeline applies it to its whole UMLS concord, and anatomy to UMLS-GO pairs. It is what
  keeps a GO term from the other pipeline's branch, or an obsolete one, out of each.
- `umls.read_cuis_owned_elsewhere()`, with which the five MeSH-owning pipelines skip any pair
  naming a CUI or MeSH record that the ownership file gives to another pipeline.

## What is checked

- **ids files.** `tests/pipeline/test_vocabulary_partitioning.py` asserts that no identifier is in
  two pipelines' ids files, for every vocabulary in `VOCABULARY_REGISTRY`
  (`tests/pipeline/conftest.py`). It is a `pipeline` test, so it needs the downloads and doesn't
  run in CI. `ENSEMBL` is not registered yet
  ([#1248](https://github.com/NCATSTranslator/Babel/issues/1248)). It can't see an identifier that
  arrives through a concord.
- **Clique leaders.** `rule assert_no_unexpected_duplicate_clique_leaders` fails the build for a
  CURIE that leads cliques in two compendia, unless `input_data/known_duplicate_clique_leaders.tsv`
  lists it with an issue. See [`Architecture.md`](Architecture.md#build-controls).
- **Clique members.** `reports/duckdb/duplicate_curies.tsv` lists every CURIE in more than one
  clique. Nothing fails on it and it isn't archived with a release
  ([#1288](https://github.com/NCATSTranslator/Babel/issues/1288) proposes a ratchet).

The 2026jul22 build had 26,288 CURIEs in that report. The fixes named below were made after it and
haven't been measured on a build yet
([#1158](https://github.com/NCATSTranslator/Babel/issues/1158)).

| Prefix | CURIEs | Largest pair of compendia | Since 2026jul22 |
| --- | ---: | --- | --- |
| `MESH` | 17,808 | ChemicalEntity + Protein (9,814) | CUIs follow their MeSH descriptor (#1124); cross-listed descriptors remain (#730, #1123) |
| `ENSEMBL` | 6,600 | Gene + Protein (6,600) | Protein skips yeast protein IDs that equal the gene ID |
| `DRUGBANK` | 1,145 | ChemicalEntity + Protein (678) | They followed their CUIs (#1124); protein drugs remain (#308) |
| `UMLS` | 577 | Protein + SmallMolecule (268) | #1124; the process and gene CUIs remain (#1287) |
| `NCIT` | 100 | AnatomicalEntity + PhenotypicFeature (49) | Open (#1126) |
| `OMIM` | 47 | Disease + Gene (47) | Open (#1126) |
| `SNOMEDCT` | 6 | CellularComponent + PhenotypicFeature (4) | Open (#1126) |
| `CHEBI` | 5 | SmallMolecule, twice (4) | Not investigated |

## Checklist for changing how a shared prefix is split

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
   file). A pair like that needs one of the three gates above.
4. **Check the Biolink class of every clique the identifier can join.** A clique takes one type,
   and `write_compendium()` drops a member whose prefix that class doesn't register. Process CUIs
   that joined a GO term typed `biolink:Pathway` were dropped this way until
   `process_extra_prefixes_by_biolink_class` allowed them
   ([#1285](https://github.com/NCATSTranslator/Babel/issues/1285)), and DOID and OMIM identifiers in
   `biolink:PhenotypicFeature` cliques still are
   ([#1042](https://github.com/NCATSTranslator/Babel/issues/1042)). Look the prefixes up with
   `get_biolink_model_toolkit(version).get_element(<class>).id_prefixes`.
5. **After a build, read `reports/completeness_summary.tsv`** for identifiers in an ids file that
   reached no compendium ([`IngestCoverage.md`](IngestCoverage.md)), and count the prefix's rows in
   `reports/duckdb/duplicate_curies.tsv`.
6. **Measure before building** where a replay exists:
   `docs/sources/UMLS/cui-follows-mesh/scripts/replay_mesh_ownership.py` for MeSH and CUI ownership,
   `docs/sources/UMLS/GO/scripts/go_atoms_report.py` for UMLS-GO.

## Adding a prefix to a second pipeline

Adding a prefix that another pipeline already writes to a `*_ids` list makes it shared. Besides the
checklist:

- Add its row to the table above, saying what keeps the two subsets apart.
- Register it in `VOCABULARY_REGISTRY` (`tests/pipeline/conftest.py`), with a fixture that calls
  each pipeline's `write_*_ids()`, so the partitioning test covers it.
- Decide which pipeline wins for an identifier both could claim, and write that rule in one place.
