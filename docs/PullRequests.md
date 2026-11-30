# Pull requests and Babel's output

Babel is built one pull request at a time, and each is tested as thoroughly as it can be alone:
unit tests, a replay over a finished build's intermediate files, a source-impact report. But the
pipeline only runs whole at a full build, which takes days and happens a few times a year. Until
then, what a pull request says it does to the output ("these 540 CUIs now normalize to their GO
term") is a prediction. By the time a build can confirm it, the pull request merged months ago and
nobody remembers what it predicted.

So a pull request that can change the output writes its prediction down in a form a build can be
checked against. This page is the rule, how to follow it, and what happens to the record after the
merge.

## What a pull request carries

A pull request that changes what a consumer sees (which CURIEs normalize, what they normalize
with, their type or their label) carries three things:

1. **A closing reference to an issue with BabelTests.** The description says `Closes #N`, and
   issue `N` has a `babel_tests` block asserting the state the change should produce, with
   `Resolves` guards for what it must not break.
   [Triage.md](Triage.md#adding-automated-tests-to-issues) has the syntax.
2. **The same assertions in [`tests/babel_tests/N.yaml`](../tests/babel_tests/).**
3. **A file of its own, `releases/unreleased/<pull request number>.md`**, naming `#N`: a line
   under "Changes consumers will notice", and an item under "To check on the next build" saying
   that the BabelTests on `#N` pass.

Two kinds of pull request carry less:

- **The output changes in a way BabelTests can't express**, such as a benchmark, a count in a
  report or a file format. It needs the `releases/unreleased/` file alone, saying what to look at
  on the next build and what value means it passed.
- **The output doesn't change**: a refactor, a logging change, a new report. It needs the
  `no-output-change` label. Say in the description why the output is the same, and a maintainer
  adds the label; it is a claim someone else has accepted, so don't add it to your own pull
  request.

A pull request that only touches documentation, tests, developer tools, CI or release notes needs
none of this, and the check below passes it without a label.

[#1110](https://github.com/NCATSTranslator/Babel/pull/1110) is the worked example. It closes
[#1109](https://github.com/NCATSTranslator/Babel/issues/1109), whose assertions are in
[`tests/babel_tests/1109.yaml`](../tests/babel_tests/1109.yaml), and
[`releases/unreleased/1110.md`](../releases/unreleased/1110.md) names the issue.

## The BabelTest file

```yaml
# tests/babel_tests/1109.yaml
issue: 1109
pull_request: 1110
babel_tests:
  DoesNotResolve:
    - "UniProtKB:P0DP24|P0DP23|P0DP25"
  Resolves:
    - "NCIT:C16375"
  DoesNotResolveWith:
    - ["NCIT:C16375", "UniProtKB:P0DP24"]
```

- **The file is named for its issue**, so two pull requests for one issue meet in one file. When a
  later pull request adds to it, `pull_request` becomes a list (`[1110, 1300]`). Only a file for an
  issue that was closed by hand, with no pull request to name, leaves `pull_request` out.
- **`babel_tests` is the issue's block**, in the same syntax, and may hold more: a guard that
  matters to this change but that nobody would file an issue about belongs here. Say why in a YAML
  comment.
- **Each entry under an assertion is one params list.** `- [A, B]` is one assertion about `A` and
  `B`; `- A` and `- B` are two assertions about one CURIE each. For `HasLabel`, that means
  `- ["MONDO:0005578", "arthritic joint disease"]`.
- **Quote anything YAML might not read as a string.** An unquoted `no`, `on` or `1.5` becomes a
  boolean or a number and the file is rejected.
- **`Needed` is not allowed.** It is the placeholder for an open issue with no assertion yet, and
  every file here has to pass.

`uv run babel-tests check` checks every file: its structure, and, through
[babel-validation](https://github.com/TranslatorSRI/babel-validation/blob/main/src/babel_validation/assertions/README.md),
that each assertion exists and has the right number of parameters. The unit tests run the same
checks. To write the file from the issue, and to see what a deployment says about it:

```shell
GITHUB_TOKEN=$(gh auth token) uv run babel-tests import --issue 1109 --pr 1110
uv run babel-tests run 1109 --nodenorm https://nodenormalization-sri.renci.org/
```

A fix that hasn't been built is expected to fail there, which is the point: the assertions describe
the output after the change, not before it. [`docs/tools/BabelTests.md`](tools/BabelTests.md) has
the rest of the command.

### Why the assertions are written twice

The copy on the issue is the one babel-validation runs, daily, against every deployed NodeNorm and
NameRes. It answers "is this fixed in what people are using?", and it is what tells us to reopen an
issue when a release doesn't deliver.

The copy in the repository is tied to a commit. An issue's open or closed state follows `main`, so
a build cut last month can't fairly be held to an issue closed yesterday. The files in the
build's own checkout are exactly the assertions that code claims to satisfy, they are reviewed in
the same diff as the change, and a build can read them without calling GitHub.
`rule run_babel_tests` runs them at the end of every build.

## The unreleased-changes file

```markdown
# Pull request 1110

## Changes consumers will notice

- Three malformed identifiers stop normalizing (#1109): `UniProtKB:P0DP24|P0DP23|P0DP25`, …

## To check on the next build

- [ ] The BabelTests on #1109 pass (`tests/babel_tests/1109.yaml`).
```

- **One file per pull request, named for its number.** So open the pull request first, as a draft,
  and add the file once it has a number. A shared list was the first design and doesn't work:
  every pull request appends to it, and GitHub reports a conflict between any two that do. It
  doesn't honour `merge=union`, which git does.
- **A title line, then either or both sections, each a flat list.** Nothing else: the release-note
  drafter reads these files, and a paragraph under a heading would be lost. A check is a checkbox.
- **Write each entry for someone who was not there**: what changed, for how many identifiers, and
  what a consumer would see. For a check, say what to look at and what value means it passed.
- **A change a consumer will notice** is identifiers that start or stop normalizing, cliques that
  merge, split or change type, a label or a file format that changes. A refactor, a test, a doc
  change or a new developer tool needs no file; the release note's pull request list covers those.
- **A check that no pull request owns**, such as one an issue asks for, is named for the issue.

`uv run python releases/scripts/draft_release_notes.py --unreleased` prints every file's entries in
one place, and `tests/test_draft_release_notes.py` checks that every file parses.

## The check

`babel-check-pr` reads a pull request's changed files, description and labels, and says what is
missing:

```shell
uv run babel-check-pr          # the current branch's pull request
uv run babel-check-pr 1131     # another one, from a checkout of its branch
```

The `check-output-tracking` workflow runs it on every pull request, and again when the
description or the labels change. It passes when any of these is true:

- the pull request touches nothing that decides the output: nothing under `src/` (apart from
  `src/tools/`) or `input_data/`, and neither `config.yaml` nor `Snakefile`;
- it has the `no-output-change` label, or is a Dependabot upgrade;
- it adds or changes a file in `releases/unreleased/` or in `tests/babel_tests/`.

For each BabelTest file it adds or changes, it also checks that `pull_request` names this pull
request and that `releases/unreleased/<this pull request>.md` names the file's issue, and for a new
file that the description closes that issue. A new file in `releases/unreleased/` has to be named
for this pull request, or for an issue the description mentions. The lists of paths and the reasons
for them are constants in `src/tools/output_tracking/check.py`.

A pull request that copies in the BabelTests of pull requests that merged earlier names none of
them as its own, so it takes the label.

It cannot tell whether the assertions are true, or whether they cover the change. That is what
review is for, and what the next build finds out.

## After the merge

1. **Merge.** GitHub closes the issue. Its fix is in `main` and in no build, so on every deployed
   NodeNorm its assertions still fail, and the
   [babel-validation dashboard](https://translatorsri.github.io/babel-validation/) shows a closed
   issue failing, which is how it reports a regression. The issue's "To check on the next build"
   item in the pull request's `releases/unreleased/` file is what says this one is expected.
2. **Build.** `rule run_babel_tests` runs every file in `tests/babel_tests/` against the build's
   own Parquet exports and writes `reports/duckdb/babel_tests.tsv`, one row per result.
   `rule assert_babel_tests_pass` then fails the build if any assertion is false. It fails late:
   every other output is complete and the report is there to read, and only
   `reports/duckdb/done`, and so `rule all`, is withheld.
3. **A failure means the change didn't do what it said**, or the build is wrong. Never edit an
   assertion until it passes. If the build is wrong, fix it. Otherwise reopen the issue with a
   comment naming the build and the assertion that failed, and delete its file from
   `tests/babel_tests/` in a commit on the release branch: every file there is a claim that the
   code in that commit satisfies it, and this one has just been shown not to. Re-running the rule
   then passes, and the pull request that fixes the issue adds the file back.
4. **Deploy.** Once the build is on Exp, babel-validation runs the copies on the issues against it.
   Tick off the "To check on the next build" items in `releases/unreleased/`; a closed issue that
   still fails there, when the build's own check passed, is a difference between the build and what
   was loaded, or one of the known differences in [`docs/tools/BabelTests.md`](tools/BabelTests.md).
5. **Release.** The entries move from `releases/unreleased/` into the release's note
   ([`releases/README.md`](../releases/README.md)). The BabelTest files stay, as regression tests
   for every later build.
