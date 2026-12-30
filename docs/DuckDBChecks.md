# DuckDB checks

A DuckDB check is an SQL query over a finished build's Parquet tables plus the result it should
have. Each one is a YAML file in `src/reports/duckdb_checks/`. Rule `run_duckdb_checks` runs every
file there after the DuckDB export, and rule `assert_duckdb_checks_pass` fails the build if any
check misses its expectation. To add an audit, add a file: you don't need a new rule, report
function or archive entry.

Use one for any question about the built output that one query can answer: "no clique should …",
"at least N identifiers should …", or "how many cliques …, by compendium?". Audits that need more
than a row-count criterion still get their own rule. The duplicate-clique-leader gate is one: it
compares its report row by row with an allowlist
(`input_data/known_duplicate_clique_leaders.tsv`).

## Finding a check

A check's YAML file is the only place that describes it, so there is no list of checks here to fall
out of date. Read the files in `src/reports/duckdb_checks/`, or print what they say:

```bash
uv run babel-duckdb-checks --list
```

Do that before writing a new check, in case an existing one already asks the question or could with
a small change.

## Writing a check

```yaml
description: >
  What the query finds, and why it matters. Shown when the check fails, so say what to look at.
issue: https://github.com/NCATSTranslator/Babel/issues/N   # optional
sql: |
  SELECT filename, curie, taxa
  FROM Node
  WHERE curie_prefix = 'MONDO' AND len(taxa) > 0
expect:
  min_rows: 20000
```

The check's name is the file name without `.yaml`. A query can read six views, each named after its
table in [`DataFormats.md`](DataFormats.md#duckdb-and-parquet-exports). Five hold the build's
output: `Node`, `Clique`, `Edge`, `Synonyms` and `Conflation`. Each of these covers every
compendium's (or conflation's) file of that name and adds a `filename` column naming it (`Disease`,
`GeneProtein`, …). A clique's own taxa are in `Clique.taxa`. `Node` has no `clique_leader`, so to
get from a clique to its identifiers' labels or taxa, join `Edge` to `Node` on both `curie` and
`filename`, keeping `Edge.conflation = 'None'`, but see "Keeping a check cheap" before joining them
across every compendium.

The sixth, `Concord`, holds the cross-references the compendia were built from, one row per concord
row (`subj`, `pred`, `obj`). Its `filename` is the full path of the concord file, not a compendium's
name: `regexp_replace(filename, '^.*/intermediate/', '')` shortens it to `disease/concords/HP`. Use
it to ask about what a source said, and the other five to ask what the build made of it: cliques
merge transitively, so a concord row can't say which identifiers share a clique.

A query can also call `is_publication(curie)`, which is true for a PMID, PMC, PMCID or doi and for a
paper's address at doi.org, PubMed or PubMed Central. It is
`src/utils/publication_prefixes.py`'s definition, made a DuckDB macro by `_register_macros()` in
`src/reports/duckdb_checks.py`. Do the same for any other definition a check shares with the
pipeline, so that the two can't come to disagree.

`expect` takes one of four forms:

| `expect` | Passes when the query returns |
|---|---|
| `report` | anything; the result is recorded but not judged |
| `{rows: N}` | exactly N rows (`{rows: 0}` for "this must never happen") |
| `{min_rows: N}` | at least N rows |
| `{max_rows: N}` | at most N rows |

Because the YAML is the only description, and is what a failed build prints:

- **Make the first sentence of `description` say what a returned row is,** on its own.
- **Put the reason for the bound in `description` too,** with what an earlier build returned if that
  is what it rests on, and what to do about a failure.
- **Name a check elsewhere, but don't describe it there.** A source's README can say which checks
  watch that source. It shouldn't repeat their bounds or say how many there are.

Start an audit as `report` when you don't yet know its normal level, then give it a bound once a
build shows what normal is. A bound that a release legitimately moves past should be changed in the
same PR as the change that moves it, with the reason in `description`.

To accept a row for now that a `{rows: 0}` check would fail on, exclude it by name in the check's
`WHERE`, with a comment linking the issue that accepts it, and remove the condition when the issue
is fixed. A check that collects more than a few of these needs an allowlist and a rule of its own,
as the duplicate clique leaders have.

Keep the result small when you can: aggregate (`GROUP BY` with a `count(*)` and a few examples)
rather than returning every matching row. A `{min_rows: N}` check has to return rows to count them,
so its TSV is as big as N.

