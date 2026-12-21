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
clique. HP's 2026-09-01 release dropped its UMLS xrefs
([#1203](https://github.com/NCATSTranslator/Babel/issues/1203)), and the UMLS concord doesn't cover
`T033` CUIs, so in the next build no HP xref puts `UMLS:C0085639` "Falls" in `HP:0002527` "Falls"'s
clique. `UMLS_followers` does instead: an unclaimed `T033`/`T034` CUI holding an HP term's `PT` atom
joins that term's clique first, and its MedDRA codes follow it there
([#1493](https://github.com/NCATSTranslator/Babel/issues/1493)).

## Replaying the disease cliques

`replay_disease_followers.py` writes `UMLS_followers` and runs the disease clique computation over a
build's `intermediate/disease/` without and with it:

```bash
uv run python docs/sources/UMLS/meddra-follows-cui/scripts/replay_disease_followers.py \
    babel_downloads/UMLS/MRCONSO.RRF babel_downloads/UMLS/MRSTY.RRF babel_outputs/intermediate \
    data/meddra-follows-cui --show HP:0002527 HP:0000256
```

Over a disease build of `main` from 2026-12-02 (its HP concord already without UMLS xrefs, as the
next build's will be) with UMLS 2026AA, it adds 8,155 CUIs to 8,155 cliques holding an HP term, and
1,464 MedDRA codes, 1,377 of them following one of those CUIs. `HP:0002527` "Falls" gains
`UMLS:C0085639` and its three MedDRA codes; `HP:0000256` "Macrocephaly" gains `UMLS:C2243051`. Those
CUIs and codes would otherwise be in `umls.txt`.

A CUI in `input_data/badumls` never follows its HP term, though `write_umls_ids()` leaving it out of
`ids/UMLS` makes it look unclaimed: the disease pipeline refuses it on purpose. In UMLS 2026AA that
leaves out one, `UMLS:C0205082` "Severe (severity modifier)", which holds `HP:0012828` "Severe"'s
`PT` atom; `HP:0012828` is in no disease clique, so the replay's counts are the same either way.

## Attached CUIs in other compendia

No other pipeline's ids file claims a `T033`/`T034` CUI, but a concord built from something else
could still put one in another compendium, and the disease build can't see that.
`find_attached_cuis_elsewhere.py` writes `UMLS_followers` as the rule does and counts where a
finished build put each CUI it attaches to an HP term:

```bash
uv run python docs/sources/UMLS/meddra-follows-cui/scripts/find_attached_cuis_elsewhere.py \
    babel_downloads/UMLS/MRCONSO.RRF babel_downloads/UMLS/MRSTY.RRF \
    babel_outputs/intermediate/disease/ids/UMLS <build>/duckdb/parquet data/meddra-follows-cui
```

With UMLS 2026AA and the same disease ids, it attaches 8,655 CUIs. 2026jul22 put 4,592 of them in
`umls.txt`, 3,954 in `PhenotypicFeature` and 109 in `Disease`, and none in any other compendium.

## CUIs left out by semantic type

Only an unclaimed CUI whose semantic types are all `T033`/`T034` follows its HP term.
`count_other_hp_cuis.py` counts the other unclaimed CUIs that hold an HP term's `PT` atom, and with
`--edge-parquet` says where a finished build put each CUI and its HP term:

```bash
uv run python docs/sources/UMLS/meddra-follows-cui/scripts/count_other_hp_cuis.py \
    babel_downloads/UMLS/MRCONSO.RRF babel_downloads/UMLS/MRSTY.RRF \
    babel_outputs/intermediate/disease/ids/UMLS --edge-parquet <build>/duckdb/parquet
```

With UMLS 2026AA and the same disease ids, there are 276, mostly `T082` "Spatial Concept" (79) and
`T080` "Qualitative Concept" (64). Where 2026jul22 put them:

| HP terms | HP term | its CUI |
|---|---|---|
| 209 | in no compendium: none is under `HP:0000118` "Phenotypic abnormality", the only part of HP the disease pipeline reads | `umls.txt` or `BiologicalProcess` |
| 33 | `PhenotypicFeature` | `umls.txt` |
| 12 | in the same clique as its CUI | |
| 5 | in the same clique as its CUI | also in a `CellularComponent` clique |
| 17 | `PhenotypicFeature` | only another pipeline's compendium (`CellularComponent`, `BiologicalProcess`, `Cell`, `OrganismTaxon`, `AnatomicalEntity`, `Protein`) |
