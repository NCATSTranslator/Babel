# Contributing to Babel

Babel is open-source software and all contributions are very welcome!

## Reporting bugs

Reporting when you see something wrong with Babel is very helpful, whether you
spot it in the Babel output files or through one of the frontends. See
[docs/NewIssue.md](./docs/NewIssue.md) for full guidance on where to file,
what to include, and how to fill in the project fields.

In brief: file clique content issues in the [Babel issue tracker]; issues
specific to the [Node Normalizer] application go in the
[Node Normalizer issue tracker](https://github.com/NCATSTranslator/NodeNormalization/issues/)
and issues specific to the [Name Resolver] application go in the
[Name Resolver issue tracker](https://github.com/NCATSTranslator/NameResolution/issues/).
If you are unsure, file in Babel and we will sort it out.

## Contributing source code

For an overview of how Babel's source code is organized — including the two-phase pipeline,
the role of concord files, and the key patterns used throughout the codebase — see
[docs/Architecture.md](./docs/Architecture.md).

For a detailed guide to the development workflow — including how to obtain prerequisites, build
individual compendia, and ideas for making the pipeline easier to work with — see
[docs/Development.md](./docs/Development.md).

We use several linters and formatters to check the style of submitted code in GitHub pull
requests -- don't worry if this is difficult to do at your end, as it is easy to
fix in a pull request:

- [ruff](https://docs.astral.sh/ruff/) for Python code
  - You can run `uv run ruff check` to lint and `uv run ruff format --check` to check formatting.
  - You can use `uv run ruff check --fix` and `uv run ruff format` to automatically fix issues.
- [snakefmt](https://github.com/snakemake/snakefmt) for Snakemake files
  - You can run this locally by running
    `uv run snakefmt --check --compact-diff .`.
  - You can use `uv run snakefmt .` to automatically fix some issues.
- [rumdl](https://rumdl.dev/) for Markdown files
  - You can run this locally by running `uv run rumdl check .`.
  - You can use `uv run rumdl fmt .` to automatically fix some issues.

### Upgrading dependencies

[Dependabot](.github/dependabot.yml) opens upgrade PRs weekly, so most upgrades arrive one package
at a time with CI on each. To sweep everything at once:

```bash
uv tree --outdated --depth 1   # what the lockfile is behind on
uv lock --upgrade              # take the latest release of everything
uv sync
uv run pytest     # then the four linter commands above
```

No `npm-check-updates`-style step is needed: every dependency in `pyproject.toml` but `duckdb` is an
unbounded `>=`, so `uv lock --upgrade` already goes to its latest release. `duckdb` is capped below
2.0 until Babel supports it ([#1434](https://github.com/NCATSTranslator/Babel/issues/1434)). Run the
formatters as well as the tests — a `ruff` or `rumdl` bump can change their output, and reformatting
for it is part of the upgrade. CI takes all three formatters from `uv.lock`, so that reformatting is
due in the upgrade PR itself rather than landing on whichever unrelated PR opens next.

When a package refuses to move, `uv lock --upgrade-package 'name==version' --dry-run` prints the
conflict.

`babel-validation` is the exception: it has no releases, so `[tool.uv.sources]` pins it to a commit
and neither Dependabot nor `uv lock --upgrade` moves it. To take a newer one, change `rev` there,
run `uv lock`, then `uv run babel-tests check` and the unit tests: the BabelTest files in
`tests/babel_tests/` use its assertion names, and the build check
([docs/tools/BabelTests.md](./docs/tools/BabelTests.md)) uses its handlers.

The `>=` floors are minimums rather than what we test, since every install path uses `uv.lock` —
`uv sync` locally and in the `Dockerfile`, `uv sync --frozen` in CI. To check a floor is still
honest, resolve down to it, then put the real lockfile back:

```bash
uv sync --resolution lowest-direct && uv run --no-sync pytest -m unit -n auto --no-cov
git checkout uv.lock && uv sync
```

`--no-sync` matters: without it, `uv run` discards the lowest-version lockfile and installs the
latest release of everything, so the floors go untested. `-n auto` is needed because the oldest
`pytest-xdist` we allow refuses to start without a worker count.

### Contributing tests

Tests are written using [pytest](https://pytest.org/) and are present in the
`tests` directory. You can run these tests by running
`uv run pytest`.

For the full test taxonomy — marks (`unit`, `network`, `slow`, `pipeline`),
where to add a new test, and how to run specific subsets — see
[tests/README.md](./tests/README.md). For the testing strategy (what to
automate, recommended cadence, GitHub Actions vs HPC self-hosted runner
trade-offs), see [docs/Testing.md](./docs/Testing.md).

### Pull requests that change Babel's output

A pull request is tested alone, and the whole pipeline only runs at a full build. So a pull request
that changes what Babel produces says what it expects in a form that can be checked later:
BabelTests on the issue it closes, and a short file of its own in `releases/unreleased/` for the
release note. [docs/PullRequests.md](./docs/PullRequests.md) explains what to add.

### Writing a new concord, compendium, or data source

See [docs/Architecture.md](./docs/Architecture.md) for an overview of where new code goes,
and [docs/Development.md](./docs/Development.md) for the development workflow.

## Want to work on the frontends instead?

Babel has two frontends: the [Node Normalizer] for exposing information about
cliques, and the [Name Resolver], which lets you search by synonyms or names.
Both of these could use help with issues that are specific to them! Please check
their GitHub repositories to see what improvements they need.

[babel issue tracker]: https://github.com/NCATSTranslator/Babel/issues/
[name resolver]: https://github.com/NCATSTranslator/NameResolution
[node normalizer]: https://github.com/NCATSTranslator/NodeNormalization
