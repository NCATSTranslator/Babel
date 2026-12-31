# AGENTS.md

This file provides guidance to coding agents — Claude Code, Codex, Cursor, and others — when
working with code in this repository. It is the canonical, agent-agnostic instruction file.

## Directory-scoped instructions

Some directories have their own `AGENTS.md` for that area: read the one nearest the files you are
working on, which most coding agents do by default. They live in the directories below;
[`docs/AgentInstructions.md`](docs/AgentInstructions.md) covers adding one, and why there are no
`CLAUDE.md` files.

- `tests/` — how to write a test once you know where it goes.
- `src/datahandlers/` — code-level conventions for the data-source handlers.
- `src/tools/` (plus `src/tools/clique_diff/`, `src/tools/overused_xrefs/`, `src/tools/slurm/`,
  `src/tools/source_impact_report/`) — the "thin CLI frontend" convention and per-tool notes.
- `docs/sources/` — cross-cutting xref / source-data conventions.
- `docs/sources/DRUGBANK/` — DrugBank ingest gotchas (CC-0 vocabulary only, the UNII typing bridge).
- `docs/issues/` — answering a normalization report (also read it before starting one; see below).
- `input_data/manual_concords/` — how each manual concord file is read, and what a row really
  merges. This one is a pointer to the directory's `README.md`, since curators read the guide too.

## Project Overview

GitHub repository: <https://github.com/NCATSTranslator/Babel>

Babel is the Biomedical Data Translator's identifier normalization system. It creates "cliques" —
equivalence sets of identifiers across biomedical vocabularies (e.g., recognizing that MESH:D014867
and DRUGBANK:DB09145 both refer to water). Output is consumed by Node Normalization and Name
Resolver services.

## Scratch space: use `data/`

`data/` is a gitignored scratch directory — put ad hoc files there (one-off downloads, build
comparisons, extracted intermediates, reports). Prefer it over `/tmp`: it survives across sessions,
so a later investigation can reuse an earlier one's outputs. Never write scratch files into the
repository root, `input_data/`, or `docs/`.

- **Work in a descriptively named subdirectory** (`data/clique-diff/`, `data/branch-mp/`), not
  loose files at the top level — the name is often the only record of what's inside.
- **When outputs are worth keeping**, put a short untracked `README.md` *inside that
  subdirectory*: what produced them, from which build or inputs, and what they're good for. Nothing
  else needs cataloguing. Don't add a top-level `data/README.md`; the only tracked file is the
  force-added `data/.gitkeep`, which keeps the directory in every checkout.
- **Everything here is disposable.** Delete a subdirectory once it's clearly no longer needed, and
  expect the maintainer to clear `data/` whenever disk runs low. Anything that must last — an
  analysis a parsing decision rests on, a report — belongs in a committed script or doc (see
  Debugging), not only in `data/`.

`babel_downloads/` and `babel_outputs/` (also gitignored) are cleared less often and are the place
for pipeline downloads and partial builds. Local runs reuse existing downloads so testing a change
doesn't re-fetch every source; full runs on the HPC start from scratch to pick up the latest
upstream files. So don't copy pipeline downloads into `data/` — use `babel_downloads/` — and don't
assume a local download is current. A developer tool's cache of upstream lookups that outlives one
build can live there too, beside the download it is about (`PubMed2DB/doi_lookups/`), so it is not
lost when `data/` is cleared.

## Key Commands

### Running the Pipeline

```bash
uv run snakemake --cores N                # Full pipeline (~500GB RAM)
uv run snakemake --cores 1 anatomy        # Single semantic type target
uv run snakemake --cores 1 chemical
```

### Testing

```bash
uv run pytest -m unit -q               # Unit tests only (CI default)
uv run pytest --network                # Include network tests
uv run pytest --all                    # Run every test
uv run pytest -n auto --no-cov         # Parallel; coverage off under xdist (tests/README.md)
```

Tests use four marks (`unit`/`network`/`slow`/`pipeline`); network and pipeline tests are skipped
by default. See `tests/README.md` for the full taxonomy and where to add a new test.

Memory-hungry tests also carry a parametrized `min_memory_gb(n)` guard (registered in
`pyproject.toml`, enforced in the top-level `conftest.py`) that auto-skips them on machines with
less than `n` GiB of RAM — an in-memory RDF store can need 8-10x a dump's on-disk size. Size a new
rule's `mem=` or a test's `min_memory_gb` empirically with
`src/tools/memory/estimate_rdf_load_memory.py` (see `docs/tools/Memory.md`). The two are rounded in
opposite directions: a rule's estimate is converted from GiB to decimal GB and rounded *up* to a
bucket, with a `# mem estimate:` comment for the next sizing pass to replace, while a guard stays at
the estimate itself.

- `docs/Testing.md` — testing strategy: cadence per environment (per-PR, nightly, weekly,
  pre-release), GitHub Actions vs HPC self-hosted runner trade-offs, and other strategies.

### Linting (all four checked in CI on PRs)

Ruff (`check` and `format`), `snakefmt`, and `rumdl`. The local check and auto-fix command for
each is in [`CONTRIBUTING.md`](CONTRIBUTING.md) ("Contributing source code"); `uv run rumdl fmt .`
rewraps Markdown to fit.

### Configuration

- Line length is 120 for both Python (ruff) and Snakemake (snakefmt). Markdown (`rumdl`,
  rule `MD013`) wraps at 100 instead, though tables are exempt. All three are set in
  `pyproject.toml`.
- Main config: `config.yaml` (directory paths, version strings, prefix lists per semantic type).
- `UMLS_API_KEY` environment variable required for UMLS/RxNorm downloads.
- `compendium_directories` in `config.yaml` maps Python compendium names to the Snakemake
  intermediate directory names when they differ (e.g., `diseasephenotype → disease`,
  `processactivitypathway → process`). Update this when adding a new semantic type whose
  directory name doesn't match its Python module name.
