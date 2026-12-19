# AGENTS.md — tests/

Point-of-use conventions for writing Babel tests, for coding agents. For the test taxonomy (the four
`unit`/`network`/`slow`/`pipeline` marks, the `min_memory_gb` guard) and *where* a new test belongs,
see [`README.md`](README.md) — this file only covers how to write one once you know where it goes.

- **Test documentation** — every test docstring states the scenario and expected outcome ("should"
  phrasing works well). Group related tests with a `# LABEL` section comment; the module docstring
  describes the file overall without duplicating that section list.

- **Assertion helpers** — `tests/conftest.py` exports `assert_labels_file_valid`,
  `assert_synonyms_file_valid`, `assert_ids_file_valid`, `assert_concordance_file_valid`,
  `assert_taxa_file_valid`, and `assert_descriptions_file_valid` (plus `read_tsv`). Use these
  instead of hand-rolling TSV checks. When a handler adds a new output kind, add the matching helper
  to `tests/conftest.py` rather than a private one in the test file.

- **Finding the repository root or `tests/data/`** — use `get_repo_root()` from `src/util.py` (or
  `REPO_ROOT`, which `tests/conftest.py` sets from it), not `Path(__file__).parents[n]` or
  `.parent.parent`, whose depth breaks silently when a test file moves to another directory. A
  fixture is `REPO_ROOT / "tests" / "data" / "<file>"`.

- **Ruff lint in test code** — all Python must pass `uv run ruff check`. Two rules are easy to trip
  in tests: E741 (no single-letter ambiguous names like `l`/`O`/`I`) and F841 (no unread
  assignments).

- **A test is skipped by its mark, not its directory** — `pytest_collection_modifyitems` in the
  top-level `conftest.py` checks `get_closest_marker("pipeline")` (and `"network"`), so a test under
  `tests/pipeline/` needs `@pytest.mark.pipeline` to wait for `--pipeline`. A unit test *about* the
  pipeline-test machinery still belongs beside the code it guards: the checks that
  `ec_pipeline_outputs` and `rhea_pipeline_outputs` still call the handlers' entry points correctly
  are in `tests/datahandlers/test_ec.py` and `test_rhea.py`.

- **Fixtures for a real-data bug must be copied verbatim** — when a test stands in for a specific
  record from a source file, paste that record's row exactly as it appears in the downloaded file
  and name the record's ID in a comment, so the next person can re-derive it. Never hand-compose a
  row that looks like what you think the source contains. A fabricated fixture in the #744 work
  invented a `gene_info.gz` row shape NCBI never emits and then asserted it survives, certifying a
  guarantee the real data does not provide — and it read as entirely plausible for months. If the
  real row is too long to paste, that is a reason to add a `pipeline` test over the real file, not
  a reason to invent a shorter one.

- **Collecting a repeated literal into a constant can make an assertion tautological** — and the
  test still passes, so nothing tells you. `test_gard.py` had a distribution URL and the
  ContentVersion id inside it written out separately in two places; extracting both and building the
  URL from the id turned `content_version_id(_DISTRIBUTION_URL) == _CONTENT_VERSION_ID` into a
  statement true for any string. The duplication had been carrying a realism check nobody had named.
  After any such extraction, **break each new constant in turn and confirm a test fails**; if none
  does, the constant needs tying to something independent (there, a fixture copied verbatim from the
  live page). The probe is three lines of shell and takes seconds. **Give each probe a fresh
  bytecode cache** (`PYTHONPYCACHEPREFIX=$(mktemp -d) uv run pytest ...`): an edit that keeps the
  file's size, such as swapping two names, made within the same second as the last import leaves
  Python's `.pyc` looking current, so the test runs the unbroken code and the probe "passes".

- **Never put a blanket `xfail` on a `network`-marked test** — the mark already keeps it out of CI,
  so all a blanket `xfail` adds is that the test stops reporting failures once the service comes
  back. A test of the old BioMart download had one, and a stale assertion of its own was reported as
  a routine xfail for months (#1098). Call `pytest.xfail()` from inside the test instead, only for
  the error that means the service can't be reached, so that every assertion stays live.
  `test_panther_http_accessible_with_user_agent` in `tests/datahandlers/test_pantherfamily.py` is
  the worked example: it xfails when the server can't be reached and fails on an HTTP error or an
  empty body.

- **Assert a count that comes from a live source as a bound, not an equality** — how many files,
  rows or attributes a service has can change without notice, and the failure then looks like a bug
  in Babel. Write `>= 2`, not `== 2`, and where a test needs an exact figure, derive it from the
  source in the same test. A value pinned in `config.yaml` is the exception: a test that fails when
  the source moves past the pin is doing its job.

- **Pin known-imperfect behavior, don't leave it unasserted** — when shipping a partial fix, assert
  the wrong-but-harmless behavior that remains, with a comment saying it pins current behavior, a
  link to the tracking issue, and an instruction to **invert** the assertion when the fix lands
  rather than delete it. Otherwise the eventual fix changes behavior nothing was watching. The
  worked example is `SPLIT_CASES` in `tests/datahandlers/test_ncbigene.py`: the #932 fix drops a
  shredded value's middle pieces by matching them against the row's intact `Full_name`, so a row
  that has *no* `Full_name` still leaks them —
  `shredded-value-without-full-name-keeps-middle-pieces` asserts that leak rather than ignoring it,
  and is the case to invert if that gap is ever closed.

- **`tests/babel_tests/` is not pytest** — an assertion about a CURIE's clique, type or label in a
  *finished build* is a BabelTest, and belongs on its issue. A `<issue>.yaml` there is the
  exception, with a `purpose` (`post-build`, `no-issue` or `long-term`) and a `justification`. The
  build runs them (`rule run_babel_tests`); pytest only checks that the files are well formed
  (`tests/model/test_babel_test_files.py`, `tests/reports/test_babel_tests.py`). See
  [`docs/PullRequests.md`](../docs/PullRequests.md) before adding or deleting one.
