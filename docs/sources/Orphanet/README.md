# Orphanet — the rare-disease nomenclature

Babel reads Orphanet's codes, labels and synonyms from its **nomenclature pack**, a zip of XML and
spreadsheet files, and types every code it keeps as `biolink:Disease` in the `disease`
(`diseasephenotype`) pipeline. The code is in `src/datahandlers/orphanet.py`; the rules are
`get_orphanet` and `get_orphanet_labels_and_synonyms` in `src/snakefiles/datacollect.snakefile`,
and `disease_orphanet_ids` and `disease_mondo_orphanet_concord` in
`src/snakefiles/diseasephenotype.snakefile`. The pack carries no mappings that Babel reads: Orphanet
codes join disease cliques through MONDO's, HP's and DOID's cross-references to them.

This directory is named for the source rather than its CURIE prefix, `ORDO`. The prefix is named
after the Orphanet Rare Disease Ontology, an OWL file Orphanet publishes beside the nomenclature
pack, which Babel does not read.

## CURIE form: `ORDO:Orphanet_<n>`

Babel writes an Orphanet term the way the Biolink Model does:
[`ORDO:Orphanet_558`](http://www.orpha.net/ORDO/Orphanet_558) "Marfan syndrome". Biolink Model
v4.4.5 changed this from `orphanet:558` ([biolink/biolink-model#1809][bl1809]): the prefix
became `ORDO`, expanding to `http://www.orpha.net/ORDO/`, so the IRI's `Orphanet_` moved into the
local id. Babel followed when `config.yaml: biolink_version` moved from 4.4.3 to 4.6.0, because
`write_compendium()` drops a prefix Biolink does not register for the clique's class, and 4.6.0
registers `ORDO`, not `orphanet`, for `biolink:Disease`
([#1185](https://github.com/NCATSTranslator/Babel/issues/1185)).

[bl1809]: https://github.com/biolink/biolink-model/pull/1809

Every source spells Orphanet differently, so every Orphanet CURIE passes through
`orphanet.normalize_orphanet_curie()`:

| Source | Spelling | How it reaches `ORDO:Orphanet_558` |
|---|---|---|
| Orphanet ingest | the bare code, `558` | built with `normalize_orphanet_curie()` |
| MONDO, HP (UberGraph) | `Orphanet:558`, read as `orphanet:558` | `disease_xref_prefixes` `ORPHANET: ORDO` |
| DOID | `ORDO:558` | `disease_xref_prefixes` `ORDO: ORDO` |
| UMLS (`SAB=ORPHANET`) | `CODE` `558` | not concorded; `model/concords.py` labels the audit |

The `config.yaml` entries name `ORDO`, and `diseasephenotype.LOCAL_ID_DEPENDENT_RENAMES` swaps that
for `normalize_orphanet_curie()`, because a plain prefix rename would leave `ORDO:558`, which
matches nothing the ingest writes. A new source that cross-references Orphanet needs the same
entry, or its xrefs reach `glom()` as a separate namespace and join nothing.

EFO's and CLO's Orphanet xrefs are dropped (`efo.py`, `clo.py`), in every spelling, through
`orphanet.is_orphanet_curie()`; a check against `prefixes.ORPHANET` alone would stop matching
UberGraph's `Orphanet:558` once the constant became `ORDO`.

UberGraph returns MONDO's and HP's xrefs as `Orphanet:558`, but `Text.opt_to_curie()` recases a
prefix it finds among the `src/prefixes.py` constants, and `prefixes.ORPHANET_LEGACY` is `orphanet`
(see below), so they reach `norm()` as `orphanet:558`. `normalize_orphanet_curie()` ignores case.

## What changes for users

Every Orphanet identifier's preferred spelling changes from `orphanet:<n>` to `ORDO:Orphanet_<n>`.
Translator clients send `orphanet:<n>` today, so Babel also ships the old form as a second
identifier in each Orphanet clique, until they move
([#1185](https://github.com/NCATSTranslator/Babel/issues/1185)).

### The `orphanet:<n>` alias

The `ORDO_legacy` concord (`orphanet.write_legacy_concord()`, rule
`disease_orphanet_legacy_concord`) pairs each identifier in `ids/ORDO` with its old spelling, and
`config.yaml: disease_extra_prefixes_by_biolink_class` exempts `orphanet` for `biolink:Disease`, so
`write_compendium()` keeps it. An extra prefix ranks after every registered one, so the alias never
leads a clique, and since `norm()` respells every source's Orphanet CURIE, no other concord names
an `orphanet:` CURIE: the alias can only join the clique its `ORDO` identifier is in.
[`scripts/replay_legacy_alias.py`](scripts/replay_legacy_alias.py) checks that over a build's
intermediates; over a local build from 2026-12-02 it found 10,101 aliases in 10,055 cliques and no
other change.

What the alias does not cover:

- **Retired codes.** Only `ids/ORDO`, Orphanet's active codes, get one. A retired code that MONDO
  or DOID still cross-references ships as `ORDO:Orphanet_<n>` alone.
- **Phenotype cliques.** Biolink registers no Orphanet prefix for `biolink:PhenotypicFeature`, so
  an Orphanet identifier in a phenotype clique is dropped in either spelling, as it was before.
- **Expanding it.** Biolink 4.6.0's prefix map no longer has `orphanet`, so a tool that expands
  CURIEs through it gets no IRI for the alias. Use the `ORDO` identifier for that.

The alias is temporary: delete the concord, its rule and the `orphanet` exemption together, once
[#1423](https://github.com/NCATSTranslator/Babel/issues/1423) decides when.

## Where the pack comes from

`https://www.orphacode.org/data/packs/Orphanet_Nomenclature_Pack_EN.zip`, linked from
<https://www.orphacode.org/pack-nomenclature/>. Orphanet moved the packs there from
`orphadata.org/data/RD-CODE/Packs/`, which stopped answering in November 2026. That URL always
serves the current release, which Orphanet replaces yearly; earlier years move to
`previous_versions/Orphanet_Nomenclature_Pack_EN_<year>.zip`.

Only `Orphanet_Nomenclature_Pack_EN/ORPHAnomenclature_en_<year>.xml` is read. Its name changes
with the year, so `find_nomenclature_xml()` matches it by pattern and raises unless exactly one
member matches.

Since the URL does not name a release, `get_orphanet_labels_and_synonyms` records which one it
read in `babel_downloads/ORDO/metadata.yaml`: the XML's name, which carries the year, and the
`ExtractionDate` and `version` from its root `JDBOR` element, with the number of codes of each
status. `disease_compendia` folds that file into the disease compendia's metadata
(`babel_outputs/metadata/<Type>.yaml`, under `combined_from`), so a build says which Orphanet
release it used. Babel does not pin a year in `config.yaml`, because the pack for a given year
moves from the current URL to `previous_versions/` once the next year's pack is published.

## Download directory: `ORDO/`

The Orphanet download, labels and synonyms live in `babel_downloads/ORDO/`, and its ids file is
`intermediate/disease/ids/ORDO`. `NodeFactory` reads a CURIE's labels from
`<download_directory>/<prefix>/labels` using the prefix exactly as written, so the directory must be
spelled as the prefix. Under the name `Orphanet/` it held the labels for the prefix `orphanet`: a
macOS build, whose filesystem ignores case, found them, while the cluster's Linux builds shipped
every Orphanet identifier unlabelled (2026jul22's `orphanet:558` has no label in NodeNorm).
`test_labels_directories_are_spelled_as_prefixes` in `tests/test_snakefile_util.py` holds every
pipeline's labels directories to this.

A local checkout's old `babel_downloads/Orphanet/` is no longer read; the disease build downloads
the Orphanet pack again into `ORDO/`, or you can move the zip there first.

## Which codes are ingested

Each `Disorder` record has a `Totalstatus`. The nomenclature keeps codes Orphanet has retired, so
the parser writes only those with an active status (`ACTIVE_STATUSES` in the handler). The
definitions below are Orphanet's own, from the appendix of
`OrphanetNomenclaturePackDescription_2026.pdf` in the pack (version 6, July 2026):

| `Totalstatus` | 2026 pack | Ingested | Orphanet's definition, abridged |
|---|---|---|---|
| Active | 9,757 | yes | In use in the nomenclature. |
| Active: Historical Entity | 344 | yes | In use, but nothing new published on it since the 1990s. |
| Inactive: Deprecated | 337 | no | Now part of another diagnosis; "Moved to" the active code to use instead. |
| Inactive: Obsolete | 1,058 | no | Removed: a duplicate, too unclear, a single published case, or a disused category. |
| Inactive: Non rare disease in Europe | 149 | no | Removed for affecting 5 or more people per 10,000 in Europe. |

Orphanet calls every inactive code "excluded from the Orphanet nomenclature". It names obsolete
codes "OBSOLETE: …" and non-rare ones "NON RARE IN EUROPE: …". Every deprecated code was "Moved
to" an active code, and 977 of the obsolete ones are "Referred to" one, so the code Orphanet
recommends instead is ingested.

Inactive codes are left out because, unless another source maps one, each becomes a
`biolink:Disease` clique of its own. The released build (2026jul22) ingested every code, and 1,472
of its 1,544 inactive codes were single-identifier cliques. Two examples:
[`ORDO:Orphanet_166305`](http://www.orpha.net/ORDO/Orphanet_166305) "OBSOLETE: Benign infantile
seizures associated with mild gastroenteritis", and
[`ORDO:Orphanet_206`](http://www.orpha.net/ORDO/Orphanet_206) "NON RARE IN EUROPE: Crohn disease",
which sat apart from the MONDO clique for Crohn disease (that build spelled them
`orphanet:166305` and `orphanet:206`). That build shipped those cliques without labels,
because Orphanet's labels did not load on the cluster (see "Download directory: `ORDO/`" above); in
a build where they load, each would be named by Orphanet's "OBSOLETE: …" or "NON RARE IN EUROPE: …"
name
([#1039](https://github.com/NCATSTranslator/Babel/issues/1039)).

An inactive code that MONDO, HP or DOID still cross-references keeps its place in that clique,
because a concord alone puts an identifier into a clique; only its Orphanet label and synonyms go.
Keeping retired codes as secondary identifiers of the codes that replace them is
[#1334](https://github.com/NCATSTranslator/Babel/issues/1334), the Orphanet and EFO part of
[#913](https://github.com/NCATSTranslator/Babel/issues/913). The "non rare in Europe" codes are
already handled, by MONDO's cross-references (next section).

## "Non rare in Europe" codes join MONDO's clique

A "non rare in Europe" code names a real disease, one Orphanet stopped curating because it is
common, and the pack names nothing to use instead: none of the 149 in the 2026 pack has a "Moved
to" or "Referred to" association, or any cross-reference. MONDO does name them. It keeps each on the
term for the same disease, as a `hasDbXref` annotated `MONDO:equivalentObsolete` rather than
`MONDO:equivalentTo`, and so never as the `skos:exactMatch` that Babel's `MONDO` concord reads.
[`docs/sources/MONDO/README.md`](../MONDO/README.md) has the annotation's meaning.

The `MONDO_Orphanet` concord (`build_mondo_orphanet_concord()` in
`src/createcompendia/diseasephenotype.py`) reads those cross-references from UberGraph and keeps the
ones to a code whose status is in `MONDO_ORPHANET_STATUSES`, which holds only "non rare in Europe".
The status comes from `babel_downloads/ORDO/statuses`, which `get_orphanet_labels_and_synonyms`
writes with every code of the pack and its `Totalstatus`. The codes are still left out of
`ids/ORDO` and the labels file, so each joins its MONDO clique without a label, and Orphanet's
"NON RARE IN EUROPE: ..." name can't become a clique's name.

[`mondo-equivalent-obsolete-2026.md`](mondo-equivalent-obsolete-2026.md) has the counts, from the
2026 pack and the MONDO release UberGraph held (2026-09-01):

- 113 of the 149 "non rare in Europe" codes are on a MONDO term, each on exactly one. The other 36
  still don't normalize.
- MONDO is moving codes from `equivalentTo` to `equivalentObsolete`. Four "non rare in Europe"
  codes, `ORDO:Orphanet_1331`, `ORDO:Orphanet_2356`, `ORDO:Orphanet_227535` and
  `ORDO:Orphanet_411527`, were still `skos:exactMatch` in MONDO 2026-09-01 and shared a MONDO clique
  through it; in `mondo.obo` 2026-12-01 they are `equivalentObsolete`, and `MONDO_Orphanet` is what
  keeps them in that clique once UberGraph loads it.
- MONDO also names 190 deprecated codes and 401 obsolete ones this way, and those stay out. Orphanet
  names a replacement for each, and MONDO often puts the code somewhere else: for 160 of the 190
  deprecated codes, MONDO's term is not the one it maps the "Moved to" code to. One example:
  Orphanet moved [`ORDO:Orphanet_965`](http://www.orpha.net/ORDO/Orphanet_965) "Acromegaloid facial
  appearance syndrome" to [`ORDO:Orphanet_1517`](http://www.orpha.net/ORDO/Orphanet_1517) "Cantú
  syndrome", while MONDO keeps it on [`MONDO:0007051`](http://purl.obolibrary.org/obo/MONDO_0007051)
  "acromegaloid facial appearance syndrome". Which of the two decides is
  [#1334](https://github.com/NCATSTranslator/Babel/issues/1334)'s question.
- One active code, [`ORDO:Orphanet_397695`](http://www.orpha.net/ORDO/Orphanet_397695) "3q27.3
  microdeletion syndrome", is on a MONDO term as `equivalentObsolete`. It is left alone: Orphanet's
  status is the more current one.

To re-measure, run
[`scripts/count_mondo_equivalent_obsolete.py`](scripts/count_mondo_equivalent_obsolete.py), whose
docstring has the command.

Measured with [`babel-clique-diff`](../../tools/CliqueDiff.md) between two local `disease` builds
from the same downloads, one ingesting every code and one only the active ones (the second used
the filter of [#1324](https://github.com/NCATSTranslator/Babel/pull/1324), a closed pull request
whose labels and synonyms files are byte-identical to this parser's for the 2026 pack):
`Disease.txt` lost 1,390 cliques, every one a singleton of
an inactive code, and no other clique gained or lost a member or changed its leader.
`PhenotypicFeature.txt` was unchanged. The other 154 inactive codes stayed in MONDO (152) or DOID
(2) cliques, unlabelled. These counts differ from the released build's (1,472 and 65) because the
local downloads were newer.

The filter reads `Totalstatus`, never the name. A name containing "obsolete" can be a real one,
such as NCIT's "Germ Cell Tumor by Obsolete Classification". A status in neither `ACTIVE_STATUSES`
nor `INACTIVE_STATUSES` stops the build. Deciding whether a new status is live is a change to those
sets, not something to default.

[`nomenclature-2026.md`](nomenclature-2026.md) has the counts. It also splits them by
`DisorderType`, gives the status of every code a retired code points to, records where the
released build put each code that is not plain "Active", and shows examples.
[`skipped-codes-2026.csv`](skipped-codes-2026.csv) lists every skipped code, with what it points
to and where the released build had it. To re-measure a new pack, run
[`scripts/characterize_nomenclature.py`](scripts/characterize_nomenclature.py), whose docstring
has the command; `tests/pipeline/test_orphanet.py` checks the findings the parser relies on
against the full download.

## What stops the build

The parser raises `ValueError` rather than reading whatever it finds under the XML's root, because
a release that renamed or re-nested an element would otherwise write empty labels without an
error, and an empty `ids/ORDO` with them. It raises for any of these:

- the root is not `JDBOR`;
- the root does not hold exactly one `DisorderList`;
- the `DisorderList` holds anything but `Disorder` records, or a different number of them than
  its `count` attribute;
- a record has no `OrphaCode`, `Totalstatus` or `Name`, or its `OrphaCode` is not a number;
- a name or synonym holds a tab or line break, which would break its row of the TSV.

A blank synonym is skipped rather than written as the string "None". The 2026 pack has no blank,
padded or tab-bearing names or synonyms.