- Every prefix in a `*_ids` list in `config.yaml` (e.g. `gene_ids`) needs a rule whose output is
  `<intermediate_directory>/<type>/ids/<prefix>`. `check_id_prefix_rules()` in
  `src/snakefiles/util.py` enforces this when Snakemake loads the workflow; it must stay the last
  statement of the top-level `Snakefile`, since it can only see rules defined before it runs. A new
  semantic type's `*_ids` list needs an entry in `ID_PREFIX_LISTS` there.

## Architecture

[`docs/Architecture.md`](docs/Architecture.md) is the full tour: the two-phase pipeline (data
collection → compendium building), the `src/` layout, the core data structures (concord files,
compendium JSONL), and the factory / `glom()` / `TSVSQLiteLoader` / Biolink patterns. Read it
before making structural changes. The notes below are the ones worth having in front of you every
session.

### Biolink Model Usage

[`docs/BiolinkModel.md`](docs/BiolinkModel.md) is the overview of what Babel takes from the model.
The rules for code that uses it:

The Biolink Model version is set in `config.yaml` — read it via `get_config()["biolink_version"]`
rather than hard-coding a version — and feeds both `NodeFactory` and `get_biolink_model_toolkit()`.
That helper takes the version as a **required** argument, and the version is a git ref used as is: a
release tag with its `v` (`v4.6.0`) or a full commit SHA. To check whether a prefix is registered
for a Biolink class — the check that decides whether `NodeFactory.create_node()` keeps or silently
drops a CURIE — use `get_biolink_model_toolkit(version).get_element(<class>).id_prefixes`.

The model files for that version are vendored in `input_data/biolink_model/`, and both helpers read
them, so a build and the unit tests never fetch the Biolink Model. Never edit them, or
`biolink_version`, by hand: `uv run babel-refresh-biolink-model <version>` replaces both together
(`docs/tools/RefreshBiolinkModel.md`). Weekly network tests fail as soon as Biolink or bmt publishes
a newer release, so upgrades happen between builds rather than just before one.

Always use the mapped `biolink:`-prefixed class URI (`biolink:ChemicalEntity`), never the raw
element name (`chemical entity`); `get_element()` (no `.get()` method — see `get_prefixes()`'s
comment in `src/node.py`) and `get_ancestors()` return the mapped form. `src/prefixes.py` is the
canonical prefix-constant registry; its `id_prefixes` order in the Biolink Model drives which CURIE
`NodeFactory` picks as preferred. To resolve a CURIE to a URL use
`src/util.py:get_biolink_prefix_map()` (`converter.expand("EMAPA:0")`), not a hand-rolled map.
The node output schema is in `NodeFactory.create_node()`'s docstring in `src/node.py`.

Before moving `biolink_version`, compare every class's `id_prefixes`, and the prefix map, between
the two versions: `uv run python releases/scripts/compare_biolink_versions.py <old> <new>` does
both, and with `--icrdf` replays the information-content lookup too. A release can rename a prefix
Babel writes: v4.4.5 replaced `orphanet:<n>` with `ORDO:Orphanet_<n>`, which would have silently
dropped every Orphanet CURIE
([`docs/sources/Orphanet/README.md`](docs/sources/Orphanet/README.md)).

### Subsystem gotchas

- **Clique-building skeleton** — `glom_from_files()` in `src/model/cliques.py` (see its docstring
  for the three hooks); route a pipeline's `build_compendia` and
  `compute_cliques_for_impact_report` through the same wrapper so the impact report provably matches
  the build.
- **Concord row order is load-bearing** — `glom()`'s `unique_prefixes` keeps whichever CURIE of a
  restricted prefix it sees *first*, and a loser with no ids-file row is dropped outright.
  `build_sets()` sorts its output so this is reproducible; never reintroduce unordered iteration
  there. Before restricting a prefix, count what it makes compete — see step 3 of
  `docs/AddingNewSources.md`.
- **Reading a concord** — use `read_concords()` from `src/model/intermediates.py`, never
  `line.strip().split("\t")`: it raises on any row that isn't three non-empty, unpadded columns, so
  a handler whose source data carries stray whitespace must strip it *before writing* the row.
  `uv run babel-check-concords <build>/intermediate/` checks a whole build against the rule
  ([`docs/tools/CheckConcords.md`](docs/tools/CheckConcords.md)). To feed `glom()`, use
  `read_concord_pairs()`, which yields `(subject, object)` 2-tuples. Never build a list of 2-sets or
  2-lists, which costs 3–5× the memory, and stream the generator straight into `glom()` unless a
  filter needs the clique state or the whole file (see its docstring).
