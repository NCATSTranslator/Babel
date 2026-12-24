# Ingest coverage: what Babel leaves out of a source

Babel rarely takes every identifier a source publishes. Some are left out on purpose (obsolete
terms, branches outside every pipeline's scope), and some are lost by accident. This page describes
the three places an identifier can be lost, what measures each one today, and how to count what a
source is missing. A build-wide ledger that does this for every source is
[#1289](https://github.com/NCATSTranslator/Babel/issues/1289).

## Where an identifier is lost

### 1. Between the source and an ids file

Each pipeline writes `intermediate/<pipeline>/ids/<PREFIX>` from a subset of the source: the
subclasses of a root term, a set of UMLS semantic types, a set of MeSH trees. An identifier no
pipeline selects is never seen again, unless a concord names it.

Nothing counts these in general. What exists:

- **UMLS**: leftover UMLS writes every unclaimed concept to `compendia/umls.txt`, and
  `reports/umls/` accounts for each one it skips
  ([`sources/UMLS/Leftover.md`](sources/UMLS/Leftover.md)).
- **MeSH**: the branches and record classes Babel skips are listed in
  [`sources/MeSH/Ingestion.md`](sources/MeSH/Ingestion.md#coverage-audit), and an automated count
  is [#807](https://github.com/NCATSTranslator/Babel/issues/807).
- **An ontology pulled from UberGraph**: its `babel_downloads/<PREFIX>/labels` file covers the
  whole ontology, obsolete terms included, so "labels minus every ids file" is what was left out.
  [`sources/GO/coverage/scripts/labels_minus_ids.py`](sources/GO/coverage/scripts/labels_minus_ids.py)
  counts it for any such prefix ([GO, below](#worked-example-go)).

Known gaps here that have an issue: UniProtKB
([#611](https://github.com/NCATSTranslator/Babel/issues/611)), ENSEMBL
([#84](https://github.com/NCATSTranslator/Babel/issues/84)), ChEBI roles
([#101](https://github.com/NCATSTranslator/Babel/issues/101)), and MeSH supplementary records
([#1249](https://github.com/NCATSTranslator/Babel/issues/1249),
[#1250](https://github.com/NCATSTranslator/Babel/issues/1250)).

### 2. Between an ids file and a compendium

An identifier in an ids file is in the clique state, and normally in a compendium. It is lost when:

- **Its clique's Biolink class doesn't register its prefix.** `write_compendium()` drops the
  identifier and writes the rest of the clique. This is the usual cause. The identifier was
  usually merged, by a concord, into a clique typed for another class.
- **No member of its clique has a registered prefix**, so `write_compendium()` skips the whole
  clique, with a warning.

Each pipeline's `check_<pipeline>_completeness` rule writes `reports/<pipeline>_completeness.txt`:
a count, then every identifier in the pipeline's ids files that is in none of its compendia.
`rule summarize_completeness` gathers them into `reports/completeness_summary.tsv`, one row per
pipeline and prefix, which is archived with each release and quoted in the draft release note.

Nothing fails on these counts, so they have to be read. In 2026jul22 the reports listed 906
identifiers and nobody had looked:

| Pipeline | Prefix | Missing | Why |
| --- | --- | ---: | --- |
| process | `UMLS` | 379 | Joined a GO term typed `biolink:Pathway`, which doesn't register `UMLS`. Fixed ([#1285](https://github.com/NCATSTranslator/Babel/issues/1285)). |
| disease | `DOID`, `OMIM` | 38 | In `biolink:PhenotypicFeature` cliques, which register neither ([#1042](https://github.com/NCATSTranslator/Babel/issues/1042)). |
| chemical | `CHEBI`, `MESH`, `DRUGBANK`, `UNII`, `CHEMBL.COMPOUND` | 489 | Not investigated. |

An identifier lost here is not always gone from the build. The 379 CUIs were picked up by leftover
UMLS and written alone to `umls.txt`, apart from the GO terms they had been mapped to. The
completeness report only looks at the pipeline's own compendia.

### 3. Between a concord and a clique

A mapping can be lost while the identifiers survive:

- **A pipeline's concord gate drops the pair**: a UMLS-GO pair naming an obsolete GO term, a pair
  naming a CUI another pipeline owns, a pair in a bad-xref file. Process and anatomy log one count
  per concord file and reason; the other pipelines don't count theirs.
- **The overused-xref filter drops it**, because several subjects claim one target.
- **`glom()` refuses the merge**, because it would put two identifiers of a unique prefix in one
  clique.

These leave both identifiers in their own cliques, if each is in an ids file, so no report of
missing identifiers shows them.
**An identifier in no ids file is lost with its last pair, and no report shows that either**,
because the completeness reports start from the ids files. KEGG.COMPOUND has no ids file, so giving
chemical role its ChEBI roles outright would have dropped ten KEGG compounds cross-referenced only
to a role. Before a change makes a pipeline skip pairs, look for such identifiers in a finished
build's `Concord.parquet` and `Identifier.parquet`:
`docs/sources/CHEBI/scripts/find_ids_linked_only_to_roles.py` does it for chemical roles. Measuring
one takes a replay of the clique build. `docs/sources/UMLS/GO/scripts/go_atoms_report.py` does it
for UMLS-GO, and `babel-overused-xrefs` lists what the overuse filter would drop.

## Worked example: GO

Babel reads GO from UberGraph only. Anatomy takes the subclasses of
[`GO:0005575`](http://purl.obolibrary.org/obo/GO_0005575) "cellular_component", and process those of
[`GO:0007165`](http://purl.obolibrary.org/obo/GO_0007165) "signal transduction",
[`GO:0008150`](http://purl.obolibrary.org/obo/GO_0008150) "biological_process" and
[`GO:0003674`](http://purl.obolibrary.org/obo/GO_0003674) "molecular_function".
[`sources/GO/coverage/go_coverage.json`](sources/GO/coverage/go_coverage.json) counts the result
for the 2026jul22 intermediates, against GO labels downloaded on 2026-11-18:

| | GO terms |
| --- | ---: |
| Labelled in UberGraph | 48,340 |
| In an ids file (process 34,188, anatomy 4,075, both 0) | 38,263 |
| In the build's compendia | 38,263 |
| Left out, label starts with "obsolete" | 10,058 |
| Left out, not labelled obsolete | 19 |

So GO is not partly ingested: every current term is in, and stage 2 loses none. The 19 are probably
terms GO added or reinstated in the four months between the build and the labels download, which
this comparison can't tell from terms that were really left out. Run the script with labels from
the build's own download to be sure. A term UberGraph doesn't have at all is invisible to it.

What *is* partial for GO is its mapping to UMLS, a stage 3 loss: 59,071 CUIs have a GO atom and
35,846 end up in a clique with a GO term. [`sources/UMLS/GO.md`](sources/UMLS/GO.md) accounts for
the rest.

## Counting what a source is missing

For a source you are adding or changing:

1. **Stage 1.** If the labels file covers the whole vocabulary, run `labels_minus_ids.py` with the
   prefix. Otherwise count the source's download against the ids file, in a committed script beside
   the source's docs (`docs/sources/AGENTS.md`, "Investigating a source"). Say why each bucket is
   left out.
2. **Stage 2.** Read the pipeline's rows in `reports/completeness_summary.tsv`. For each prefix
   with a count, find the Biolink type of the cliques that hold the missing identifiers (the
   pipeline's `compute_cliques_for_impact_report()` and its `classify_*_clique()`), and check that
   type's `id_prefixes`.
3. **Stage 3.** Count the concord's pairs against the joins they make, with a replay.

Every bucket should end as "left out by design", with the reason written in the source's docs, or
as an issue with its count. The counts are what make the issues comparable when planning ingest
work.
