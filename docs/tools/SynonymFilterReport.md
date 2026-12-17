# Synonym filter report

```bash
uv run babel-synonym-filter-report --build-dir <build> --out <dir>
```

Answers: **what would [`input_data/obsolete_synonyms.yaml`](../../input_data/obsolete_synonyms.yaml)
remove from this build?**

`SynonymFilter` ([`src/synonyms/filter.py`](../../src/synonyms/filter.py)) takes outdated names out
of Babel's output as a build writes it. The build log records each match, one warning at a time,
which is no way to review an entry. This tool reads a finished build and reports, for the filter
file as it stands in your checkout, every name each entry would remove and what becomes of the
cliques that carried them. Run it before adding or changing an entry, and read `names.tsv`. A
pattern that is slightly too broad is obvious there and invisible anywhere else: `cretin` is in
"secretin", `mental retardation` in "developmental retardation", `dwarf` in "dwarf tapeworm".

Run it over a build made *without* the entries you are measuring. It reads the build's exports,
which are written after the filter has run: a filtered label is already blank in `Node` and a
filtered name is already missing from `Synonyms`, so on a build made with an entry in place the
report sees only that entry's `hidden` cliques, whose labels the compendium keeps. The 2026jul22
counts below undercount the mongolism entry for this reason, since that build already removed the
exact label "mongolism". Reading the labels and synonyms from before the filter (the build's
intermediate `labels` and `synonyms` files) would lift this limit.

## What the filter does to a clique

Every clique the filter touches gets one of three outcomes (`clique_outcome()` in
[`src/synonyms/report.py`](../../src/synonyms/report.py)):

| Outcome | What happened | In the build's output |
|---|---|---|
| `names_removed` | Some names are filtered; the preferred name isn't. | The names are gone from the synonym file, and any identifier whose label was one has an empty label. |
| `renamed` | The preferred name is filtered, and another identifier has a label that isn't. | As above, and that label becomes the preferred name. |
| `hidden` | Every label the clique has is filtered. | The compendium keeps the labels and the preferred name. The clique has no document in the synonym file. |

A hidden clique is one no source calls anything else, such as
[`MONDO:0007479`](http://purl.obolibrary.org/obo/MONDO_0007479) "dwarfism, Levi type". Blanking its
labels would leave Node Normalization returning an identifier with no name, so the compendium keeps
them; leaving it out of the synonym file means Name Resolver doesn't offer it. A clique is hidden
even when some of its synonyms survive, because a synonym file's preferred name is always a label,
and a synonym may be a related or narrower term. Each compendium's metadata counts its hidden
cliques as `cliques_hidden_from_synonyms`.

The hidden cliques are the ones only a source can bring back, by renaming the term. `cliques.tsv`
lists them, with `names_kept` showing which have another name ready.

## Usage

`--build-dir` is a build directory, the one that holds `duckdb/parquet/filename=<Compendium>/`. The
tool reads three of the build's Parquet exports for each compendium: `Synonyms` (the names in the
synonym file), and `Node` joined through `Edge` (each clique's labels). It skips a compendium whose
Biolink types no filter entry is scoped to, and says so. `--filter-file` reports on a file other
than this checkout's.

It writes three tab-separated files to `--out`, sorted so that two runs diff cleanly:

- `entries.tsv`: one row per filter entry, in the file's order: names removed, and cliques touched,
  renamed and hidden. A clique two entries touch counts under both.
- `cliques.tsv`: one row per touched clique: its outcome, the entries that matched, and how many
  labels and names it loses and keeps.
- `names.tsv`: every name taken out of a synonym file, the entry that took it, and whether it is
  also an identifier's label.

The report predicts; it doesn't replay the build. It gives the outcome `write_compendium()` would
reach, not a renamed clique's new preferred name, which depends on label order the exports don't
keep. It asks the same `SynonymFilter` the build uses, so the two can't disagree about a name.

## What the current file removes

[`synonym-filter-report-2026jul22/`](synonym-filter-report-2026jul22/) holds `entries.tsv` and
`cliques.tsv` from running the tool over the 2026jul22 build's exports. Scanning Disease and
PhenotypicFeature, the five entries remove 3,763 names from 1,024 cliques: 731 lose names only, 11
are renamed and 282 are hidden.

| Entry | Names removed | Cliques | Renamed | Hidden |
|---|---|---|---|---|
| mongolism, mongoloid | 14 | 5 | 0 | 1 |
| Mongolian spot | 16 | 2 | 1 | 0 |
| dwarf, dwarfism | 898 | 237 | 7 | 122 |
| moon face | 14 | 4 | 1 | 0 |
| mental retardation | 2,821 | 785 | 4 | 161 |

Of the hidden cliques, 197 are led by a UMLS identifier and 80 by a MONDO one, and 39 have a
synonym the filter leaves.

## Measuring a CURIE blocklist

```bash
uv run babel-synonym-filter-report --build-dir <build> --out <dir> --blocklist <file>
```

Name Resolver has been kept clean by deleting a list of CURIEs from each index after loading it.
Most of those CURIEs were blocked to hide a single outdated name, which the filter now removes by
itself ([#738](https://github.com/NCATSTranslator/Babel/issues/738)). `--blocklist` measures such a
list against the build, to show which entries the filter has made unnecessary.

The file is either YAML with a `block:` mapping from CURIE to `label` and `include_subclasses`
(true unless stated), or a text file with one CURIE per line. Each YAML entry is expanded to its
subclasses from UberGraph, so this option needs the network. Only subclasses in the entry's own
ontology are kept, and only MONDO, HP and the other ontologies UberGraph holds are expanded. A text
list is taken as already expanded. Expanding from today's ontologies matters: a list expanded once
goes out of date as terms are added below its entries, and nothing reports the ones it misses.

Two more files are written:

- `blocklist.tsv`: one row per entry: how many CURIEs it expands to, how many the build has, how
  many are in a clique led by another identifier (`not_leader`), and its cliques by outcome.
- `blocklist_curies.tsv`: one row per blocked CURIE: its clique and that clique's outcome, `absent`
  if the build has no such CURIE, or `untouched` if the filter removes nothing from its clique.

An entry whose cliques all come out `names_removed`, `renamed` or `hidden` no longer needs blocking.
One that comes out `untouched` was either blocked only as a subclass of a term with an outdated
name, or blocked for what the concept is, which no synonym filter can answer.

A blocklist is the caller's file. Don't commit one here, or the files this option writes from it.
