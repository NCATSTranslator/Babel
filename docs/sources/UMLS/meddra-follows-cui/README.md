# MedDRA codes follow their CUI

[#1169](https://github.com/NCATSTranslator/Babel/issues/1169): from Babel 2026jul22, about 23% of
the MedDRA codes in ROBOKOP's FAERS data stopped normalizing. MedDRA codes reach Babel only through
UMLS, as the MRCONSO partners of the CUIs a pipeline claims, and
[#818](https://github.com/NCATSTranslator/Babel/pull/818) stopped the disease pipeline claiming
`T033` "Finding" and `T034` "Laboratory or Test Result" CUIs. Those CUIs went to leftover UMLS as
CUI-only cliques, or stayed in an HP or MONDO clique through that ontology's own xref, and in both
cases their MedDRA codes were written nowhere.

A MedDRA code now follows its CUI: into the disease clique the CUI reaches, through the disease
pipeline's `UMLS_followers` concord, or into the CUI's own clique in `umls.txt`. Neither ever merges
two cliques. [`docs/sources/UMLS/Leftover.md`](../Leftover.md) ("MedDRA codes follow their CUI")
describes the rule, and the comment on `FOLLOWER_SOURCES` in `src/datahandlers/umls.py` says why it
covers only MedDRA.

## Why only MedDRA

A code that is on two CUIs would pull their cliques together, so a vocabulary can follow its CUI
this way only if none of its codes is. In UMLS 2026AA's English, unsuppressed atoms:

| source | codes | codes on two or more CUIs |
|---|---|---|
| `MDR` | 83,476 | 0 |
| `SNOMEDCT_US` | 386,110 | 1,835 |

```bash
uv run python docs/sources/UMLS/meddra-follows-cui/scripts/count_codes_per_cui.py \
    babel_downloads/UMLS/MRCONSO.RRF MDR SNOMEDCT_US
```

Taking only SNOMED CT's `PT` and `FN` atoms, as
[#1447](https://github.com/NCATSTranslator/Babel/pull/1447) does for the UMLS concord, none of the
386,110 codes is on two CUIs (add `--ttys PT FN`), so SNOMED CT could follow its CUI under that
restriction.

## What it adds, estimated against 2026jul22

`estimate_restored.py` replays the rule over a finished build's DuckDB `Edge` tables, taking each
code's CUI from a MRCONSO that need not be the build's. Against 2026jul22 (which holds 53,808
MedDRA codes) with UMLS 2026AA's MRCONSO:

| MedDRA codes | where they go | their CUI's semantic types |
|---|---|---|
| 15,845 | `umls.txt` | `T033`/`T034` |
| 12,302 | `umls.txt` | other |
| 1,008 | `PhenotypicFeature.txt` | `T033`/`T034` |
| 266 | `Disease.txt` | `T033`/`T034` |
| 40 | `PhenotypicFeature.txt` or `Disease.txt` | other |
| 210 | nowhere: the CUI is in another compendium | other |

```bash
uv run python docs/sources/UMLS/meddra-follows-cui/scripts/estimate_restored.py \
    babel_downloads/UMLS/MRCONSO.RRF babel_downloads/UMLS/MRSTY.RRF <build>/duckdb/parquet
```

The script's second table splits the 28,147 codes that go to `umls.txt` by the Biolink type of
their leftover clique. Biolink registers `MEDDRA` for none of them, which is why leftover UMLS
passes it in `extra_prefixes`:

| MedDRA codes | leftover clique's type | asking Biolink to register `MEDDRA` |
|---|---|---|
| 14,303 | `biolink:Phenomenon` | [#1510](https://github.com/NCATSTranslator/Babel/issues/1510) |
| 10,937 | `biolink:Procedure` | [#1510](https://github.com/NCATSTranslator/Babel/issues/1510) |
| 1,819 | `biolink:ClinicalFinding` | [#1419](https://github.com/NCATSTranslator/Babel/issues/1419) |
| 1,088 | twelve other types, none with more than 358 | |

The 12,302 codes on leftover CUIs of other semantic types never normalized, before or after
[#818](https://github.com/NCATSTranslator/Babel/pull/818): those CUIs were never in a compendium
that wrote MRCONSO partners. A code whose CUI another pipeline holds (a `BiologicalProcess`, an
`OrganismTaxon`) stays out, since only the disease pipeline and leftover UMLS apply the rule.

The split between the disease compendia and `umls.txt` depends on which CUIs reach a disease
clique, and the next build will put far fewer there. HP's 2026-09-01 release dropped its UMLS
xrefs ([#1203](https://github.com/NCATSTranslator/Babel/issues/1203)), and the UMLS concord doesn't
cover `T033` CUIs, so `UMLS:C0085639` "Falls" no longer joins `HP:0002527` "Falls", and
`MEDDRA:10016173` follows the CUI into `umls.txt` instead. Either way the code normalizes again.