## Keeping a check cheap

Every check runs under the same limits, in the build and in `babel-duckdb-checks`:
`CHECKS_DUCKDB_CONFIG` and `CHECK_TIME_LIMIT_SECONDS` in `src/reports/duckdb_checks.py`. DuckDB gets
a 16G `memory_limit`, one thread, and at most 50GB of spill to disk. A query that needs more spill
fails with DuckDB's out-of-memory error, and one still running after 30 minutes is interrupted.
Either fails the build, naming the check. The limits are there so that an expensive query fails
quickly instead of filling the cluster's shared scratch space or running until SLURM kills the job.

So write a check as a scan, or a join of small things, not a join of two whole tables. `Edge` and
`Node` each have a row per identifier, hundreds of millions in Gene and Protein. The first
`mixed_taxa_cliques` joined them to work out each clique's taxa. Over 2025dec11 read over HTTP, it
ran out of memory under DuckDB's defaults, and under these settings without the spill cap it
spilled 57 GB in half an hour and was still growing when it was stopped. Reading `Clique.taxa`
answers the same question with a scan. When a check needs a value that only a join provides, export
the value instead, as `Clique.taxa` was.

Test labels with a pattern after the join, not in a `WHERE`. DuckDB moves a `WHERE` condition on
`Node.label` down to the scan, so it runs the pattern over every label in the build, even when the
join keeps a few thousand of them. In a `FILTER` on the final aggregate, it runs only on the rows
the join kept: that took one check over 2026jul22 from 117 seconds to 36, with the same result
([#1395](https://github.com/NCATSTranslator/Babel/pull/1395),
`chebi_polymers_merged_with_other_sources_molecules`).

To reproduce the 57 GB, check out commit `7547501d`, which has the join and no spill cap, and run
the command below. Watch the free space on the disk holding `babel_downloads/tmp`, and stop the run
with Ctrl-C, which lets DuckDB delete its spill files:

```bash
uv run babel-duckdb-checks 2025dec11 --check mixed_taxa_cliques --out data/duckdb-checks/2025dec11
```

## What the build writes

`run_duckdb_checks` writes `reports/duckdb/checks/<name>.tsv` (the full result) for each check, and
`reports/duckdb/checks/summary.json`: per check, its description, issue, expectation, row count,
whether it passed and its first 20 rows. `assert_duckdb_checks_pass` reads the summary and raises
on every failed check at once; otherwise it writes `reports/duckdb/checks.checked`. These are two
rules so that a failed build still has every check's results on disk to read. The summary is
archived with each release (`releases/ARTIFACTS.md`). The per-check TSVs are not.

A check whose SQL errors (a misspelt column, a table that doesn't exist) fails `run_duckdb_checks`
itself. `tests/reports/test_duckdb_checks.py` runs every committed check against a small Parquet
tree written by the build's own exporters, so such errors show up in CI rather than at the end of a
build.

## Running the checks over another build

`babel-duckdb-checks` runs the same checks over a build that already exists: a published build read
in place from stars.renci.org, or a local copy. Use it to try a new check on real data before
committing it, to see what normal looks like before giving a report-only check a bound, and to
compare two releases:

```bash
uv run babel-duckdb-checks 2025dec11 --out data/duckdb-checks/2025dec11
uv run babel-duckdb-checks <build dir> --check mixed_taxa_cliques --out data/duckdb-checks/<build>
```

[`tools/DuckDBChecks.md`](tools/DuckDBChecks.md) covers its arguments and output. Two things make an
older build's results differ from a current one's for reasons other than the data:

- **Older schemas.** 2025dec11's `Node` has no `curie_prefix` (use `starts_with(curie, 'MONDO:')`
  there) and its Disease and PhenotypicFeature identifiers carry no taxa, so a check can bind on one
  build and not another. The tool reports such a check as an error and runs the rest.
  [#1609](https://github.com/NCATSTranslator/Babel/issues/1609) tracks updating this once a newer
  public release is out.
- **Partial copies.** A check over a download that lacks some compendia's `Node.parquet` counts
  nothing from them. The tool names every compendium that has some of `Clique`, `Edge` and `Node`
  but not all three, so a zero over those isn't taken for a clean result. It can't name a compendium
  with none of them.