- **Malformed CURIEs fail the build** — `write_compendium()` collects every CURIE it writes that
  `curie_format_problem()` (`src/util.py`) rejects (whitespace, `|`, control characters, missing
  prefix or local ID), then raises once, listing them all. Fix the source that produced them; never
  catch the error. The check runs on the output because a concord alone can put a CURIE into a
  compendium (#1109).
- **Rules declare the config values they read** — every `config.yaml` value that a rule's `run:`
  block, or any Python it calls, reads must be among its `params:`, or a local build keeps stale
  output after an edit. `tests/test_config_rerun_params.py` traces each rule's code and names the
  ones that don't. Fix a failure by adding the param (`docs/AddingNewSources.md`, step 4); add to
  its `UNDECLARED_ON_PURPOSE` only when a rerun would be wrong or harmful.
- **`SynonymFilter`** (`src/synonyms/filter.py`) checks every label/synonym against
  `input_data/obsolete_synonyms.yaml` before it enters a compendium — see its docstring for the
  `action` field and the `should_suppress()` contract.
- **A UMLS CUI follows its MeSH descriptor** — `rule umls_mesh_ownership` reads the `ids/MESH` of
  the five pipelines that write both `ids/MESH` and `ids/UMLS`
  (`config.yaml: umls_mesh_owning_pipelines`) and gives each CUI whose descriptors exactly one of
  them claims to that pipeline (`umls.compute_mesh_owners()`); each of those pipelines' `*_umls_ids`
  rule then adds the CUIs it owns and drops the ones another pipeline owns, and its compendium rule
  skips concord pairs naming a CUI another pipeline owns. Gene's and process's CUIs have no owner
  (neither concords UMLS to MeSH). Where no pipeline claims a CUI's descriptors, the same rule gives
  it to chemicals if `chemicals/ids/DRUGBANK` lists its DrugBank ingredient
  (`umls.compute_drugbank_owners()`, `config.yaml: umls_drugbank_owning_pipelines`). The same file
  gives taxon every MeSH record with an NCBI Taxon registry number, so other compendia skip concord
  pairs naming one too; `mesh.write_ids()` leaves those records out of every other `ids/MESH`
  (#1240). Decide ownership in that one place: a pipeline deciding for itself drops CUIs no other
  pipeline adds. Changing a MeSH tree assignment (all five pipelines' are declared in
  `src/datahandlers/mesh/tree_numbers.py`) therefore moves CUIs.
  `docs/sources/UMLS/CuiFollowsMesh.md`; measure a change with
  `docs/sources/UMLS/cui-follows-mesh/scripts/replay_mesh_ownership.py` before a build. That rule
  also waits for `rule check_umls_mesh_skew`, which fails the build when `mesh_year` lags
  `umls_version` (`docs/sources/MeSH/Ingestion.md`, "Source data").
- **Duplicate clique leaders fail the build** — `rule assert_no_unexpected_duplicate_clique_leaders`
  raises for any row of `reports/duckdb/duplicate_clique_leaders.tsv` not in
  `input_data/known_duplicate_clique_leaders.tsv` (each row names its issue). Never add a row
  without an issue; fix the source instead (`docs/Architecture.md`, "Build controls").
- **Logging** — always use `get_logger(__name__)` from `src.util`, never `logging.getLogger`
  directly (see its docstring for why and the deferred-import exception). **`get_logger()` defaults
  to `INFO`, so `logger.debug(...)` output is suppressed — but an f-string argument is still
  evaluated in full before the call.** In a per-record loop that makes a suppressed debug line a
  real cost, and `logger.debug(f"...{json.dumps(big_structure)}...")` is unbounded: it serialises
  the whole structure and throws it away. Pass lazy `%s` arguments
  (`logger.debug("dropped %s", curie)`), and for anything expensive to build, guard with
  `logger.isEnabledFor(logging.DEBUG)` or delete it. Worth grepping for when a per-record loop is
  slower than it looks.
- **A prefix several pipelines write** — UMLS, MESH, GO, NCIT, OMIM and ENSEMBL are each in more
  than one `*_ids` list, split by a rule each pipeline writes for itself, and a concord can carry an
  identifier one pipeline claims into another's cliques.
  [`docs/sources/CrossPipelineVocabularies.md`](docs/sources/CrossPipelineVocabularies.md) says how
  each is split and has the checklist to work through before changing one. Two steps of it are easy
  to skip: check *every* pipeline's concords for the prefix, not only the one you changed, and check
  that the Biolink class of every clique the identifier can join registers its prefix. A CUI joined
  to a GO term typed `biolink:Pathway` was mapped correctly and then dropped on output, 379 times in
  2026jul22 (#1285). A prefix added to a second `*_ids` list needs a row in that page's table and an
  entry in `VOCABULARY_REGISTRY`; `tests/test_shared_prefixes.py` fails until it has both.
- **Identifiers that reach no compendium** — `reports/completeness_summary.tsv` counts the
  identifiers in each pipeline's ids files that are in none of its compendia, per prefix. Nothing
  fails on it (#1289), so read it after a build; [`docs/IngestCoverage.md`](docs/IngestCoverage.md)
  covers the three places an identifier or a mapping is lost and how to count what a source leaves
  out.
- **Leftover UMLS** — `src/createcompendia/leftover_umls.py` (rule `leftover_umls`) runs last and
  writes every unclaimed valid MRCONSO concept as a clique of its own into `compendia/umls.txt` so
  its label survives downstream. A MedDRA code follows its CUI there, or into the disease clique an
  unclaimed CUI reaches (`umls.FOLLOWER_SOURCES`, #1169). Manual Biolink-type override tables and
  their drift test: [`docs/sources/AGENTS.md`](docs/sources/AGENTS.md) and
  `docs/sources/UMLS/Leftover.md`.
- **DuckDB export** — `src/snakefiles/duckdb.snakefile` builds a queryable DuckDB database
  (`Node`/`Clique`/`Edge`/`Conflation`) alongside the JSONL compendia (schema in
  `docs/DataFormats.md`); its `Edge` table answers "which clique contains CURIE X" in one query
  (`SELECT DISTINCT clique_leader FROM Edge WHERE curie IN (...)`), far cheaper than re-running glom
  or scanning JSONL. `Edge.parquet` is sorted by `curie` in builds after 2026jul22. Over HTTP, query
  it with DuckDB 2.0 or later, or with one `curie = '...'` per CURIE: before 2.0, `IN` can't use the
  sort for prefixes of 7 or more characters (`docs/DataFormats.md`, "Looking up CURIEs quickly").
- **Build audits as DuckDB checks** — a question about the finished output that one SQL query
  answers ("no clique should …", "at least N identifiers should …") is a YAML file in
  `src/reports/duckdb_checks/`, not a new rule: `run_duckdb_checks` runs every file and the build
  fails on any check that misses its `expect` ([`docs/DuckDBChecks.md`](docs/DuckDBChecks.md)).
  `uv run babel-duckdb-checks <build> --out data/duckdb-checks/<build>` runs them over an earlier
  or published build, to try a check on real data before committing it. Before adding one, read what
  the existing ones ask (`uv run babel-duckdb-checks --list`, or the YAML files), and extend one
  that already covers the question. Describe a check only in its YAML `description`, never in a list
  in the docs.
- **SAPBERT export** — `config.yaml: sapbert_excluded_synonym_outputs` keeps `GeneProteinConflated`
  out of `sapbert-training-data/` (#1263). Builds made before that setting, 2026jul22 among them,
  have it, and there it repeats every record of `Gene.txt.gz` and `Protein.txt.gz`. Each file draws
  its own unseeded random 50 pairs per record, so never compare two of these files pair by pair:
  compare names from the `Synonyms` Parquet exports instead. Format in `docs/DataFormats.md`
  ("SAPBERT training data"); worked example in `docs/conflation/geneprotein-sapbert-pairs/`.
- **Chemical compendium output types** — `config.yaml: chemical_outputs` is the single fan-out list
  for chemical compendium types; adding a subtype needs an entry there *and* a matching hardcoded
  `check_*` report rule in `chemical.snakefile` or `rule chemical`'s DAG breaks. Full note in
  [`docs/Architecture.md`](docs/Architecture.md#chemical-compendium-output-types).
- **`threads:` alone gets one CPU on SLURM** — `slurm/config.yaml` defaults `cpus_per_task` to 1,
  and the SLURM executor allocates `cpus_per_task` over `threads`, so a multi-process rule must set
  both, equal (see `generate_pubmed_concords`). A local run never shows the difference.
- **Snakemake `resources.mem` in a `run:` block** — read `resources.mem_mb`, never `resources.mem`.
  Snakemake normalizes every sized resource to `mem_mb` internally and re-exposes `mem` as a
  *humanfriendly string*, so a rule's `mem="512G"` reaches Python as `"512 GB"` — and `mem_mb` is
  decimal, so it is `512000`, not `524288`. See `duckdb_memory_limit_mb()` in
  `src/snakefiles/util.py`, whose `.endswith("G")` parse of `resources.mem` broke on exactly this.
- **Benchmark memory is mebibytes; `mem` is decimal MB** — the same rule's numbers appear in both
  units. A `benchmark:` TSV's `max_rss` is labelled "MB" but computed as bytes `/ 1024 / 1024`, so a
  rule "peaking at 132G" needs `mem="142G"` to be at 100% of its limit. Two factors, don't mix them:
  ×1.048576 converts the raw `max_rss` column (MiB→MB), ×1.073741824 converts a figure already
  displayed in GiB. As a fraction of a rule's limit the error is ~4.9%; on a whole-GiB peak it is
  ~7.4%. Comparing them unconverted always errs toward *looking safe*. See the Units section of
  [`docs/tools/Resources.md`](docs/tools/Resources.md); `babel-slurm-resources` converts on the way
  in and reports decimal throughout, so its recommendation is the string to paste into a rule.
- **Per-compendium metadata YAMLs** — `babel_outputs/metadata/<Type>.yaml` records provenance with
  per-source `prefix_counts` like `xref(CHEBI, DrugCentral): 4302`. Aggregate (prefix-pair) only —
  confirms a join pathway exists, not whether *specific* CURIEs are joinable.

### Per-source & developer-tool docs

Source-specific notes live under `docs/sources/<PREFIX>/` — see
[`docs/sources/README.md`](docs/sources/README.md) for the index and
[`docs/sources/AGENTS.md`](docs/sources/AGENTS.md) for cross-cutting xref/data-quality conventions
(read it before adding or filtering a source's cross-references). Developer tools each live in
`src/tools/<tool>/` with their own `AGENTS.md`, documented in `docs/tools/`; see
`src/tools/AGENTS.md` for the "thin CLI frontend" convention.

## Running Babel

Run a particular rule with `uv run snakemake -c all --rerun-incomplete [rulename]`. Download steps
are easiest run through Snakemake directly; for a rule that needs intermediate files, it's often
faster to pull them from a cluster run's output, e.g.
<https://stars.renci.org/var/babel/2025dec11/>, than to rebuild every upstream source — check the
rule's resource requirements to decide. A public release there holds only the identifiers and
cross-references that may be shared outside Translator, so a rule run on its intermediates can miss
some that a full build has (`docs/FeedbackTriage.md`, "Checking a build").

Never write the address of the Translator-only copies of a build in this repository: name the build
and say to ask the maintainer for a copy. `tests/test_translator_only_address.py` checks this, with
the pubmed2db exports as the one exception.

A killed run can leave `LockException: Directory cannot be locked` on the next invocation; clear it
with `uv run snakemake --unlock`.

Most semantic-type targets are much cheaper than the full pipeline (anatomy builds end-to-end on a
laptop in ~25 minutes; the README's 500 GB figure is for the heaviest targets only). See
`docs/RunningBabel.md` for a per-target sizing breakdown, and read its "Common build issues" before
running Snakemake by hand. Two of them catch agents out most:

- **Put targets before `--forcerun`** or any other list-valued option (`--until`, `--omit-from`).
  After one, a target path is taken as another value of that option, which leaves no target, so
  Snakemake builds the whole pipeline. `--forcerun=rule` or a `--` before the targets is safe in
  any order.
- **On Apple Silicon without Rosetta, add `--scheduler greedy`** (or see the durable fixes in
  `docs/RunningBabel.md`). Otherwise every run that schedules jobs fails at once with
  `OSError: [Errno 86] Bad CPU type in executable` from `pulp`'s bundled x86-64 `cbc`.

## Releasing a build

A Babel release is a build *plus* the NodeNorm and NameRes versions deployed against it, and the
combined note lives in `releases/<build>/README.md`. `releases/releases.yaml` records which versions
shipped with which build — that mapping is not derivable from anywhere else, and each entry is the
next release's comparison baseline. [`releases/README.md`](releases/README.md) is the process, and
`releases/scripts/draft_release_notes.py` drafts the mechanical parts.

Use [`docs/checklists/StartingNewBuild.md`](docs/checklists/StartingNewBuild.md) when preparing a
new build on a release branch, and also when your own change needs special handling in the next
build (a pin to move, a download to reuse or fetch by hand, a pipeline test to rerun, a pull request
to land first). In that case, read it to see where the step will be picked up, such as the release
PR's "Before running" list or `build.workarounds` in `config.yaml`, and put the step there.

That directory also holds ~420 KB of the build's summary reports, mirroring the build directory's
own paths so a release directory *is* a (tiny) build directory — `--build-dir releases/2026jul22`
works unchanged. [`releases/ARTIFACTS.md`](releases/ARTIFACTS.md) says what each file is, and why a
repo-wide lint or scan must exclude `reports/` and `metadata/` — but not the note beside them.

A release is also the natural cadence for re-checking SLURM sizing against the run's benchmarks
(`docs/tools/Resources.md`), and for the archive/pin steps in `docs/RunningBabel.md`.

## Responding to a normalization report

**Read [`docs/issues/AGENTS.md`](docs/issues/AGENTS.md) before answering a report that a CURIE
splits, merges, or has the wrong label or type, or that a name lookup ranks the wrong result
first** — from Translator's Feedback tracker, a reasoner's tracker, or here. For one from the
Feedback tracker, read [`docs/FeedbackTriage.md`](docs/FeedbackTriage.md) first (see "Triaging
Translator Feedback reports" below). The guide covers finding which build a deployment serves,
`uv run babel-compare-resolution`, the causes seen so far, filing one issue per cause, manual
DrugChemical stopgaps, the BabelTests that can and can't be written, and drafting the reply for
review before it is posted.

## Adding a new data source

**Read [`docs/AddingNewSources.md`](docs/AddingNewSources.md) end to end before writing any code.**
It is a checklist, not background reading, and the steps that get skipped are the ones that decide
whether the addition is any good: whether the source's identifiers *join* existing cliques or pile
up beside them ("Prefer joining an existing clique"), which prefix restrictions the new source makes
compete (step 3), and what the source-impact report and clique diff have to show before it ships.
Every one of those is cheaper to get right first than to discover from a finished build.

The guide covers: how to wire a source (prefix, data handler, compendium
hook, Snakemake rules, `config.yaml`, docs, tests), then generate and read its source-impact report
— including assembling the intermediate inputs from a `stars.renci.org` snapshot when a full local
build (~500 GB RAM) is impractical. Two things the report exists to catch: an ids file missing its
Biolink type (see `docs/Development.md`), and a prefix not yet registered in the Biolink Model for
its class (`write_compendium()` silently drops such CURIEs — check, don't assume.
`extra_prefixes=[...]` is the escape hatch, and it is what keeps members alive when **retyping** a
clique to a class that doesn't register their prefix. A pipeline sets it through its
`<pipeline>_extra_prefixes_by_biolink_class` map in `config.yaml`, never a list in Python — see step
1 of `docs/AddingNewSources.md`, which lists every map).
**Generate and commit the report** (`uv run source-impact-report --source <SOURCE>`) and, for
changes that *restructure* existing cliques, follow up with `babel-clique-diff` — see
`src/tools/source_impact_report/AGENTS.md` and `src/tools/clique_diff/AGENTS.md` for the tool
internals.

Use `retries: 3` (not `retries: 10`) on network-backed Snakemake rules (UberGraph, FTP, HTTP) — see
`docs/AddingNewSources.md` step 4 for why. `src/tools/slurm/AGENTS.md` covers analyzing a
(possibly partial) run on the cluster.

## Conventions

Point-of-use conventions live where they apply: process-level guidance for adding/enhancing an
ingest is in `docs/Development.md` ("Enhancing a data source ingest"); datahandler code rules
(attribute files, IRI parsing, pyoxigraph, file-path args) are in
[`src/datahandlers/AGENTS.md`](src/datahandlers/AGENTS.md); test conventions are in
[`tests/AGENTS.md`](tests/AGENTS.md). The rules below apply repo-wide.

- **Configuration over constants** — `config.yaml` records the *big decisions that shape a build*:
  which ontologies a pipeline includes, which version of a download is used, which prefixes are
  unique within a clique, thresholds and flags that a maintainer would want to review or change
  between runs. Those belong in `config.yaml`, where they are visible to anyone reading the build's
  shape and where related settings sit next to each other.

  A value that is *closely tied to the content of one source* — above all, how that source is
  cleaned before Babel uses it — can stay as a documented module-level constant in that source's
  Python file. Lifting it into `config.yaml` would separate it from the parsing code it explains
  and would imply it is a knob to be tuned, when in practice it only changes if the upstream source
  changes. The xref ignore-lists and allowlists (`ANATOMY_OBO_IGNORE_LIST` in
  `src/createcompendia/anatomy.py`, `MP_XREF_ALLOWED_PREFIXES` in
  `src/createcompendia/diseasephenotype.py`) are the canonical examples: they encode "these xref
  targets in *this* ontology are junk or out of scope", not "this is how we want the build
  configured." Keep them beside the code that applies them.

  Pure implementation details with no user-facing meaning stay in Python without further thought.
  Why that split is safe (git tags, `metadata.yaml`): `docs/Development.md`.

- **Document every configuration value** — every entry in `config.yaml` and every module-level
  constant that remains in Python must have an inline comment explaining *what it controls* and
  *why the chosen value was picked*. One-word names are not self-documenting.

- **Keep related settings together** — configuration entries that constrain or depend on each other
  must sit adjacent in `config.yaml`, separated from unrelated entries. For example, the anatomy
  block groups `anatomy_prefixes`, `anatomy_ids`, `anatomy_concords`, `anatomy_outputs`, and
  `anatomy_unique_prefixes` together so that adding a new source requires reviewing all of them at
  once. Never scatter correlated settings across the file.

- **`babel_pipeline` vs `biolink_type`** — easy to confuse; keep distinct in code and variable
  names. See the Terminology section of `docs/AddingNewSources.md` for the full distinction
  (plus the unrelated third term, `umls_semantic_type`/`sty`).

- **Biolink class references** — always use the named constants from `src/categories.py`
  (e.g. `CHEMICAL_ENTITY`, `DRUG`) rather than hardcoding `"biolink:..."` strings; add a missing
  constant there first.

- **Shared helpers before hand-rolled ones** — before writing a small utility (a path, string,
  logging, or config helper), check [`src/utils/`](src/utils/) and [`src/util.py`](src/util.py) for
  one that already exists: `get_logger()`, `get_config()`, `ensure_parent_dir()`,
  `get_biolink_prefix_map()`, the `Text` CURIE helpers (for a CURIE's prefix, `Text.get_prefix()`,
  which raises on a colonless one, or `src/utils/curie_prefix.py`'s `prefix_or_whole()` for
  unchecked input; its docstring says which; for its local ID, `Text.curie_suffix()`, which returns
  a colonless string whole), and `src/utils/http_download.py` for
  downloading over HTTP(S) with retries (written for `ftp.ebi.ac.uk`'s bursts of refused
  connections). `src/babel_utils.py` holds the pipeline-level ones (`glom()`, `write_compendium()`,
  `pull_via_wget()`, `make_local_name()`). When you *do* hand-roll one, grep for the pattern first:
  if the same few lines already appear in several modules, promote it to a module in the
  `src/utils/` package and route the existing call sites through it rather than adding an n+1th
  copy. (`ensure_parent_dir()` came from ten hand-rolled copies of
  `os.makedirs(os.path.dirname(f), exist_ok=True)`, nine of which shared the same latent bug.) New
  helpers go in `src/utils/`, not `src/util.py` or `src/babel_utils.py`: those are to move into
  `src/utils/` and `src/model/` (#1223). Likewise, a pipeline rule or developer tool opens its
  DuckDB connection with `with connect_duckdb(...) as db:` from `src/utils/duckdb_setup.py`, not
  `duckdb.connect()`: it applies `config.yaml`'s `duckdb_config`, gives the connection its own spill
  directory and deletes it on close, and logs the settings and memory headroom that a DuckDB
  out-of-memory failure otherwise leaves no record of. Plain `duckdb.connect()` is right for an
  in-memory test fixture, a read-only look at a finished database, or a small analysis script under
  `docs/` — none of which needs build settings or a spill directory.

- **Error handling** — raise exceptions (`RuntimeError`, `ValueError`) rather than
  `print(...) + exit(1)`, which bypasses Python's exception machinery and breaks unit testing.

- **A log warning is not a control.** When you ship a deliberate simplification whose risk you can
  name, decide whether its detection needs to *block* something. A `logger.warning` in a rule that
  runs for hours and emits thousands of lines will not be read; if the condition means the output is
  wrong, raise, or make the fix unnecessary. PR #918 is the cautionary case: it shipped a coarse
  clique-level retype, wrote a comment saying the retype "must never fire in a real build; if it
  does, the forced type should become a vote instead", added a warning to detect exactly that, filed
  the issue (#935) *and* drafted the fix (#936) — then shipped the override anyway. The warning
  fired seven times in `babel-1.18` and nobody saw it until the bad output was noticed downstream.
  If you have already written the safer version, prefer shipping it over shipping a detector for the
  version you know is wrong.

- **Docstrings** — give modules, classes, and non-trivial functions a docstring covering what they
  do and any non-obvious behavior. Name functions for what they do — `fetch_*` (not `get_*`) when
  the call hits the network.

## Debugging

Prefer invoking this repo's existing download code over a fresh API lookup when investigating a
source database, unless you suspect that code is wrong — then compare the two to see how they
differ.

Before changing how a source's free-text field is parsed, characterize the *whole* downloaded file
— stream it and tabulate how characters and delimiters are actually used — rather than generalizing
from a few sampled rows. A shape that reads as a quoting artifact in a sample is often legitimate at
scale: NCBIGene's trailing `''` looks like a stray quote but is genuine double-prime nomenclature
(RNA polymerase `beta''`), so a fix dropping every `''`-terminated value discarded ~4,000 real
synonyms. Commit the analysis script and its output so the finding stays reproducible; see
`docs/Development.md` ("Characterize a messy field before you parse it") and the worked example in
`docs/sources/NCBIGene/quoting/`.

Do not reason about source data from a derived artifact — a hand-written test fixture, a scratch
script, an earlier summary. Go to the downloaded file. Both errors in the #744 investigation came
from this: a fixture invented a row shape that `gene_info.gz` never contains, and a one-off shell
scan produced a count that was wrong in a way nobody could see until the check was committed. A
fixture standing in for a real record must be copied **verbatim** from the source file, with the
record's ID in a comment so the next person can re-derive it; and any claim about the data that
justifies a parsing decision belongs in a committed script that regenerates it, not in a PR
description.

The same rule applies one level up, to **clique structure**: concords are a derived artifact
relative to cliques, so they cannot answer "what else is in this clique?". `glom()` merges
*transitively* — two identifiers with no concord edge between them still share a clique via a third.
PR #918 justified a coarse clique-level retype with "every concord partner of these 685 cliques is
typed `ChemicalEntity`, so there is nothing to clobber", which was true of the concords and false of
the build: `DRUGBANK:DB09341` "Dextrose, unspecified form" reaches the D-glucose clique through
`RXCUI`/`UMLS`, and the retype shipped glucose, tocopherol and five others as `biolink:Food`
(#935/#948). Answer clique-membership questions from a finished build —
`partials/untyped_compendium` and the compendia themselves, the DuckDB `Edge` table, or Node
Normalization — never from the concords that fed it. Without a local build, query a published
build's Parquet exports over HTTPS (see "Querying a published build without downloading it" in
`docs/DataFormats.md`).

To measure a change to a compendium-building function, replaying it over a finished build's
`intermediate/` is seconds where a rebuild is hours — see `docs/sources/AGENTS.md` ("Replaying a
pipeline function beats rebuilding to measure a change") for how, and for what it cannot show.

When a bug fix is easy to cover with a test, suggest adding one as part of the fix.

To see what type or clique Babel currently assigns a CURIE in the **last released** build without a
local build, query the development Node Normalization service, e.g.
`https://nodenormalization-sri.renci.org/get_normalized_nodes?curie=DRUGBANK:DB00965&conflate=false&drug_chemical_conflate=false`
— it returns the clique's `type` and `equivalent_identifiers`, so you can check current typing or
whether two CURIEs already share a clique (the released-build analogue of the DuckDB `Edge` table).
Always set both conflation parameters: with conflation on, the answer can be several of Babel's
cliques merged (a protein comes back as its gene), and the defaults differ between NodeNorm Redis
and NodeNorm ES. Set one to `true` only to see what conflation does.

Two different compendia must never share an identifier, and no valid identifier should be dropped
without good reason — when changing how one compendium filters identifiers, check the effect on
every other compendium too. Six prefixes (UMLS, MeSH, GO, NCIT, OMIM, ENSEMBL) have ids files in
more than one pipeline; how each is split, and what to check when changing one, is in
[`docs/sources/CrossPipelineVocabularies.md`](docs/sources/CrossPipelineVocabularies.md), and the
reports that show a dropped identifier in [`docs/IngestCoverage.md`](docs/IngestCoverage.md).

## Triaging Translator Feedback reports

Reports in Translator's private Feedback tracker are triaged from this repository with a tool that
lives in babel-validation. Read [`docs/FeedbackTriage.md`](docs/FeedbackTriage.md) before a session:
it covers setting up a computer, running a session, where stopgap fixes go, and the confidentiality
rules every report comes with. Never write the address of that tracker, or of the private triage
repository, in a file here, as a URL or as `owner/repo`: say "Translator Feedback report N". Issues,
pull requests and comments should still link to the report they are about, as
`owner/repo#N`, since that link shows up on the report too.

## Documentation

When making a significant change, check whether it affects any documentation (`docs/*.md`, `*.md`)
and update it, or suggest a new doc file if one is needed.

Prefer section headings over horizontal pipes for dividing up documentation.

When a documentation file mentions a specific ontology term by CURIE, link it to its OBO
PURL and include the preferred label in double-quotes:

```markdown
[`EMAPA:0`](http://purl.obolibrary.org/obo/EMAPA_0) "anatomical structure"
```

Resolve CURIEs with `get_biolink_prefix_map()` (see Biolink Model Usage above). Preferred labels
come from `babel_downloads/<PREFIX>/labels` (tab-separated `CURIE\tlabel`).

Link issue and pull request references in a Markdown file. GitHub turns `#123` and
`owner/repo#123` into links only in issues, pull requests, comments and commit messages, not in a
file it renders from the repository, where they stay plain text that a reader has to look up by
hand. Write them as links, keeping the reference as the link text:

```markdown
[#1328](https://github.com/NCATSTranslator/Babel/issues/1328)
[biolink/biolink-model#1563](https://github.com/biolink/biolink-model/issues/1563)
```

Use `/pull/` for a pull request. An `/issues/` URL redirects to the pull request if the number turns
out to be one, so it is the safe default when unsure. PR and issue bodies keep bare references,
which GitHub links, and which closing keywords need. In a report a script writes, put the link in
the script, or the next run takes it out again.

`AGENTS.md` files are the exception, at the root and in every subdirectory: keep their references
bare (`#1240`). They are written to be read as plain text, where a bare number reads more easily
than a link, and an agent that needs the issue or PR can look it up (`gh issue view 1240`).

### GitHub pull requests and issues

**Do not hard-wrap the body of a pull request or issue.** The 100-column rule is for Markdown files
in the repository; GitHub renders a description as flowing paragraphs in a variable-width column, so
wrapped text there is either re-flowed anyway or shows up as ragged half-lines. Write one long line
per paragraph and per list item, and let the browser wrap it. Write the body to a file and pass it
with `gh pr edit --body-file` / `gh issue create --body-file` rather than inlining it, so quoting
and newlines survive.

**A pull request's title becomes its line in the release note.** The release-note drafter lists
every merged pull request by its squash-merge subject, which is the title as it stood at the
merge, and whoever writes the note works from that list and may not open each description. So the
title says what the change does, and its effect on the output, in the imperative: not the stage of
work. Don't start a title that changes anything with "Bump", "Increment version" or "Merge branch":
the drafter files those as routine (`ROUTINE_TITLE_PATTERNS`) and folds them out of sight.

A description is for what shipped and why, not how the branch got there. Keep it to the final
methods chosen and the decisions a reviewer has to check; a PR is read again when the *next* release
is reviewed, so anything meant to last belongs in the code, the docs, or the report it describes —
never only in the description. Commit messages are effectively invisible after merge, so never
compress a rationale into "see commit abc1234": if the reasoning matters, and especially if it
records an alternative that was considered and rejected, put it in a comment or docstring beside the
code that would have to change to undo it, and let the description point there.

**Add or update BabelTests whenever you file or edit a Babel issue about output data** — a CURIE's
clique, type, label, or whether it normalizes at all. The
[babel-validation](https://github.com/TranslatorSRI/babel-validation) harness scans the descriptions
of this repo's issues for `babel_tests:` YAML blocks (or one-line `BabelTest` markers) and runs them
against live NodeNorm and NameRes; its README documents the assertion types. NodeNorm assertions run
with GeneProtein and DrugChemical conflation both on, so an assertion about a clique itself needs
`conflations=none` as its last parameter. The harness never reads comments, so add or fix a block by
editing the issue description, not by commenting. Nor does it read `tests/babel_tests/`, so a block
copied there (below) is corrected in both places. Someone else's issue has rules of its own (next
paragraph). Assert the state the fix should produce (`DoesNotResolve`, `ResolvesWith`, `HasLabel`,
…), plus `Resolves` guards for what the fix must not break. Leave out an interim state that the
final fix will undo (#1038's `ICD10CM:` mappings, ahead of unifying on `ICD10:`): once the fix lands
it fails, and the issue never reads as closeable. An open issue is one strict expected failure, so
pytest reports it as FAILED `[XPASS(strict)]` once *every* assertion passes. That red result means
the issue can be closed, not that the block is broken, so don't weaken its assertions to make it go
away. A closed issue's assertions become regression tests, whatever it was closed as, so move them
into the issue that stays open, or delete them, before closing one as a duplicate or not planned.
Check a new block with
`uv run pytest tests/github_issues --target dev --issue 'NCATSTranslator/Babel#N'` from
babel-validation, which needs `GITHUB_TOKEN` (`gh auth token` works). Never put a complete marker in
prose that only explains the syntax: the harness runs it wherever it appears in the
description. #1109 and #1111 are worked examples.

**On someone else's issue, append tests below a line, and leave the author's text alone.** Someone
else's means that its author (`gh issue view <N> --json author`) isn't the person you are working
for; that person's own issues can be edited as needed. The rule holds in every repository the
harness scans. `docs/Triage.md` ("Tests added to someone else's issue") has it in full, and
`docs/issues/AGENTS.md` ("Write BabelTests") has the commands for the first and last steps here, so
use those rather than writing your own:

- **Check the edit history first.** If someone took tests out, don't put them back. File a sub-issue
  that carries them, as for an issue you can't edit, and close it with its parent.

- **Append at the end of the description**: a blank line, `---`, another blank line, then this line
  with the login of whoever you are working for. Keep the full URL, since in an issue a bare `#…`
  link points at the issue itself. Follow it with a sentence or two on what the tests expect, and
  then the block.

  ```markdown
  BabelTests added by @<login> to [make this issue testable](https://github.com/NCATSTranslator/Babel/blob/main/docs/Triage.md#tests-added-to-someone-elses-issue). Nothing above the line was changed. Please correct these tests, add to them or delete them if this isn't what should be tested.
  ```

- **Change nothing above the line**, mistakes included: put a correction in a comment. The one
  exception is a BabelTest that can't work as written, or whose issue is being closed as a duplicate
  or not planned. Fix, move or delete only that test, say so in a comment, and have the opening line
  say "Only the BabelTest above the line was changed" instead.

- **Send the edit only if the description is still the one you read.** `gh issue edit` replaces all
  of it, so an old copy undoes the author's own edits, and a copy from a failed read deletes the
  report.

**When a pull request will change Babel's output, record the effect.** A pull request is tested
alone, and the pipeline only runs whole at a full build, so a claim about the output stays
unverified for months. Nothing checks for these, so it is on you to add them:

- **`releases/unreleased/<pull request number>.md`**, saying what a consumer will notice and what
  to check on the next build, whenever either is worth recording: a line the release note should
  carry (many identifiers or a whole class of them, or something a consumer has to act on), or
  something whoever makes the next run should do or check, during it or in the validation period
  after it (a new report to read, a rule's memory). A fix to one clique or a few, or a routine bug
  or performance fix, needs none, since the note's list of merged pull requests names it by its
  title. The release note is drafted from these files, not from
  descriptions: a release takes the files committed at its build's tag, so a pull request that
  never merges adds nothing, a release tagged from a branch other than `main` gets exactly its own
  entries, and since each release deletes the files it used, what is left is what no note covers.
- **BabelTests on the issue it closes** (`Closes #N`), stating the effect, above all when someone
  reported the wrong result: babel-validation then says when the fix reaches NodeNorm and NameRes,
  and, once the issue closes, whether the problem comes back. On someone else's issue, append them
  below a `---` line as above; with no issue at all, suggest one to the maintainer.
- **`tests/babel_tests/N.yaml` only by exception**: an assumption worth checking against the
  build's own output as soon as it finishes (`purpose: post-build`), a test that couldn't be put
  on an issue (`no-issue`), or another reason to keep it here (`long-term`). Each file says which,
  with a `justification` a reviewer can judge. A copy of an issue's block is not a reason, however
  intricate the block.

A change BabelTests can't express (a benchmark, a report count, a file format) needs the
`releases/unreleased/` file alone. [`docs/PullRequests.md`](docs/PullRequests.md) has the file
formats and what happens after the merge.

Removing an override that no longer does anything (a bad-xref row that matches nothing, a skipped
manual concord row) changes no output, but still closes an issue that says why it is dead and has
BabelTests to catch the error coming back: `docs/PullRequests.md`, "Removing an override that no
longer does anything".

**Suggest a reply when a fix closes an issue from someone outside the project.** A reporter who has
never contributed code to Babel won't read the pull request, and the closing event tells them
nothing. So once a PR that closes such an issue merges, suggest a reply on the issue, saying in
plain words what was wrong, how the PR fixed it (and what the reporter will now see, especially if
that isn't what they asked for), and that the fix will be in the next release: say "the next
release", not its version number, which can change before it ships. Link each CURIE to its page at
the source (a UMLS CUI to `https://uts.nlm.nih.gov/uts/umls/concept/<CUI>`). Check for code
contributions with `gh pr list --repo NCATSTranslator/Babel --author <login> --state merged
--limit 1`, which prints nothing for someone who has none. Draft the reply as a file and have the
maintainer review it before posting, as for a normalization report (`docs/issues/AGENTS.md`, "Reply
to the reporter"); #70 is an example.

**Suggest a Babel issue for a report to another project; don't file it there yourself.** When work
here turns up an error in an upstream source (a wrong xref, a mislabelled record, a prefix the
Biolink Model doesn't register) or in another project's tool, don't open an issue, pull request or
comment in that project's repository mid-session. The maintainer reviews these between coding
sessions and sends them on later, usually through a coding agent with none of this session's
context. So suggest filing an issue in this repository on the `Upstream` milestone, titled "Report
to <project>: …". Write it only once the maintainer asks you to file it, and include:

- the draft report, quoted and ready to paste, with the URL of the tracker it goes to;
- what a later agent needs to check it: the source release and where it was read, each identifier
  with its label, and what the record says;
- the Babel issues and PRs that found or work around it, and the workaround to remove once upstream
  fixes it (a bad-xref row, an override, a skipped test), by file.

Issue #1335 is a worked example. Once the report is sent, link it from the Babel issue and from
the workaround's comment, so whoever removes the workaround can check the upstream fix first.
