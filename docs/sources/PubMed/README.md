# PubMed (via pubmed2db)

Babel's Publication compendium — every PMID with its DOI and PMCID, typed `biolink:Publication` —
is built from the NDJSON export of [pubmed2db](https://github.com/TranslatorSRI/pubmed2db) rather
than from the PubMed XML directly. pubmed2db downloads the PubMed baseline and update files, loads
them into DuckDB, and exports one record per PMID. That replaced Babel's own XML parser, which was
the single longest rule in the build (20 hours single-threaded in 2026jul22) and which neither
de-duplicated revised articles nor honoured `DeleteCitation`.

Babel still cleans up some of what the export contains: it repairs or skips malformed DOIs (see
"Malformed DOIs") and gives each DOI or PMCID shared by several PMIDs to one of them (see
"Identifiers shared by more than one PMID"). That cleanup belongs in pubmed2db, so that every
consumer of the export gets it and Babel can ingest the export as it is.
[pubmed2db#84](https://github.com/TranslatorSRI/pubmed2db/issues/84) moves it there, starting with
the DOI repairs; treat the cleanup code here as temporary, and prefer fixing a new problem in
pubmed2db to adding another workaround in Babel.

## Pinning an export

**Whenever you touch the PubMed code, and before every release, check
<https://stars.renci.org/var/babel_outputs/pubmed2db/> for a newer export.** The network test
`tests/createcompendia/test_publications_export.py::test_pinned_export_is_the_newest` fails when
there is one.

Three settings at the top of `config.yaml`, with the other values rechecked every release, pin the
export a build reads:

- `pubmed2db_version` — the export directory, e.g. `2026dec16`.
- `pubmed2db_validation_report` — the export's validation report, relative to that directory. It
  can't be derived from the version (2026dec07's was `manifests/validation_report-20261208.json`,
  dated the day it was validated) and has moved before, so look it up each time you move
  `pubmed2db_version`.
- `pubmed2db_data_model_version` — the data model the export follows, exactly as its
  `metadata.json` gives it (see below).

The settings that don't change between exports are under `publications:`, further down:
`pubmed2db_base_url`, where pubmed2db publishes its exports, and the compendium's `outputs`.

When you move the pin, the only part of this README to update with it is "Malformed DOIs": its
export and check dates, and any counts that change when its table is regenerated. The examples
above, "Layout" and the warnings under "The validation report" describe the export they name, as a
snapshot to compare later ones with. Check the new export against them, but edit them only if the
layout has changed or a new warning affects Babel.

`rule download_pubmed2db` downloads the export's `metadata.json` and the report, then exactly the
shards they list, into `babel_downloads/PubMed2DB/<version>/`, and checks every shard's SHA-256;
`generate_pubmed_concords` and `generate_pubmed_compendia` read the shards from there. Because every
path includes the version, moving `pubmed2db_version` re-runs all three rules, and nothing from an
older export can be reused by mistake. The directory can be carried forward between runs — see
"Preloading PubMed downloads" in
[`RunningBabel.md`](../../RunningBabel.md).

### pubmed2db's data model version

pubmed2db [versions its outputs][p2db-versioning] with a semantic "data model" version, separate
from its code version. 1.0.0 is the first, frozen in pubmed2db v1.2.0, and 2026nov08 is the first
export made with it; 2026sep26 and every earlier export carry no version, and Babel no longer reads
them. Each export says which data model it follows, as `data_model_version` in its `metadata.json`
and its validation report.

Babel reads **major version 1** (`PUBMED2DB_DATA_MODEL_MAJOR` in
`src/createcompendia/publications.py`) and refuses anything else, both before downloading the
shards and again before parsing them:

- A **minor** version only adds tables and fields, so any 1.x is read without change.
- A **major** version may rename, remove or change the meaning of a field. pubmed2db's
  [changelog][p2db-changelog] entry for each one says what an NDJSON consumer has to do, so make
  that change in `publications.py` before raising the constant. The one already foreseeable is the
  prefix of PubMed Central ids (see "`PMC:` versus `PMCID:`" below).
- A fix that changes values but not how to read them doesn't change the version at all. pubmed2db's
  release notes list those, and `metadata.json`'s `generated_by` names the code an export came from.

`config.yaml` also pins the exact version the pinned export follows, as
`pubmed2db_data_model_version`, and the download and the parse refuse an export that says otherwise.
So when moving `pubmed2db_version` brings a new minor version, read its changelog entry for fields
worth using, then move the pin with it. A unit test fails if the pin names a major version the code
doesn't read, so the pin can't get ahead of the code.

Since 1.0, exports are named for their corpus cutoff, the UTC date NCBI posted the last file
pubmed2db loaded (`metadata.json`'s `corpus.build_name`), rather than the day the export finished.
The latest-dated directory, which is what `test_pinned_export_is_the_newest` looks for, therefore
holds the newest corpus.

[p2db-versioning]: https://github.com/TranslatorSRI/pubmed2db/blob/v1.2.0/docs/data-model/README.md#versioning-and-stability
[p2db-changelog]: https://github.com/TranslatorSRI/pubmed2db/blob/v1.2.0/docs/data-model/Changelog.md

## The export contract Babel relies on

### Layout

For reference, this is what the 2026dec16 export held. It is a snapshot to compare later exports
with, so don't update it each time the pin moves, only when the layout changes:

- `pubmed_metadata_0.ndjson.gz` … `pubmed_metadata_7.ndjson.gz` — 8 shards of ~2.1 GB, 41,564,916
  records in all.
- `metadata.json` — the export's description of itself: the data model version, the record count,
  the corpus cutoff, the pubmed2db version that made it, and each shard's size and SHA-256.
- `SHA256SUMS` — the same hashes, for `sha256sum -c`. Babel reads them from `metadata.json`.
- `manifests/validation_report-20261216.json` — pubmed2db's validation report.
- `manifests/pmids-20261216.txt.gz`, `logs/` and `source_file.csv` — pubmed2db's own PMID manifest,
  Slurm logs and list of the PubMed files it loaded. Some exports also keep its ~84 GB DuckDB
  database, `pubmed.duckdb`: 2026sep26 and 2026dec07 did, 2026nov08 and 2026dec16 didn't. Babel
  ignores all of these, which is why it downloads from a list of shards rather than crawling the
  directory.

The data model version covers the records, not this layout, which has changed before. 2026aug5 had
16 shards named `pubmed_metadata_00000` … `00015` and a gzipped `validation_report.json.gz` at the
top level, whose `records_by_shard` keys lacked the `.gz`. Check a new export's layout against this
section before pinning it.

### `metadata.json` and the checksums

`download_pubmed2db` follows pubmed2db's [recipe for checking a download][p2db-checking]:

1. It fetches `metadata.json` first and refuses an export in another major data model version
   before downloading anything else.
2. It checks that `metadata.json` and the validation report list the same shards and the same
   record total. They are written by different pubmed2db steps (`export` and `validate`), so a
   disagreement means `pubmed2db_validation_report` names another export's report.
3. After the download it hashes every shard and compares it with `metadata.json`'s `sha256`
   (`verify_shard_checksums()`), raising with the name of each shard that differs or is missing.
   The `downloaded` marker is only written when all of them match.

The checksum is the only check that catches an intact shard from a *different* export whose record
count happens to match. The likeliest way to get one is a carried-forward download directory, since
`wget --continue` leaves a complete file alone. Hashing the ~17 GB took 6 s on a laptop.

`generate_pubmed_concords` repeats the version check (a preloaded directory skips the download
rule) but not the hashing, and writes the export's name, data model version and pubmed2db version
into the `description` of `intermediate/publications/concords/metadata.yaml`.

[p2db-checking]: https://github.com/TranslatorSRI/pubmed2db/blob/v1.2.0/docs/data-model/README.md#getting-a-build-and-checking-it

### The validation report

Babel reads three things from the report, and nothing from its human-readable
`checks_run[].observed` strings:

- `status` — an export whose validator reported `fail` is refused outright. `warn` is accepted.
  It is worth reading a new export's warnings anyway. 2026dec16's report is `warn`, with two:
  - `invalid_months` (221,709 values), as in earlier exports, about `pub_month`, which Babel doesn't
    read. Babel reads only a record's `id`, `identifiers` and `article_title`.
  - `deleted_pmid_still_live`: of 10 sampled PMIDs that PubMed's files delete and the export leaves
    out, Entrez still served one, `PMID:43136847`, when the report was made. It no longer did on
    2026-12-17, so the export was right to leave it out.

  A clean sample doesn't mean no record lacks an identifier. The report compares 240 records with
  Entrez, and 2026dec07's sample found two exported without the DOI Entrez gives them,
  [`PMID:10884319`](https://pubmed.ncbi.nlm.nih.gov/10884319/) (Entrez:
  `doi:10.1523/JNEUROSCI.20-14-05346.2000`) and
  [`PMID:32329456`](https://pubmed.ncbi.nlm.nih.gov/32329456/) (`doi:10.31729/jnma.4640`).
  2026dec16's sample found none, yet both records' `identifiers` still hold only the PMID and a
  PMCID (`gzip -dc pubmed_metadata_*.ndjson.gz | grep -F '"PMID:10884319"'` in the export directory
  finds each in seconds), and Babel takes DOIs from nowhere else, so those publications' cliques
  lack a DOI. pubmed2db isn't dropping them: neither record has a DOI in NCBI's 2026 baseline XML
  (`pubmed26n0361`, `pubmed26n1030`), in `ArticleIdList` or `ELocationID`. efetch adds one to the
  same version of each record, a pattern pubmed2db tracks in
  [TranslatorSRI/pubmed2db#59](https://github.com/TranslatorSRI/pubmed2db/issues/59).

- `checks.structure.records_by_shard` — `{shard filename: record count}`. This is the list of
  shards to download and parse, and `generate_pubmed_concords` raises if any shard parses to a
  different count, naming the shard. A truncated or corrupted shard doesn't need the count: each
  shard is a single gzip stream, so damage already fails decompression in `_read_shard()`. What the
  count catches is an intact shard from a different export. The checksums catch that too, even
  when the substitute has the same count, but only when the download rule runs; the count is
  checked on every parse.

- `checks.structure.records_total` — must equal the sum of `records_by_shard`.

### Records

Each line of a shard is a flat JSON record; Babel reads three of its fields:

```json
{"id": "PMID:33", "identifiers": ["PMID:33", "doi:10.1111/j.1365-2141.1975.tb01817.x"], "article_title": "Effect of human erythrocyte stromata on complement activation.", "...": "..."}
```

- `id` — the PMID CURIE.
- `identifiers` — the PMID first, then its DOI and PubMed Central CURIEs, sorted and de-duplicated.
  DOIs are `doi:` and PubMed Central ids are `PMC:PMC123` (see "`PMC:` versus `PMCID:`" below). Only
  those two `ArticleId` types are promoted to CURIEs; the rest stay in pubmed2db. A record whose
  list is empty or doesn't start with its own PMID fails the build. PubMed publishes DOIs as
  supplied, so a few hundred contain a space or stray text (`doi:10.1126/science. 1134405`);
  `write_compendium()` fails the build on any CURIE with whitespace, `|` or a control character, so
  `_read_shard_records()` repairs the ones it has a verified repair for and skips the rest (see
  "Malformed DOIs").
- `article_title` — becomes the PMID's label (see "Titles"). Absent values are `""`, never null.

pubmed2db puts every NDJSON field in its "stable" tier: none of these three changes except with a
major data model version, which Babel refuses (see "pubmed2db's data model version" above).

What pubmed2db guarantees, and Babel therefore does not re-check record by record:

- **One record per PMID, corpus-wide.** Superseded versions of an article are resolved inside
  pubmed2db (`latest_article`), and the validator's `pmid-unique` check asserts zero duplicates
  across all shards.
- **Deleted PMIDs are absent.** `DeleteCitation` entries are applied, so a retracted-and-removed
  citation never reaches Babel.
- **Record order and shard membership are arbitrary.** 2026sep26 is not sorted by PMID. Babel's
  output follows shard order and record order within a shard, so it is deterministic for a given
  export; nothing depends on the order otherwise.

## How the compendium is built

`src/createcompendia/publications.py` makes two passes over the shards:

1. `generate_pubmed_concords` parses the shards in parallel, one worker per shard. Each worker
   writes its shard's rows to part files and holds one record at a time; the parts are then
   concatenated in shard order into `intermediate/publications/ids/PMID`
   (`PMID:x\tbiolink:JournalArticle`), `intermediate/publications/concords/PMID_DOI`
   (`PMID:x\teq\t<doi: or PMC:>`) and `babel_downloads/PubMed2DB/titles.tsv` (see "Titles"). The
   metadata YAML records the export URL as the source. The parent's memory is dominated by the set
   of every DOI and PMCID, built while looking for shared identifiers (below).
2. `generate_pubmed_compendia` streams the shards straight into `write_compendium()`, one record at
   a time in a single process: a record *is* a clique, so there is no `glom()` and no global labels
   dictionary (the old rule peaked at 126 GiB holding both). `write_compendium()` is the bottleneck
   here, so parsing ahead in worker processes would save little time and cost a parsed shard's worth
   of memory per worker.

Measured locally on shard 0 of 2026sep26 (5,252,405 records, about an eighth of the export), pass
1 took 31 s and peaked at 1.27 GB, nearly all of it the set of 5.7M DOIs and PMCIDs (~210 bytes
each), so ~10 GB for the whole export. Pass 2 took 102 s (~51k cliques/s) at 0.10 GB, which does not
grow with the corpus, plus the ~3 GB every compendium rule spends loading the common UberGraph
files. Pass 2 only stays flat because the synonym, description and property lookups don't store
misses (`tests/node/test_lookups_do_not_grow.py`); before that was fixed it grew by ~2 KB per
clique, which would have been ~80 GB here. The rule sizes in `publications.snakefile` and
`slurm/README.md` come from these numbers; replace them with the first cluster benchmark.

### Identifiers shared by more than one PMID

PubMed publishes DOIs and PMCIDs as supplied, so the same DOI occasionally appears on several
PMIDs. Two cliques must never share an identifier, so pass 1 writes
`intermediate/publications/concords/shared_identifiers.tsv` (`identifier\twinner_pmid\tn_records`),
naming the **lowest PMID** that carries each shared identifier, and pass 2 keeps the identifier in
that clique only, in that PMID's own spelling. The file doubles as a data-quality report of
ambiguous identifiers.

**What counts as the same identifier.** Two records share an identifier when their
`shared_identifier_key()`s match, across the whole export. That compares a DOI case-insensitively,
since DOIs are case-insensitive and PubMed passes on whatever case the publisher supplied
(`doi:10.1039/C4BM00222A` on PMID:26146547, `doi:10.1039/c4bm00222a` on PMID:26214188). Compared
exactly, both PMIDs would keep their spelling, and Node Normalization, which looks CURIEs up
case-insensitively, would resolve both spellings to only one of the two cliques. A PubMed Central
id is compared as-is. The key is also what
`shared_identifiers.tsv` lists, so its DOIs are lower-cased.

**Why the lowest PMID.** The PMIDs sharing a DOI are separate citations, not versions of one record:
pubmed2db already keeps only the latest version of each PMID. So "most recent" is not "most
correct".
[`shared_identifiers/characterize_shared_identifiers.py`](shared_identifiers/characterize_shared_identifiers.py)
classifies every shared identifier by the records carrying it. Over shard 0 of 2026sep26 (5,252,405
records; [`summary.json`](shared_identifiers/summary.json) has examples, and
[`shared_identifiers.csv`](shared_identifiers/shared_identifiers.csv) every row):

| Kind | Shared DOIs | Lowest PMID earliest published | Highest PMID is the author's reply |
| --- | ---: | ---: | ---: |
| correspondence: every record a `Letter` or `Comment` | 407 | 407 | 141 |
| same title: one article indexed twice, a reissued review | 112 | 110 | 0 |
| other: one DOI for a symposium or proceedings, or a mistake | 239 | 238 | 0 |
| **all** | **758** | **755** | **141** |

- **Correspondence** is the commonest case: a journal publishes several letters on one article, and
  the author's reply, under one DOI, and PubMed indexes each as its own PMID
  (`doi:10.1056/NEJMc1907009` is on PMIDs 31483975–31483978). No PMID owns the DOI. Taking the
  highest would give it to the reply in 141 of the 407.
- **Every record shares a title** in 112, mostly one article indexed twice, where either choice
  works. Ten are Cochrane reviews whose unversioned DOI sits on each PMID the review was published
  under (`doi:10.1002/14651858.cd000036` is on a 2000 and a 2001 version). These are the one case
  where the highest PMID is the newer version. Babel does not special-case them.
- **The rest** mix several articles published under one DOI, such as the papers of a symposium,
  with unrelated articles given the same DOI by mistake. The PMID can't say which article the DOI
  belongs to. The first published is the likeliest owner.

The lowest PMID was published first in 755 of 758 cases (ties counted). Lowest is also what the old
`glom(unique_prefixes=[PMID])` did in effect: it silently *ignored* a concord that would have joined
two PMIDs, so the first PMID seen kept the identifier, and the XML was read in roughly PMID order.
The new code makes that choice independent of shard order. Shard 0 shows only identifiers shared
*within* one shard; re-run the script over a whole export for the cross-shard ones.

## Titles

Each PMID's label in the Publication compendium — and so its `preferred_name` — is its
`article_title` exactly as exported; an empty title gives no label. This is a deliberate change from
the XML era, when labels were read back from `titles.tsv`: a newline used to arrive as the two
characters `\n` and trailing whitespace was stripped by the loader, while now the label has a real
newline and keeps its whitespace. The new label is the exported text rather than an artifact of an
intermediate file. The XML parser also kept only the text before a title's first inline element
(ElementTree's `.text`): the released build that Node Normalization served on 2026-10-19 labels
[`PMID:35249155`](https://pubmed.ncbi.nlm.nih.gov/35249155/) "A comparison of water-gas shift
reaction on ZnO", where pubmed2db exports the whole title. Publication's synonyms file is empty
(names come from per-prefix synonym files, and PMID has none), so titles do not reach Name
Resolution either way.

What titles contain, from [`titles/characterize_titles.py`](titles/characterize_titles.py) over
shard 0 of 2026sep26 (5,252,405 records; examples in [`titles/counts.json`](titles/counts.json)):

| Shape | Titles | Notes |
| --- | ---: | --- |
| empty | 4,169 | No label. |
| trailing whitespace | 728 | Mostly a single space (`PMID:9245294`). |
| leading whitespace | 81 | Includes non-breaking and thin spaces, and whole titles wrapped in indentation. |
| newline | 110 | Line-wrapped titles (`PMID:30803192`) and flattened MathML (`PMID:35249155`). |
| backslash | 37 | Mostly LaTeX math. |
| other control | 18 | C1 characters from mis-decoded cp1252, e.g. `\x93smart\x94`. |
| tab, carriage return, whitespace-only | 0 | |

Some of these are formatting artifacts rather than content — MathML flattened into runs of
newlines and spaces, indentation around a whole title. Babel does not normalise them; collapsing
whitespace in labels would be a separate decision.

`titles.tsv` itself is not read by the build: it exists to diff titles between builds. Titles are
written through `escape_tsv_field()`, which escapes backslash, tab, newline and carriage return, so
every row has exactly two fields and the original can be recovered. The XML parser escaped only
newlines, so the one visible difference from an older `titles.tsv` is that backslashes are now
doubled. `tests/pipeline/test_publications.py` asserts the two-field shape over a whole export.

## Malformed DOIs

2026dec16 has 655 DOIs, of about 33 million, that `curie_format_problem()` rejects: 654 for a space
and one for a trailing `DEL` character. They are the same 655 that 2026nov08 and
2026dec07 had. No PubMed Central id is malformed in that sense. Until
[Babel#1112](https://github.com/NCATSTranslator/Babel/issues/1112) all of them were skipped, so
those PMIDs' cliques had no DOI. Now **436 are repaired and 219 are still skipped**, and both
numbers are in `intermediate/publications/concords/metadata.yaml` as
`repaired_malformed_article_ids` and `skipped_malformed_article_ids`.

### Why a table and not a rule

Repairs come from
[`input_data/pubmed_doi_repairs.yaml`](../../../input_data/pubmed_doi_repairs.yaml) (each malformed
doi CURIE mapped to the doi CURIEs it is repaired to; YAML because a malformed value can hold a tab
or a control character, which YAML writes as a visible escape such as `\x7F`), not from a rule such
as "delete the spaces", because no rule is reliable.
[`dois/characterize_dois.py`](dois/characterize_dois.py) streams the whole export, gives every
malformed DOI a shape, generates what each repair strategy would make of it, asks doi.org's handle
API whether the result is a registered DOI, and asks Crossref whether each repair names the same
article ([`dois/counts.json`](dois/counts.json) has the counts and examples,
[`dois/malformed_dois.csv`](dois/malformed_dois.csv) every candidate). On 2026-12-16, with most
answers reused from the lookup caches:

| Shape | Example | DOIs | Deleting the whitespace gives a registered DOI | Repaired |
| --- | --- | ---: | ---: | ---: |
| space beside `.`, `/`, `-` or `_` | `10.1126/science. 1134405` (`PMID:17124311`) | 362 | 256 | 247 |
| space between letters or digits | `10.3305/nutr hosp.v28in06.7011` | 253 | 34 | 178 |
| text, then a DOI | `EDN: XVYYSN 10.7868/S3034555326010025` | 14 | n/a | 3 |
| a DOI, then text | `10.1101/gr.214102. Article published online…` | 11 | 2 | 2 |
| two DOIs | `10.1001/archdermatol.2012.151a 10.1001/…151b` | 8 | 0 | 5 |
| `=` and a space (a quoted-printable line break) | `10.1097/01.mjt.00001= 32251.03275.3c` | 4 | 0 | 0 |
| not a DOI at all | `http://10 1097/AOG.0b013e318270444f` | 2 | n/a | 0 |
| a control character | `10.6002/ect.mesot2016.p112` + `DEL` | 1 | 1 | 1 |
| **all** | | **655** | **293** | **436** |

For comparison, doi.org knew 164 of 164 well-formed DOIs sampled from the same export. So:

- **Deleting the whitespace is right 71% of the time for the most regular shape and 13% for the
  next.** The misses are whole journal issues: 54 from *Acta Biomedica*
  (`10.23750/abm.v88i1 -S.6278`) and 28 from one issue of the *Journal of Bone and Joint Surgery*
  (`10.1302/0301-620x.82b2 .10847`), then 127 from the *Canadian Journal of Ophthalmology*
  (`10.3129/can j ophthalmol.06-108`) and 60 from *Nutrición Hospitalaria*. A rule would write 325
  DOIs that exist nowhere.
- **A space between two letters or digits often stood for a separator, not for nothing.** The
  *Canadian Journal of Ophthalmology*'s `10.3129/can j ophthalmol.i07-089` is
  `10.3129/can.j.ophthalmol.i07-089`, and the *Journal of Neurosurgery*'s
  `10.3171/jns.2004.101.supplement 3.0334` is `…supplement_3.0334`. So for that shape the script
  tries turning every such space into nothing, `.`, `_` or `-`, and repairs the value only when
  exactly one of the four is registered (two would be two different DOIs; none had two). That
  recovers 178 of the 253, all 127 *Canadian Journal of Ophthalmology* DOIs among them, against 32
  by deletion alone.
- **Cutting the value at the first space is worse, and looks better than it is.** It gives a
  registered DOI 54 times, most of them the *wrong* one: `10.1126/science. 1134405` becomes
  `10.1126/science`, which is the journal's own DOI. So no repair is ever made by truncating.
- **A DOI that survives the check is the right one.** A candidate made by deleting characters from
  the whole value is long and specific; it is only registered if the value really was that DOI with
  stray characters in it. Crossref confirms it: of the 436 repairs, Crossref holds 305, and all but
  one (which has no title) carry a title that agrees with the PubMed record's (one contains the
  other, or they are at least 80% alike; `crossref_title_match()`). Containment matters: PubMed
  prefixes a Science article with its section ("Neuroscience. The brain's dark energy.") and appends
  a quiz's diagnosis; five titles like these would fail a plain similarity test. Crossref doesn't
  hold the other 129 (107 of them `10.3760/cma.…`, the Chinese Medical Association's), which are
  registered elsewhere, so it can't check them.
- **What is left can't be repaired from the value alone.** *Nutrición Hospitalaria*'s registered
  DOIs follow another scheme (`10.3305/nh.2013.28.6.6816` exists, while
  `10.3305/nutr hosp.v28in06.6816` is registered in no spelling), and *Acta Biomedica*'s and that
  JBJS issue's give no registered DOI however their spaces are read. A Crossref title search can't
  stand in for them: it returns same-titled articles from other issues (`PMID:10755418` comes back
  as two other JBJS articles).

The table therefore holds a repair only when doi.org confirms it, Crossref doesn't name another
article for it, **and no other PMID in the export already carries that DOI**. A shared DOI stays on
the lowest PMID (see above), so repairing `PMID:22710516`'s `…519a 10.1001/archoto.2012.519b` in
full would take `…519b` away from `PMID:23753705`, which has it cleanly. 16 values have a registered
candidate that the guard holds back, and 14 of them have no other and stay skipped. For a value
holding two DOIs, each is kept if it passes on its own, which is why `PMID:23752222` gets `…151a`
and not the unregistered `…151b`.

A row is keyed by the malformed DOI alone, so the build repairs it on every PMID that carries it,
and the guard is applied once per malformed DOI: "other" means other than all of those PMIDs. Two
malformed DOIs are on two PMIDs each (`10.3760/cma. j. issn.2095-4352. 2014. 12.018` on
`PMID:25476091` and `PMID:25591444`), and their repairs become DOIs those PMIDs share, kept on the
lower like any other shared DOI. `tests/pipeline/test_publications.py` checks the guard against the
pinned export.

### Keeping the table current

The table is generated: don't edit it by hand, and `load_doi_repairs()` refuses a row that couldn't
do what it appears to (the wrong shape, a key that isn't malformed, a repair that is). Regenerate
it, with `counts.json` and the CSV, whenever `pubmed2db_version` moves:

```shell
uv run python docs/sources/PubMed/dois/characterize_dois.py
```

That takes about a minute for the two passes over the export, plus a second per lookup not yet
cached in `babel_downloads/PubMed2DB/doi_lookups/` (about 1,500 to doi.org and 450 to Crossref from
cold). Read any Crossref veto it prints: the title test has been tuned on one export only.
`tests/pipeline/test_publications.py` fails when the pinned export's repaired and skipped counts
differ from `counts.json`, which is the reminder.

A stale table is harmless rather than wrong. A row for a DOI PubMed has since corrected never
matches, and a new export's new malformed DOIs are skipped, as all of them used to be, until the
table is regenerated. Some of the 219 will move on their own: the ten `EDN: … 10.7868/…` DOIs are
from 2026 and were not registered yet on the day they were checked. Recovering the rest, and leads
for doing so, is [Babel#1197](https://github.com/NCATSTranslator/Babel/issues/1197).

The table is meant to go away:
[pubmed2db#84](https://github.com/TranslatorSRI/pubmed2db/issues/84) asks pubmed2db to make these
repairs at export, and [Babel#1195](https://github.com/NCATSTranslator/Babel/issues/1195) lists
what to delete here once a pinned export does.

DOIs that are well-formed CURIEs but not DOIs (`doi:20026430`), and the PubMed Central ids that are
publisher article numbers, are a different problem:
[Babel#1111](https://github.com/NCATSTranslator/Babel/issues/1111).

## What a release changes

A pull request that moves the pin measures from the last pin, which may never have shipped. For the
release notes, compare the pinned export with the last *release* instead:

```shell
uv run python docs/sources/PubMed/release_comparison/compare_with_release.py --release 2026jul22 \
    --release-dir <a copy of 2026jul22's output directory>
```

2026jul22 is a Translator-only release, so it isn't in the public download directory the script
looks in by default: ask the maintainer for a copy.
[#1609](https://github.com/NCATSTranslator/Babel/issues/1609) tracks updating this once a newer
public release is out.

From 2026jul22, the last release built with Babel's own XML parser, to 2026dec16
([`counts.json`](release_comparison/counts.json)):

| Change | Count |
| --- | ---: |
| PMIDs added | 751,526 |
| PMIDs removed | 6,384 |
| PMIDs whose label was only the start of the title, and is now longer | 855,403 |
| PMIDs that had no label, and now have one | 64,102 |
| Malformed DOIs in the release, which published them as they were | 894 |

The label changes are explained in "Titles" and the DOIs in "Malformed DOIs".

## `PMC:` versus `PMCID:`

Every Babel release so far has written PubMed Central identifiers as `PMC:PMC1234567`, and
pubmed2db's data model 1 exports them that way, following Babel. (Its pre-1.0 exports 2026aug21 and
2026sep26 spelled them `PMCID:PMC1234567`, which Babel respelled while it read those.) The doubled
`PMC` is expected: PubMed's `ArticleId[@IdType="pmc"]` values already begin with `PMC`, and the PMC
team has confirmed that local ids keep it.

Which prefix Translator should use is still open:
[Babel#1044](https://github.com/NCATSTranslator/Babel/issues/1044) here,
[pubmed2db#33](https://github.com/TranslatorSRI/pubmed2db/issues/33) for the export, and
[biolink-model#1366](https://github.com/biolink/biolink-model/issues/1366) upstream. Until it is
settled Babel stays on `PMC:`:

- **Consumers already hold `PMC:` CURIEs.** Node Normalization resolves `PMC:PMC1234567` but
  returned `null` for `PMCID:PMC1234567` on 2026-10-19. Switching would rename ~12M CURIEs, and
  rename them back if the answer is `PMC:`.
- **Biolink registers `PMC` on the type Babel uses.** Biolink 4.4.3 and 4.4.5 register `PMC` on
  `biolink:Publication`, the type of every clique here, and `PMCID` only on
  `biolink:JournalArticle`. `PMC:` therefore needs no `extra_prefixes`, which a `PMCID:` would need
  to avoid being silently dropped by `create_node()`.

Neither spelling expands to a working URL with Biolink's prefix map
([#1044](https://github.com/NCATSTranslator/Babel/issues/1044) shows both), so that doesn't decide
it either way.

If the answer is `PMCID:`, pubmed2db will change the export with a **major** data model bump, which
Babel refuses until someone raises `PUBMED2DB_DATA_MODEL_MAJOR`. The change to make with it is in
that constant's comment: pass `extra_prefixes=["PMCID"]` to `write_compendium()` in
`generate_compendium()`.

## What was dropped

The XML parser also wrote `babel_downloads/PubMed/statuses.jsonl.gz`, every `PubStatus` a PMID had
ever carried, as a placeholder for one day exposing whether a publication had been retracted
([#155](https://github.com/NCATSTranslator/Babel/issues/155)). Nothing ever read it and pubmed2db
does not export statuses, so it is gone. The idea — a per-version status such as "Retracted" or
"Updated" — is tracked as [Babel#1049](https://github.com/NCATSTranslator/Babel/issues/1049) and
[pubmed2db#45](https://github.com/TranslatorSRI/pubmed2db/issues/45), which links the old code.
