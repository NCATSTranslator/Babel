# DuckDB checks

```bash
uv run babel-duckdb-checks <build> --out <dir> [--check NAME ...]
```

Answers: **what do the build's DuckDB checks say about this earlier or published build?**

Rule `run_duckdb_checks` runs every check in `src/reports/duckdb_checks/` at the end of a build
([`../DuckDBChecks.md`](../DuckDBChecks.md)). This tool runs the same checks, with the same code
(`src/reports/duckdb_checks.py`), over a build that already exists. Run it:

- to try a new check on real data before committing it, since CI runs checks only over a tiny
  fixture tree;
- to see what a report-only check returns on a real build before giving it a bound;
- to compare a release with the one before it.

## Usage

`<build>` is one of:

- a published build's name, such as `2025dec11`, read in place from
  `https://stars.renci.org/var/babel/<build>/duckdb/parquet/`. Only public builds are published, so
  a build missing from <https://stars.renci.org/var/babel/> has to be read from a copy;
- a local build directory, its `duckdb/` directory, or the `duckdb/parquet/` directory itself;
- the URL of any other `duckdb/parquet/` directory listing.

A name that is also a local path is read as the path. `--check NAME` (repeatable) runs only the
named checks; the default is every check.

Checks run under the build's DuckDB settings, `CHECKS_DUCKDB_CONFIG` in
`src/reports/duckdb_checks.py`: a 16G `memory_limit` and one thread, under which the largest join
spills to disk rather than growing. `--memory-limit` and `--threads` override them. Raise both
together: under DuckDB's own defaults (80% of RAM, a thread per core), `mixed_taxa_cliques` ran out
of memory over 2025dec11 read over HTTP.

HTTP has no directory globbing, so a URL's listing is crawled first
(`src/utils/directory_listing.py`). DuckDB then fetches only the columns and row groups each query
needs, so nothing is downloaded whole.

## Output

`--out` gets the same files the build writes to `reports/duckdb/checks/`: one `<check>.tsv` per
check and `summary.json`. It also gets `inputs.json`, which records the source, every Parquet file
read and the compendia missing a table. The tool prints one line per check and exits 1 if any check
failed or errored:

```text
# no Node.parquet for 7 compendia: GrossAnatomicalStructure, MacromolecularComplex, MolecularActivity, Pathway, Protein, Publication, umls
check   rows    expect  result
mixed_taxa_cliques      0       "report"        ok
mondo_ids_have_taxa     0       {"min_rows": 20000}     FAILED
```

That run was over an incomplete local copy of 2026jul22. Two kinds of line are about the input,
not the data:

- **`# no Node.parquet for N compendia`** — a compendium (a `filename=` partition with a
  `Clique.parquet`) without `Node.parquet` or `Edge.parquet`. Every compendium a build exports has
  all three, so this means a partial copy. A check still runs over it, but counts nothing from those
  compendia, so a zero there isn't a clean result.
- **`ERROR: …`** — the check's query failed, usually because an older build's schema lacks a column
  the check reads (2025dec11's `Node` has no `curie_prefix`) or because the build has no file of a
  table it reads (2025dec11 publishes no `Conflation.parquet`). The build itself stops at such an
  error, because there it means a broken check; here it is reported and the other checks run.
