# BabelTests against a build

`babel-tests` checks, runs and imports the BabelTest files in
[`tests/babel_tests/`](../../tests/babel_tests/): the assertions each merged pull request made about
the next build's output. [`PullRequests.md`](../PullRequests.md) says what goes in those files and
why; this page covers running them.

```shell
uv run babel-tests check                          # are the files well formed? (offline)
uv run babel-tests run --build-dir babel_outputs  # against a build's Parquet exports
uv run babel-tests run --nodenorm https://nodenormalization-sri.renci.org/
uv run babel-tests run 1109 1285 --build-dir …    # only these issues' files
uv run babel-tests import --issue 1285 --pr 1131 --justification "…"  # write the file from the issue's block
uv run babel-tests import --issue 490 --justification "…"  # an issue closed by hand: no pull request
uv run babel-tests compare --build-dir … --nodenorm https://… --github-issues
```

`run` prints every result that didn't pass and exits 1 if any failed; `--out` writes all of them to
a TSV, and `--verbose`, before the subcommand, shows the logging it otherwise hides. `import` and
`compare --github-issues` read GitHub, and need a token in `GITHUB_TOKEN`
(`GITHUB_TOKEN=$(gh auth token)`).

## In the build

`rule run_babel_tests` (`src/snakefiles/duckdb.snakefile`) runs every file once the DuckDB export
is done and writes `reports/duckdb/babel_tests.tsv`, one row per result:

| Column | |
|---|---|
| `file`, `issue`, `pull_requests` | Where the assertion came from. |
| `assertion`, `params` | What was asserted; `params` is a JSON list. |
| `status` | `passed`, `failed`, `not_checkable` or `warning`. |
| `message` | babel-validation's explanation, or this module's for the last two statuses. |

`rule assert_babel_tests_pass` then raises for any `failed` row, and for a report with no rows at
all. It is a [build control](../Architecture.md#build-controls): it runs late, so everything else is
complete, and withholds only `reports/duckdb/done`. What to do when it raises is in
[`PullRequests.md`](../PullRequests.md#after-the-merge). Over 2026jul22's exports the rule takes
about 75 seconds and 0.3 GB on the one thread it is given (six seconds and 1.2 GB on twelve); the
cost is the scan of every `Edge.parquet`, so it follows the size of the build and not the number of
files.

## How a build answers NodeNorm's questions

The assertions are not reimplemented here. They are
[babel-validation](https://github.com/TranslatorSRI/babel-validation)'s handlers, the same code
that runs against every deployed NodeNorm, so `ResolvesWith` means one thing everywhere. Those
handlers ask a NodeNorm for three things about a CURIE: its clique leader, the leader's label, and
its types. `ParquetNodeNorm` in `src/reports/babel_tests.py` answers those from a build's
`duckdb/parquet/`:

- **Leader** from `Edge` (`curie` → `clique_leader`), then `Conflation`. GeneProtein conflation is
  on and DrugChemical is off, which are the defaults of the request babel-validation sends.
- **Label** from `Clique.preferred_name` of that leader. A conflated clique whose leader has no
  name takes the name of its first member that has one, as NodeNorm does. The Parquet export has no
  column for a conflation's member order, so this relies on the exporter writing each group's rows
  in order.
- **Types** from `Clique.biolink_type` and its ancestors in the Biolink Model version in
  `config.yaml`.
- **A CURIE that matches nothing exactly is matched again ignoring case**, as NodeNorm does.

It refuses to start if a compendium has no `Edge.parquet` or no `Clique.parquet`: a glob over
`filename=*` skips a missing compendium without a word, and every CURIE in it would then look like
one that doesn't normalize.

### What it can't answer

- **`SearchByName`** asks NameRes how it ranks a query, which doesn't exist until the build is
  loaded into Solr. Such a row is `not_checkable`: reported, never passed.
- **A CURIE in more than one compendium** has more than one answer, and NodeNorm gives whichever
  compendium it loaded last. So an assertion naming one is run under every answer the build could
  give. If they agree, the result stands and a `warning` row names the CURIE. If they differ, the
  assertion is `failed`: one that holds only when the compendia load in the right order is not one
  the build satisfies. This makes the build check stricter than any one deployment.

### How well it agrees with NodeNorm

`babel-tests compare` runs the same assertions against a build's exports and against the NodeNorm
that build was loaded into, and prints each one they disagree on. With `--github-issues` it adds
the assertions on every Babel issue, open or closed, which is a larger sample and one that includes
failures.

On 2026-11-30, against 2026jul22's exports and the dev NodeNorm serving that build, with 416 params
lists from 124 issues: 396 got the same verdict from both. The other 20, from seven issues (#308,

## 543, #637, #1126, #1152, #1208, #1240), all name a CURIE that 2026jul22 has in two compendia, and

are the case described above: the build check fails them, and NodeNorm passes or fails each
according to which compendium it happened to load last. All 24 `HasLabel` assertions agreed, so
labels under GeneProtein conflation matched in this sample.

DrugChemical conflation was not exercised, because babel-validation doesn't yet turn it on
([babel-validation#169](https://github.com/TranslatorSRI/babel-validation/issues/169)). One case
was checked by hand with it on: `RXCUI:2723756` conflates to `DRUGBANK:DB22790`, whose clique has
no name, and both NodeNorm and the stand-in label it "berahyaluronidase alfa-pmph 2000 UNT/ML",
after the first named member. 408 DrugChemical leaders in 2026jul22 have no name of their own and
no GeneProtein leader does, so that rule can only matter once DrugChemical is on.

Run `compare` again after a release is deployed. It is the only thing that would show the
stand-in drifting from NodeNorm, and a disagreement that isn't a duplicated CURIE is a bug in one
of the two.

### Keeping the two copies together

A file is a copy of the block on its issue, and may hold more. The weekly network tests check that
it never holds less (`tests/tools/babel_tests/test_issue_drift.py`), so an assertion tightened on
an issue after its pull request merged doesn't leave the build checking the old one.

## Not yet: the tests on issues

The build runs only the files in the repository. Running the assertions on *open* issues too, as a
report of which issues a build fixes, is the rest of
[#916](https://github.com/NCATSTranslator/Babel/issues/916).
