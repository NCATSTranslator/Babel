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
  later pull request adds to it, `pull_request` becomes a list (`[1110, 1300]`).
- **When the block is on a sub-issue**, because its parent is an issue you can't edit
  ([`docs/Triage.md`](Triage.md), "Adding automated tests to issues"), the file is named for the
  sub-issue, and the description closes both: `Closes #<parent>, closes #<sub-issue>`. The
  sub-issue is the one babel-validation reads, so it is the one a failed build reopens (step 3 of
  "After the merge"); `babel-check-pr` asks only that the description close the issue the file is
  named for.
- **A pull request with no issue to close names the file for itself**, with its own number as both
  `issue` and `pull_request`. That suits a change nobody would file an issue about, such as moving
  to a source's new release
  ([`tests/babel_tests/1457.yaml`](https://github.com/NCATSTranslator/Babel/blob/main/tests/babel_tests/1457.yaml)).
  babel-validation reads only issues, so nothing runs these assertions against a deployed NodeNorm:
  the `releases/unreleased/` file has to name the test file, so that someone does. Prefer an issue
  for anything a user could report.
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

`tests/model/test_babel_test_files.py` checks every file's structure in the unit tests.
`src/model/babel_test_files.py` is the reader. Whether an assertion name exists and has the right
number of parameters is defined by
[babel-validation](https://github.com/TranslatorSRI/babel-validation/blob/main/src/babel_validation/assertions/README.md),
so check a new block there before committing it:

```shell
# from a babel-validation checkout; GITHUB_TOKEN=$(gh auth token) if it isn't set
uv run pytest tests/github_issues --target dev --issue 'NCATSTranslator/Babel#1109'
```

An open issue whose fix hasn't been built is expected to fail there, which is the point: the
assertions describe the output after the change, not before it.

### Why the assertions are written twice

The copy on the issue is the one babel-validation runs, daily, against every deployed NodeNorm and
NameRes. It answers "is this fixed in what people are using?", and it is what tells us to reopen an
issue when a release doesn't deliver.

The copy in the repository is tied to a commit. An issue's open or closed state follows `main`, so
a build cut last month can't fairly be held to an issue closed yesterday. The files in the
build's own checkout are exactly the assertions that code claims to satisfy, they are reviewed in
the same diff as the change, and a build can read them without calling GitHub. Running them
automatically at the end of a build is
[#916](https://github.com/NCATSTranslator/Babel/issues/916).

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
- **A title line, `# Pull request N` or `# Issue N`, then either or both sections, each a flat
  list.** Nothing else: the release-note drafter reads these files, and a paragraph under a heading
  would be lost. A check is a checkbox.
- **Write each entry for someone who was not there**: what changed, for how many identifiers, and
  what a consumer would see. For a check, say what to look at and what value means it passed.
- **A change a consumer will notice** is identifiers that start or stop normalizing, cliques that
  merge, split or change type, a label or a file format that changes. A refactor, a test, a doc
  change or a new developer tool needs no file; the release note's pull request list covers those.
- **A check that no pull request owns**, such as one an issue asks for, is named for the issue and
  titled `# Issue N`. That title is what lets a later pull request for the issue amend the file:
  `babel-check-pr` never counts an edit to a file titled for another pull request.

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
  `src/tools/`) or `input_data/` but Markdown files, and neither `config.yaml` nor `Snakefile`;
- it has the `no-output-change` label, or is a Dependabot upgrade;
- it adds or changes a file in `tests/babel_tests/`, or a file in `releases/unreleased/` named for
  this pull request, or titled `# Issue N` for an issue its description mentions. Deleting a file
  there, or editing one that belongs to another pull request, records nothing, even when the
  description mentions that pull request.

For each BabelTest file it adds or changes, it also checks that `pull_request` names this pull
request and that `releases/unreleased/<this pull request>.md` names the file's issue, and for a new
file that the description closes that issue. For a file numbered for the pull request itself, it
checks instead that the unreleased file names the test file. A new file in `releases/unreleased/`
has to be named for this pull request, or titled `# Issue N` for an issue the description
mentions. Any other file in `tests/babel_tests/`, such as a `.yml` or one in a subdirectory, fails
the check whatever else the pull request changes: nothing reads it, so it would assert nothing. The
lists of paths and the reasons for them are constants in `src/tools/output_tracking/check.py`.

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
2. **Build.** Once the build is on Exp, run the assertions for every issue named under "To check
   on the next build" (the command above, with `--target exp`) and tick off the ones that pass.
3. **A failure means the change didn't do what it said.** Reopen the issue with a comment naming
   the build and the assertion that failed, and delete its file from `tests/babel_tests/` in the
   same commit that records the failure: every file there is a claim that the code in that commit
   satisfies it, and this one has just been shown not to. The pull request that fixes it adds the
   file back.
4. **Release.** The entries move from `releases/unreleased/` into the note of the first release
   whose build contains the pull request ([`releases/README.md`](../releases/README.md)). The
   BabelTest files stay, as regression tests for every later build.
