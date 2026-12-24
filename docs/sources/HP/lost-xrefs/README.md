# HP's UMLS and SNOMED CT xrefs, after HP 2026-09-01 dropped them

HP 2026-09-01 removed every UMLS and SNOMED CT `hasDbXref` from its terms
([obophenotype/human-phenotype-ontology#11730](https://github.com/obophenotype/human-phenotype-ontology/pull/11730)),
calling them stale, and pointed to HPO's
[mappings page](https://obophenotype.github.io/human-phenotype-ontology/developers/mappings/)
instead. Babel reads HP's xrefs from UberGraph (`concords/HP`), so from that release on it gets
none of either ([#1203](https://github.com/NCATSTranslator/Babel/issues/1203)). The 2026-12-09
release still has neither, and 2026-06-23 is the last release that had them.

This directory records what Babel does about each, and the measurements behind it. Where Babel
should get HP's SNOMED CT mappings for good, if anywhere, is
[#1541](https://github.com/NCATSTranslator/Babel/issues/1541); what HPO, or UMLS now that it
includes HP, may publish instead is asked in
[#1518](https://github.com/NCATSTranslator/Babel/issues/1518).

## UMLS: no new source

Babel already links HP terms to UMLS through MRCONSO's HPO atoms (the `HPO` source in
`diseasephenotype.build_disease_umls_relationships()`), so the question is what another source would
add. [`scripts/compare_umls_sources.py`](scripts/compare_umls_sources.py) puts every pair from the
two candidates in one class against UMLS 2026AA's HPO atoms. Its output is
[`compare_umls_sources.txt`](compare_umls_sources.txt):

| | Monarch's `umls_hp.sssom.tsv` (2026-10-04) | HP 2026-06-23's UMLS xrefs |
| --- | ---: | ---: |
| pairs | 19,213 | 12,813 |
| the HP term's `PT` atom is on that CUI: Babel reads the pair already | 17,174 | 10,860 |
| only an entry term, synonym or obsolete name of it is | 1,783 | 1,296 |
| the HP term's `PT` atom is on another CUI | 235 | 657 |
| the HP term has no `PT` atom in UMLS | 21 | 0 |

The mappings page's `umls_hp.sssom.tsv` is derived from MedGen, which builds on the same UMLS atoms,
so it is mostly those atoms again. Neither source adds anything worth reading:

- The second row is the kind of pair
  [#1446](https://github.com/NCATSTranslator/Babel/pull/1446) stops reading from MRCONSO: an HP
  synonym filed under the concept it names, which ties one HP term to several CUIs. That is how
  "Reactive airway disease" put HP's asthma in the wrong clique
  ([#1384](https://github.com/NCATSTranslator/Babel/issues/1384)).
- The third row ties an HP term to a second CUI, which would merge the two:
  [`HP:0001071`](http://purl.obolibrary.org/obo/HP_0001071) "Angiokeratoma corporis diffusum" to
  [`UMLS:C0002986`](http://identifiers.org/umls/C0002986) "Fabry Disease", where UMLS files the HP
  term's preferred name under another concept. These make up most of what #1203 counted as HP-only
  UMLS links.
- The 21 in the last row are too few to justify a new source.

The links HP's xrefs used to make to CUIs the disease pipeline doesn't claim (T033 "Finding" and
T034 "Laboratory or Test Result") come back through
[#1495](https://github.com/NCATSTranslator/Babel/pull/1495) instead.

## SNOMED CT: the `HP_SNOMEDCT` concord

Nothing in UMLS stands in for HP's SNOMED CT xrefs: a SNOMED CT code is only in a disease clique if
a concord puts it there, since the disease pipeline has no SNOMED CT ids file. So
`diseasephenotype.build_hp_snomedct_concord()` reads them from two frozen files that
`config.yaml: disease_hp_snomedct` pins by URL and SHA-256 (`src/datahandlers/hp.py` reads them):

1. **Monarch's hand-curated HPO-SNOMED CT set** (`hpo-snomed.sssom.tsv`, 2026-10-04 snapshot),
   made with SNOMED International. It covers 438 HP terms, and for those it is the only source
   used: its exactMatches (298 terms), or nothing when its curators chose a broad, narrow or close
   match or found no SNOMED CT concept. Of HP 2026-06-23's 311 xrefs on those terms, only 231 match
   one of its exactMatches. [`HP:0000122`](http://purl.obolibrary.org/obo/HP_0000122) "Unilateral
   renal agenesis" is one that doesn't: the curators mapped it only as a broadMatch, noting that
   SNOMED CT has separate concepts for each side.
2. **HP 2026-06-23** for every other HP term, read under both of its spellings of SNOMED CT
   (`SNOMEDCT_US:`, and `SNOMED_CT:` on two terms). An xref naming a code the curated set gives
   another HP term as an exactMatch is left out (16 xrefs, to 15 codes): kept, it would have two
   HP terms claim the code, and the overuse filter would drop the curated mapping along with it.
   [`HP:0008736`](http://purl.obolibrary.org/obo/HP_0008736) "Hypoplasia of penis" is one: its
   xref names the code curated for [`HP:0000054`](http://purl.obolibrary.org/obo/HP_0000054)
   "Micropenis".

Only HP terms in today's `ids/HP` get rows, and no code that one of anatomy's concords names gets
one. SNOMED CT has no ids file in any pipeline, and anatomy's UMLS concord pairs body-structure
codes with anatomy's CUIs, so an HP xref to one of those codes would put it in both compendia
([`CrossPipelineVocabularies.md`](../../CrossPipelineVocabularies.md)). Anatomy keeps such a
code. [`HP:0002697`](http://purl.obolibrary.org/obo/HP_0002697) "Parietal foramina" has xrefs to two
codes that anatomy's UMLS concord pairs with "Structure of parietal foramen". The replay below
leaves out 18 rows for this. Anatomy's UMLS concord names 17 of their codes, and the UBERON
concord of [#1135](https://github.com/NCATSTranslator/Babel/pull/1135)'s branch, which reads
UBERON's SNOMED CT xrefs, names the other.

### Attached, not glommed

`HP_SNOMEDCT` is not in `disease_concords`. Like `UMLS_followers`
([#1492](https://github.com/NCATSTranslator/Babel/pull/1492)), it is read after every concord has
been glommed: `attach_hp_snomedct()` adds a code to its HP term's clique only where no other concord
has put it, after HP's bad xrefs (`input_data/badHPx.txt`) and overuse filter, and never joins or
splits a clique.

Glomming it, as HP's own xrefs were glommed until 2026-09-01, joins and splits a lot. `glom()` skips
any row that would put two HP terms in one clique, and these rows, read right after `concords/HP`,
tie each code to an HP term before MONDO and UMLS are read. A later row that would have joined a
clique's members to their usual HP term is then the one skipped, and they gather around another:
[`HP:0000717`](http://purl.obolibrary.org/obo/HP_0000717) "Autism" left the MONDO autism clique for
the autism spectrum disorder one, stranding
[`HP:0000729`](http://purl.obolibrary.org/obo/HP_0000729) "Autistic behavior". 2026jul22, built
with HP's xrefs, had many of these changes already, but not all:
[`HP:0100503`](http://purl.obolibrary.org/obo/HP_0100503) "Decreased circulating vitamin B1
concentration" joining [`MONDO:0006676`](http://purl.obolibrary.org/obo/MONDO_0006676) "beriberi"
is new.

[`scripts/replay_hp_snomedct.py`](scripts/replay_hp_snomedct.py) measures both. It replays the
production `compute_cliques_for_impact_report()` without the concord and with it, attached
([`replay_hp_snomedct.txt`](replay_hp_snomedct.txt)) or with `--glom`
([`replay_hp_snomedct_glommed.txt`](replay_hp_snomedct_glommed.txt)):

| the concord's 4,293 SNOMED CT codes | attached | glommed |
| --- | ---: | ---: |
| put in their HP term's clique, and in no clique without the concord | 790 | 790 |
| in their HP term's clique already, through UMLS | 3,028 | 3,020 |
| moved from another concord's clique to their HP term's | 0 | 370 |
| left in the clique another concord put them in | 446 | 84 |
| dropped by HP's bad xrefs or overuse filter | 29 | 29 |
| **cliques joined whole to another** | **0** | **157** (118 in 2026jul22) |
| **cliques split** | **0** | **174** (82 in 2026jul22) |

Attaching gives up the 446 codes in the fourth row, which another concord, usually UMLS, has put
with a MONDO or UMLS concept instead of the HP term. 2026jul22 had 334 of them with their HP term.
[`left_elsewhere.csv`](left_elsewhere.csv) lists all 446, with where each is now and where each
mapping is asserted: `hp_sources` says which pinned file maps each HP term to the code, and
`placed_by` lists every row of another concord that names it (UMLS alone for 219 codes, MONDO and
UMLS for 128). SNOMED CT codes are listed without their names, since whether Babel may publish
those is [#1353](https://github.com/NCATSTranslator/Babel/issues/1353)'s question. Gaurav Vaidya
reviewed the list on 2026-12-21 and accepted attaching on that basis. It had 449 codes then; the
three since left out are codes anatomy's concords name.

### Reproducing the replay

The inputs were a local disease build of 2026-12-02, made after HP 2026-09-01, so its `concords/HP`
has no SNOMED CT rows, and the anatomy concords of a local build of #1135's branch from 2026-12-22.
First bring the disease build up to what today's code would build, then run the replay. The first
run takes `--mrconso`, to rebuild the UMLS concord with today's code, since
[#1447](https://github.com/NCATSTranslator/Babel/pull/1447) changed how it links SNOMED CT codes to
CUIs:

```bash
uv run python docs/sources/EFO/pmid-xrefs/scripts/assemble_current_inputs.py \
    <build>/intermediate babel_downloads data/hp-snomedct/intermediate
uv run python docs/sources/HP/lost-xrefs/scripts/replay_hp_snomedct.py \
    data/hp-snomedct/intermediate babel_downloads data/hp-snomedct \
    --anatomy-concords <anatomy build>/intermediate/anatomy/concords \
    --mrconso babel_downloads/UMLS/MRCONSO.RRF --compare-build <2026jul22>/duckdb \
    --csv-dir docs/sources/HP/lost-xrefs > docs/sources/HP/lost-xrefs/replay_hp_snomedct.txt
uv run python docs/sources/HP/lost-xrefs/scripts/replay_hp_snomedct.py \
    data/hp-snomedct/intermediate babel_downloads data/hp-snomedct \
    --anatomy-concords <anatomy build>/intermediate/anatomy/concords \
    --compare-build <2026jul22>/duckdb --glom > docs/sources/HP/lost-xrefs/replay_hp_snomedct_glommed.txt
```

`<2026jul22>/duckdb` is that build's DuckDB export, of which the script reads the Disease and
PhenotypicFeature `Edge.parquet`; leave `--compare-build` out to skip the comparison. The UMLS
comparison needs only MRCONSO:

```bash
uv run python docs/sources/HP/lost-xrefs/scripts/compare_umls_sources.py \
    babel_downloads/UMLS/MRCONSO.RRF data/hp-lost-xrefs > docs/sources/HP/lost-xrefs/compare_umls_sources.txt
```
