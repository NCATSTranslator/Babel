# Checklist: starting a new Babel build

A full Babel build runs for many hours on the HPC, and most of what goes wrong in one could have
been caught in minutes before it started: a stale pin in `config.yaml`, a source that has moved or
changed format, a pull request that was nearly ready and missed the build. Go through this list on
the branch the build will run from (for a release, the release branch) before starting it. Each
item says what to do and links to the doc that explains it.

This list ends when the build starts. Once it has finished,
[`../RunningBabel.md`](../RunningBabel.md) ("Releasing a new Babel version") covers splitting the
release branch and archiving the build's reports, and [`../Deployment.md`](../Deployment.md) covers
deploying it.

## 1. Decide what goes into the build

- [ ] Read the release PR's "Before running" list, and the open issues and pull requests on the
      release milestone (`gh issue list --milestone "Babel v<version>" --state open`). Anything that
      changes what the build downloads or produces is worth landing first.
- [ ] Look for open pull requests that are nearly done: approved, passing, or held up only by a lint
      failure or a small conflict (`gh pr list --search "review:approved"`,
      `gh pr list --search "milestone:\"Babel v<version>\""`). Finish and merge those first. A build
      is the most expensive way to find out what a pull request does to the output.
- [ ] Check the Critical milestone for anything this build has to fix.
- [ ] Check the Upstream milestone for workarounds that an upstream fix has made stale: a bad-xref
      row, a manual concord or a type override for an error the source has since corrected.
      [#1346](https://github.com/NCATSTranslator/Babel/issues/1346) proposes marking the tests that
      pin these so they can be listed.

## 2. Name the build

- [ ] Move `previous_release` to the newest build archived under `releases/` and `release_name` to
      this build's date-style name, in one commit ([`../RunningBabel.md`](../RunningBabel.md),
      "Archiving a build's reports", step 4, says why they move together).
- [ ] Set `build.branch` in `config.yaml` to the branch the build runs from.
- [ ] Go through `build.workarounds`: delete the entries that no longer apply, and make sure each
      one left says what was reused or done by hand, and why. They end up in the release note's
      "Known issues and caveats".

## 3. Recheck every per-release pin

The block at the top of `config.yaml`, under "Versions that need to be updated on every release",
holds every value that goes stale between builds. Check each against its source, and commit each
change on its own, so its commit message becomes its release-note line.

- [ ] `biolink_version`: the newest Biolink Model release
      (`gh release list --repo biolink/biolink-model --limit 5`), leaving out release candidates
      (`-rc1`), which GitHub may label "Latest". Before moving it, check that no
      prefix a pipeline writes has been dropped from its class's `id_prefixes`, because
      `write_compendium()` silently drops such CURIEs (AGENTS.md, "Biolink Model Usage"):
      `uv run python releases/scripts/compare_biolink_versions.py <old> <new>` flags them. Then move
      it with `uv run babel-refresh-biolink-model <new>`, never by hand, since the vendored model
      has to move with it ([`../tools/RefreshBiolinkModel.md`](../tools/RefreshBiolinkModel.md)).
- [ ] `umls_version` and `rxnorm_version`: the newest UMLS and RxNorm releases from NLM. Keep
      `mesh_year` in step with `umls_version`: a release late in the year can carry the next
      year's MeSH, so stay on the previous release until NLM publishes that MeSH year's RDF
      ([`../sources/MeSH/Ingestion.md`](../sources/MeSH/Ingestion.md), "Source data"). The network
      tests below fail if `umls_version` is behind a release Babel can build on, or if
      `rxnorm_version` is more than three monthly releases behind.
