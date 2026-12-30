# Pull requests and Babel's output

Babel is built one pull request at a time, and each is tested as thoroughly as it can be alone:
unit tests, a replay over a finished build's intermediate files, a source-impact report. But the
pipeline only runs whole at a full build, which takes days and happens a few times a year. Until
then, what a pull request says it does to the output ("these 540 CUIs now normalize to their GO
term") is a prediction. By the time a build can confirm it, the pull request merged months ago and
nobody remembers what it predicted.

So a pull request that will change the output writes its prediction down where it can be checked
later. This page says what to write, where, and what happens to it after the merge. Nothing fails
a pull request that leaves it out: it is guidance for whoever writes the pull request, which is
often a coding agent, and for its reviewer.

## What a pull request records

A pull request that changes what a consumer sees (which CURIEs normalize, what they normalize
with, their type or their label) records one or two things:

1. **BabelTests on the issue it closes.** The description says `Closes #N`, and issue `N` has a
   `babel_tests` block asserting the state the change should produce, with `Resolves` guards for
   what it must not break. [Triage.md](Triage.md#adding-automated-tests-to-issues) has the syntax.
   babel-validation runs the block against every deployed NodeNorm and NameRes, so it says when
   the fix reaches the servers (and so when to tell whoever reported the problem), and once the
   issue is closed it keeps running as a regression test.
2. **If the change is worth a line in the release note, or a check on the next build** (see "The
   unreleased-changes file" below), **a file of its own, `releases/unreleased/<pull request
   number>.md`**, naming `#N`: a line under "Changes consumers will notice" for the release note,
   and an item under "To check on the next build" saying that the BabelTests on `#N` pass.

Where the BabelTests go depends on the issue:

- **A reported problem** gets them on the reporter's issue, appended at the end of its description
  below a `---` line
  ([Tests added to someone else's issue](Triage.md#tests-added-to-someone-elses-issue)). If you
  can't edit it, or someone removed its tests, file a sub-issue that carries the block and close
  both: `Closes #<parent>, closes #<sub-issue>`.
- **A change with no issue**: suggest one to the maintainer rather than filing it unasked. A
  change nobody would file an issue about, such as moving to a source's new release, may do
  without BabelTests and record its checks in the `releases/unreleased/` file alone.
- **The output changes in a way BabelTests can't express**, such as a benchmark, a count in a
  report or a file format: the `releases/unreleased/` file alone, saying what to look at on the
  next build and what value means it passed.

A pull request that doesn't change the output (a refactor, a logging change, a new report, docs,
tests, developer tools, CI) records nothing, with one exception: removing an override that no
longer does anything, as the next section describes.

[#1213](https://github.com/NCATSTranslator/Babel/pull/1213) is the worked example. It closes
[#1165](https://github.com/NCATSTranslator/Babel/issues/1165) and
[#1207](https://github.com/NCATSTranslator/Babel/issues/1207), whose descriptions carry the
assertions, and [`releases/unreleased/1213.md`](../releases/unreleased/1213.md) names both issues.

## Removing an override that no longer does anything

A bad-xref row that matches nothing, a manual concord row that is skipped or a type override that
never applies can be removed without changing the output. But once it is gone, nothing in the
repository would notice the error it was for coming back, or say why it was safe to remove. So the
pull request closes an issue for that error, which holds the explanation and the BabelTests. If
the error returns, the failing test leads straight to both.

- **One issue for each error**, not for each row: two rows that cut one wrong mapping share an
  issue. Search closed issues first, since the error may already have one with the right tests.
- **The issue says** what the error was; why the override is dead, which is usually that the source
  fixed it, that Babel now filters it out, or that an identifier was renamed (in which case the
  error may be back under the new one); how that was checked; and where to look if a test fails.
- **Find the cause rather than inferring it from the row matching nothing.** Whether the source
  fixed the error or only a filter of Babel's hides it decides what to do if it returns.
- **The tests assert the output without the error**: `DoesNotResolveWith` for the pair, and
  `ResolvesWith` for where each identifier belongs. They should already pass on dev. One that
  fails means the error reaches the output by another route, which needs its own fix.
- **Close it through the pull request** (`Closes #N`). Until the merge, babel-validation reports it
  as `[XPASS(strict)]`, which is expected. Don't put these tests on an issue that stays open: it is
  one strict expected failure, so nobody would see one of them break.

[#1555](https://github.com/NCATSTranslator/Babel/issues/1555) (fixed by the source),
[#1556](https://github.com/NCATSTranslator/Babel/issues/1556) (filtered out by Babel) and
[#1484](https://github.com/NCATSTranslator/Babel/issues/1484) (manual DrugChemical rows that were
skipped) are examples.

## BabelTests in the repository

A BabelTest belongs on an issue. `tests/babel_tests/` holds the exceptions, each saying which of
three reasons it is there for:

- **`post-build`**: an assumption worth checking against a build's own output as soon as it
  finishes, before it is deployed. The release that was checked against it deletes it.
- **`no-issue`**: it couldn't be put on an issue, because GitHub was down or there was no way to
  write one. A sub-issue is the route for an issue nobody here can edit, so this is rare. The next
  release's draft asks for it to be moved onto an issue.
- **`long-term`**: any other reason to keep it here for good.

A copy of an issue's block is none of these, however long or intricate the block is: the issue
holds it just as well, and the copy on the issue is the one babel-validation runs.

```yaml
# tests/babel_tests/1489.yaml
issue: 1489
pull_request: 1461
purpose: post-build
justification: >-
  Check on the next build, before it is deployed, that the EFO measurement no longer normalizes to
  the disease (#1461); the assertions stay on #1489.
babel_tests:
  DoesNotResolveWith:
    - ["EFO:0803536", "MONDO:0005301"]
  ResolvesWithType:
    - ["biolink:ClinicalFinding", "EFO:0803536"]
    - ["biolink:Disease", "MONDO:0005301"]
```

- **`justification` says why the test is here** rather than only on an issue, for a reviewer to
  judge. A file without `purpose` and `justification` fails the unit tests.
- **The file is named for its issue**, so two pull requests for one issue meet in one file. When a
  later pull request adds to it, `pull_request` becomes a list (`[1213, 1300]`). A file for a
  sub-issue is named for the sub-issue, which is the one carrying the block. A file with no issue
  at all takes its pull request's number as both `issue` and `pull_request`.
- **babel-validation never reads these files.** A `post-build` copy of an issue's block is checked
  against the build; the block on the issue is what runs against the deployments, so correct a
  test in both places.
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
assertions describe the output after the change, not before it. Running every issue's BabelTests
against a build's own output, to report what the build will fix before it is deployed, is
[#916](https://github.com/NCATSTranslator/Babel/issues/916).

## The unreleased-changes file

```markdown
# Pull request 1213

## Changes consumers will notice

- PubChem compounds get the InChIKey PubChem publishes for them, instead of UniChem's copy, which in
  2026jul22 differed for 2.47 million CIDs, almost all in the stereo layer. …

## To check on the next build

- [ ] The BabelTests on #1165 and #1207 pass.
```

- **The file, not the description, is what the release note is drafted from.** The note's other
  input is the list of merged pull requests by title, and whoever writes it may not have time to
  open each description, so the title has to say what the change does too. The files have three
  properties a description lacks. A release takes only the files committed at its build's tag, so
  a pull request that is written up but never merges contributes nothing. A release tagged from a
  branch other than `main` gets exactly the entries on that branch. And each release deletes the
  files it used, so the directory always holds exactly what no release note has covered yet.
- **One file per pull request, named for its number.** So open the pull request first, as a draft,
  and add the file once it has a number. A shared list was the first design and doesn't work:
  every pull request appends to it, and GitHub reports a conflict between any two that do. It
  doesn't honour `merge=union`, which git does.
- **A title line, `# Pull request N` or `# Issue N`, then either or both sections, each a flat
  list.** Nothing else: the release-note drafter reads these files, and a paragraph under a heading
  would be lost. A check is a checkbox. The drafter joins an item's lines with spaces, so give a
  command as inline code with no `\` at a line break, not as a fenced block: after joining, a `\`
  escapes the space, and the command can fail while still printing the number that means it passed.
- **Write each entry for someone who was not there**: what changed, for how many identifiers, and
  what a consumer would see. For a check, say what to look at and what value means it passed.
- **A file is for anything the next build or its release note will need**: a line the note should
  carry, or something to do or check while making the run and in the validation period after it.
  That covers a change to many identifiers or a whole class of them (a source added or dropped, a
  prefix renamed, a typing rule changed), something a consumer has to act on (a file format, a
  field, how a clique's preferred identifier is chosen), and a change to the build that whoever
  runs it should know about (a new report to read, a step the release now includes, a rule's
  memory). A fix to one clique or a few, such as a bad-xref row, or a routine bug or performance
  fix, needs no file, and nor does a refactor, a test, a doc change or a developer tool the build
  doesn't run: the release note's pull request list names them by title, and the BabelTests on a
  fix's issue say when it reaches the servers. A reminder to undo a
  workaround once upstream fixes it goes in a comment beside the workaround, not here.
- **A check that no pull request owns**, such as one an issue asks for, is named for the issue and
  titled `# Issue N`, so a later pull request for the issue can add to it. Leave another pull
  request's file alone unless it is wrong.

`uv run python releases/scripts/draft_release_notes.py --unreleased` prints every file's entries in
one place, and `tests/test_draft_release_notes.py` checks that every file parses.

## After the merge

1. **Merge.** GitHub closes the issue. Its fix is in `main` and in no build, so on every deployed
   NodeNorm its assertions still fail, and the
   [babel-validation dashboard](https://translatorsri.github.io/babel-validation/) shows a closed
   issue failing, which is how it reports a regression. The issue's "To check on the next build"
   item in the pull request's `releases/unreleased/` file is what says this one is expected; for
   a fix too small for a file, that the issue closed after the last build's tag says the same.
2. **Build.** Check the build against the `post-build` files in `tests/babel_tests/`. Once it is
   on Exp, run the assertions for every issue named under "To check on the next build" (the command
   above, with `--target exp`) and tick off the ones that pass. Then look on the dashboard for any
   other issue closed since the last build that still fails on Exp.
3. **A failure means the change didn't do what it said.** Reopen the issue with a comment naming
   the build and the assertion that failed. If it has a file in `tests/babel_tests/`, delete it in
   the same commit that records the failure: every file there is a claim that the code in that
   commit satisfies it, and this one has just been shown not to. The pull request that fixes it
   adds the file back.
4. **Release.** The entries move from `releases/unreleased/` into the note of the first release
   whose build contains the pull request, and the build's `post-build` BabelTest files and
   bad-xref replays are deleted with them ([`releases/README.md`](../releases/README.md)). The
   BabelTests on the issues stay, as regression tests for every later deployment, and so do the
   `long-term` files, which each release's draft has checked against its build.
