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

The check's name is the file name without `.yaml`. A query can read five views, one per table in
[`DataFormats.md`](DataFormats.md#duckdb-and-parquet-exports): `Node`, `Clique`, `Edge`, `Synonyms`
and `Conflation`. Each view covers every compendium's (or conflation's) file of that name and adds
a `filename` column naming it (`Disease`, `GeneProtein`, …). A clique's own taxa are in
`Clique.taxa`. `Node` has no `clique_leader`, so to get from a clique to its identifiers' labels or
taxa, join `Edge` to `Node` on both `curie` and `filename`, keeping `Edge.conflation = 'None'`, but
see "Keeping a check cheap" before joining them across every compendium.

`expect` takes one of four forms:

| `expect` | Passes when the query returns |
|---|---|
| `report` | anything; the result is recorded but not judged |
| `{rows: N}` | exactly N rows (`{rows: 0}` for "this must never happen") |
| `{min_rows: N}` | at least N rows |
| `{max_rows: N}` | at most N rows |

Start an audit as `report` when you don't yet know its normal level, then give it a bound once a
build shows what normal is. A bound that a release legitimately moves past should be changed in the
same PR as the change that moves it, with the reason in `description`.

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
- **Partial copies.** A check over a download that lacks some compendia's `Node.parquet` counts
  nothing from them. The tool names every compendium that has some of `Clique`, `Edge` and `Node`
  but not all three, so a zero over those isn't taken for a clean result. It can't name a compendium
  with none of them.

## Current checks

- `mixed_taxa_cliques`, report-only: cliques with more than one taxon in `Clique.taxa`, by
  compendium and set of taxa. This became possible once MONDO identifiers got taxa
  ([#1305](https://github.com/NCATSTranslator/Babel/pull/1305)). A MONDO human disease merged with
  an MP term would carry human and Mammalia, which is legitimate; two unrelated species in one
  clique is not. Builds exported before `Clique.taxa` existed, 2026jul22 among them, can't run it.
- `disease_cliques_have_one_taxon`, exactly 0 rows: the same question for `Disease` and
  `PhenotypicFeature` only, where a local `disease` build with MONDO taxa had no such clique. Its
  description says which combinations could be legitimate and how to allow one. The other compendia
  stay report-only until a full build has counted them
  ([#1314](https://github.com/NCATSTranslator/Babel/issues/1314)).
- `mondo_ids_have_taxa`, at least 20,000 rows: MONDO identifiers with a taxon in the compendia,
  which catches a MONDO taxa file that never reached the build (`docs/sources/MONDO/README.md`,
  "Taxa").
- `chebi_polymers_merged_with_chebi_compounds`, at most 20 rows: cliques holding a ChEBI record
  named as a polymer and one that isn't, which is what a polymer with its repeat unit's InChIKey
  causes ([#1394](https://github.com/NCATSTranslator/Babel/issues/1394)). 2026jul22, built before
  that was fixed, has 52. The fix separates all but four, and a row in
  `input_data/chemical_badxrefs.txt` separates poly(vinylpyrrolidone). The other three,
  poly(isoprene), poly(glycolic acid) and poly(methacrylic acid), have no InChIKey, and join their
  monomers through another source's mapping.
- `chebi_polymers_merged_with_other_sources_molecules`, report-only: ChEBI records named as a
  polymer that share a structure with another source's record that isn't, 48 in 2026jul22. Some are
  right, so read it for new rows ([`sources/CHEBI/README.md`](sources/CHEBI/README.md), "Polymers
  drawn as another substance").