- [ ] `drugbank_version`: downloads are disabled upstream
      ([cthoyt/drugbank-downloader#23](https://github.com/cthoyt/drugbank-downloader/issues/23));
      while that's open, keep the version and its `build.workarounds` entry.
- [ ] The pubmed2db pins: follow [`../sources/PubMed/README.md`](../sources/PubMed/README.md),
      "Pinning an export", including regenerating the DOI repairs table when the export moves.
- [ ] `panther_family_version` and `panther_pathway_version`: network tests below fail if PANTHER
      has a newer release ([`../sources/PANTHER/README.md`](../sources/PANTHER/README.md), "Moving
      to a new release").
- [ ] `gard_download_url`: the network tests below check it
      ([`../sources/GARD/README.md`](../sources/GARD/README.md), "Download").

## 4. Run the tests

- [ ] The unit tests and the four linters, as in CI: `uv run pytest -m unit -q`, plus the `ruff`,
      `snakefmt` and `rumdl` checks in [`../../CONTRIBUTING.md`](../../CONTRIBUTING.md).
- [ ] **Every network test:** `uv run pytest --network -m network --no-cov -q`, and fix every
      failure first. A stale pin does not always fail a build, so this is the only place some of
      them show up ([`../RunningBabel.md`](../RunningBabel.md), "Configuration", says what they
      check and how to run them on GitHub Actions instead).
- [ ] **Pipeline tests, if a source's download or parsing changed since the last build:**
      `uv run pytest --all --regenerate --no-cov tests/pipeline/test_<source>.py`. Both flags
      matter. Without `--regenerate`, a fixture reuses any `ids/` file already on disk and tests
      the old parse, not the changed code. Without `--all` (or `--pipeline --network`), the tests
      also marked `network` are skipped, among them PubMed's export download and parse. Pipeline
      tests download and parse real source files, so the whole set
      (`uv run pytest --all --regenerate`) takes most of a day on the HPC
      ([`../Testing.md`](../Testing.md), "Pre-release"). Run them in a separate checkout, never in
      the build's own directory: they write to the same `babel_outputs/intermediate/` paths
      Snakemake does ([`../../tests/pipeline/README.md`](../../tests/pipeline/README.md)).

## 5. Dry-run the workflow

- [ ] `uv run snakemake -n` resolves the whole DAG with the new pins, and `check_id_prefix_rules()`
      checks every `*_ids` prefix has a rule as the workflow loads. On Apple Silicon without
      Rosetta, add `--scheduler greedy` ([`../RunningBabel.md`](../RunningBabel.md), "Common build
      issues").

## 6. Prepare the run directory

- [ ] Make room on Hatteras: apply the retention policy in
      [`../../slurm/README.md`](../../slurm/README.md#storage-and-archiving-on-hatteras) to the past
      runs under `/projects/babel/runs/`, following its "Housekeeping" steps. The new run needs
      ~200G for its downloads and up to ~800G for its outputs, and a run deleted there is treated as
      lost, so this is the time to decide which ones go.
- [ ] Before emptying anything, size the rules from the previous run's benchmarks:
      `uv run babel-slurm-resources <run-dir>` on the previous build
      ([`../tools/Resources.md`](../tools/Resources.md)). It reads that run's
      `babel_outputs/benchmarks/`, `logs/` and `reports/slurm/`, which the next item deletes, so
      run it first or point it at a copy kept elsewhere.
- [ ] Start from empty `babel_downloads/` and `babel_outputs/`, so every source is downloaded fresh,
      apart from what is deliberately carried forward: the pubmed2db export and its `doi_lookups/`
      cache ([`../RunningBabel.md`](../RunningBabel.md), "Preloading PubMed downloads"), and any
      download `build.workarounds` says was reused or fetched by hand (DrugBank, and HMDB, which
      [`../sources/DownloadPatterns.md`](../sources/DownloadPatterns.md) covers).
- [ ] `UMLS_API_KEY` is set in the environment the jobs run in.
- [ ] No other Snakemake is running against the directory, and no stale lock is left from a killed
      run (`uv run snakemake --unlock`).

## 7. Start from a pushed commit

- [ ] Commit and push every change made above, and confirm the push reached the remote. Write down
      the commit the build starts from, so the build can be traced back to its exact code and pins.
