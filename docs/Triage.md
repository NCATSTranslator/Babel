# Babel Issue Triage

This document is a guide for Babel developers and project managers triaging and prioritizing
issues in the [Babel issue tracker] using the [Babel sprints GitHub project].

For guidance on how to file an issue — including what to include, how to fill in priority,
impact and size, and how to track when your issue will be addressed — see
[docs/NewIssue.md](./NewIssue.md).

---

## Triage guide (for developers)

### Triage checklist

When a new issue arrives, work through the following steps:

1. **Reproduce or understand the report.** Read the issue carefully. Can the problem be confirmed
   from the description? If not, ask the reporter for more information (e.g. which Babel build
   they are using, example identifiers).

2. **Check for duplicates.** Search for existing issues that describe the same problem. If a
   duplicate exists, close the new issue with a reference to the original (or add the new issue
   as a sub-issue of the original). Before closing it, move any automated tests in its description
   into the original's description: a closed issue's tests are run as regression tests, so a
   duplicate closed while the bug is still open fails on every run.

3. **Set Priority, Impact and Size.** If the reporter has filled these in, review them and adjust
   if necessary. If they are blank, set them now based on your assessment. Don't be shy about
   changing them in the future if necessary.

4. **Set the Component field.** Choose the appropriate **Component** value (see the Component
   table in [docs/NewIssue.md](./NewIssue.md#grouping-related-issues)) if that would be useful.
   This can help group together related issues and for filtering during sprint planning.

5. **Link to a parent issue.** If this issue is one instance of a broader known problem (e.g. a
   deprecated identifier source, or a class of missing cliques), set the **Parent issue** field.

6. **Set Status to Backlog.** Unless the issue is Critical and needs immediate scheduling, move
   it to the **Backlog** column.

7. **Add an automated test.** See the next section for how to embed tests directly in the issue
   description.

### Adding automated tests to issues

The [babel-validation] project can run automated checks against live NodeNorm and NameRes instances
that are triggered by issues. You can embed tests directly in an issue's description using two
syntaxes. A test in a comment never runs: the harness searches and parses the description only, so
add or correct a test by editing the description. To add a test to someone else's issue, append it
at the end of the description, below a line: see
[Tests added to someone else's issue](#tests-added-to-someone-elses-issue).

The harness scans this repository, NodeNormalization, NameResolution, babel-validation and
babel-explorer, so a test in an issue elsewhere (such as the Feedback repository) belongs in the
Babel issue it points to. NodeNorm tests run with GeneProtein and DrugChemical conflation both on,
whatever the deployment's default, so a `ResolvesWith` passes for two cliques that a conflation
joins. To test the cliques themselves, add `conflations=none` to the test's parameters
([Choosing Conflations](https://github.com/TranslatorSRI/babel-validation/blob/main/src/babel_validation/assertions/README.md#choosing-conflations)).
For the full workflow of answering a normalization report, including writing and checking these
tests, see [docs/issues/AGENTS.md](./issues/AGENTS.md).

The issue's description is where a BabelTest lives. A pull request may also copy one into
`tests/babel_tests/<issue>.yaml`, for a reason it states there, such as checking the build before
it is deployed ([PullRequests.md](PullRequests.md)). babel-validation never reads that copy, so
correct a test in the issue's description, which is the copy that runs, and in the file as well if
one exists.

#### Wiki syntax (single assertion)

```text
{{BabelTest|AssertionType|param1|param2|...}}
```

For example, to assert that two CURIEs resolve to the same clique:

```text
{{BabelTest|ResolvesWith|MESH:D014867|DRUGBANK:DB09145}}
```

#### YAML syntax (multiple assertions)

Use a fenced code block with the language tag `yaml` and a top-level property `babel_tests`:

````text
This can be inserted anywhere in the issue description.

```yaml
babel_tests:
  ResolvesWith:
    - ['MESH:D014867', 'DRUGBANK:DB09145']
  HasLabel:
    - ['MESH:D014867', 'Water']
```

Having text after the fenced code block (or multiple code blocks) is fine too.
````

#### Available assertion types

The assertion types are defined in [babel-validation][assertion types], whose README is generated
from the handler classes themselves. That page is canonical: it is always in sync with what the
harness can actually run, so link to it rather than copying the list here.

Use `{{BabelTest|Needed}}` as a placeholder if you know a test is needed but do not yet know the
exact expected values. It always fails, as a reminder.

An assertion type that the harness does not recognise is a hard failure regardless of whether the
issue is open or closed, so a typo or an invented name takes down the whole run rather than
failing quietly. This document used to carry its own copy of the assertion table, and that copy
drifted: until the forms were fixed, the preferred-name issue form pre-filled a `HasPreferredName`
assertion that has never existed. Check a name against the generated README rather than against
prose.

#### Checking an assertion you have written

From a [babel-validation] checkout, one issue at a time:

```shell
uv run pytest tests/github_issues/test_github_issues.py --target dev --issue 1038 -rsx
```

`--issue` accepts `1038`, `Babel#1038` or `NCATSTranslator/Babel#1038`, and resolves only within
the repositories listed under `Repositories` in `tests/targets.ini`. `--target` is one of `exp`,
`dev`, `ci`, `ci-es`, `test` or `prod`. A single issue takes a few seconds; every assertion in
every configured repository against one target takes well under a minute, so there is no reason
to wait for the nightly run to find out whether an assertion works:

```shell
uv run pytest tests/github_issues/test_github_issues.py --target dev -q -rf
```

Setup is `uv sync` plus a `GITHUB_TOKEN`. The repositories are public, so a token with **no scopes
at all** is enough — it is for the rate limit, not for access — and `GITHUB_TOKEN=$(gh auth token)`
works. Without a token these tests **skip rather than fail**, which is a green run that tested
nothing; check the summary says they ran.

Two caveats when checking work that was just edited. GitHub's search index lags roughly a minute
behind an edit, and the discovered issue list is cached, so delete
`~/.cache/babel-validation/issues_cache.json` before a full run. `--issue` fetches directly and
bypasses both.

#### What a pass or a failure means

The issue's own state decides the expected outcome, so the two are not read the same way:

- **Open issue** — the bug is not fixed, so its assertions are *expected* to fail and are reported
  as `xfail`. Writing an assertion for a bug that is still broken is the normal case, not a
  mistake.
- **Open issue whose assertions pass** — reported as a failure, because the `xfail` is strict.
  This is the signal that the bug is fixed and the issue can be closed. It is the main reason to
  add assertions to issues at all.
- **Closed issue** — its assertions must pass. A failure here is a regression. The harness reads
  only whether an issue is open or closed, not why it was closed, so this holds for an issue closed
  as a duplicate or as not planned too: move or delete its assertions when you close it that way.
- **`skipped`** — for one issue, the harness found no assertion in its body, usually a malformed
  `{{BabelTest|...}}` marker. If *every* issue is skipped, suspect a missing `GITHUB_TOKEN` first
  (see above); the skip reason that `-rs` prints tells the two apart.

Results for every configured repository, across all six environments, are published daily to the
[babel-validation dashboard]; filter by the *GitHub issues* kind.

#### Tests added to someone else's issue

If you filed an issue and find a section like this at the end of its description, below a line, one
of our developers added it:

> BabelTests added by @gaurav to
> [make this issue testable](https://github.com/NCATSTranslator/Babel/blob/main/docs/Triage.md#tests-added-to-someone-elses-issue).
> Nothing above the line was changed. Please correct these tests, add to them or delete them if this
> isn't what should be tested.

The block under it is a set of automated checks of what the fix should produce: which identifiers
should share a clique, or what type or label one should have. [babel-validation] runs them against
the deployed Node Normalization and Name Resolution services and publishes the results daily on the
[babel-validation dashboard]. While the issue is open, they are expected to fail. Once every one
passes, the fix has reached the deployment and the issue can be closed, and from then on they keep
running, so the problem can't come back unnoticed
([What a pass or a failure means](#what-a-pass-or-a-failure-means)). If they check the wrong thing,
edit or delete the block, or say so in a comment: we won't put back what you take out. The
[assertion types] are documented in babel-validation.

For developers: anyone who can edit an issue may add tests to it this way, whoever filed it, since a
test in a comment never runs. This holds in every repository the harness scans, not only this one:
NodeNormalization, NameResolution, babel-validation and babel-explorer too.

- **Everything above the line stays as its author wrote it**, mistakes included. GitHub keeps the
  old version, but few people look at it, and if we have misunderstood the report, an edit replaces
  a correct one with a wrong one under the reporter's name. Put a correction in a comment. The one
  exception is a BabelTest, as follows.
- **A test above the line may be fixed, moved or deleted**, since the harness reads the whole
  description and runs it along with yours. Fix or delete one that can't work as written, such as a
  leftover form default or an assertion type that doesn't exist: with it there, the issue can never
  show as fixed, and it fails on every run once the issue is closed. Move or delete the tests of an
  issue you are closing as a duplicate or as not planned. Change only the test, say what you changed
  and why in a comment, and in the opening line replace "Nothing above the line was changed" with
  "Only the BabelTest above the line was changed". If a test works but expects something you think
  is wrong, that is part of the report: ask its author in a comment first.
- **Don't put back what someone removed.** Look at the issue's edit history first (the *edited* menu
  at the top of the description). If tests were added before and have since been deleted or changed,
  leave them that way, and if they are still needed, file a sub-issue that carries them, as below.
- **Leave a blank line before the `---`.** Directly under a paragraph, `---` turns that paragraph
  into a heading instead of drawing a line.
- **Open with the line above**, with your own login, and keep its link as the full URL of this
  section in `docs/Triage.md` on `main`. Don't shorten it to `#tests-added-to-someone-elses-issue`
  or a relative path: in an issue, those point at the issue's own page, not at this file.
- **Then say what the tests expect** in a sentence or two, naming the issue or pull request that
  fixes it and linking the comment that explains the findings.
  [#559](https://github.com/NCATSTranslator/Babel/issues/559) and
  [#1165](https://github.com/NCATSTranslator/Babel/issues/1165) are examples.
- **Run the block** before relying on it
  ([Checking an assertion you have written](#checking-an-assertion-you-have-written)).
- **Mention the tests in the comment that explains the findings**, since the reporter may not notice
  an edit to the description.
- **Correct your tests by editing this section**, not by appending another.

If you can't edit the issue, or its tests were removed, file a sub-issue that carries the block, and
close the sub-issue when you close its parent. The harness goes by the open or closed state of the
issue that holds the test, so a sub-issue left open after its parent is fixed reports
`[XPASS(strict)]` every run, and its assertions never become regression tests. Or offer the block in
a comment for the author to add.

#### Gotchas

- **Writing about the syntax runs it.** A complete `{{BabelTest|...}}` marker is picked up wherever
  it appears in an issue body — inside backticks and inside quoted blocks included. When quoting an
  example in an issue, leave the closing braces off.
- **Issue-form examples go in `placeholder:`, never `value:`.** The forms in
  `.github/ISSUE_TEMPLATE/` show an example such as
  `{{BabelTest|ResolvesWith|curie1|curie2|curie3}}` as greyed-out placeholder text, which is not
  submitted. A `value:` *is* submitted when the
  reporter leaves the optional field alone, and becomes a real test about identifiers named `curie1`
  and `curie2` — one that fails for good once the issue is closed. An issue filed from an older
  version of a form may still carry such a default; delete it or fill it in, whoever filed the
  issue ([Tests added to someone else's issue](#tests-added-to-someone-elses-issue)).
- **Quote strings in the YAML form.** YAML 1.1 turns an unquoted `no`, `on` or `1.5` into a boolean
  or a float, which the harness rejects. This bites `HasLabel` labels and `SearchByName` queries.
- **`HasLabel` is exact and case-sensitive.** `aspirin` does not match `Aspirin`.
- **One issue's assertions are capped** at 100 assertions, 1,000 parameter lists, 1,000 parameters
  and 1,000 characters per parameter. Going over fails the whole issue rather than running part of
  it; split it across several issues.

### Sprint planning

Sprints are two weeks long. At the start of each sprint:

1. **Carry over unfinished items.** Any issues still **In progress** or **Ready** that were not
   completed automatically move to the next sprint.

2. **Review the backlog.** Sort the backlog by Priority (descending) then Impact (descending).
   Consider Size to avoid overloading a sprint — a sprint full of XL issues will not complete on
   time.

3. **Select issues for the sprint.** Choose the highest-priority issues that together represent a
   realistic amount of work for two weeks. Move selected issues to **Ready**.

4. **Adjust if needed.** An issue may be removed from the current sprint mid-sprint if it turns
   out to be much larger than estimated, or if a Critical issue arrives that must take precedence.
   In either case, the deferred issue should be the first candidate for the next sprint.

#### Heuristics for issue selection

- Prefer **Critical** issues regardless of impact.
- Among **High** and **Medium** priority issues, prefer those with **Enormous** or **High** impact.
- Prefer **XS** and **S** issues when a sprint already contains several large items — clearing
  small issues reduces backlog pressure.
- Issues with automated tests (see above) are easier to verify once fixed; prefer these when all
  else is equal.
- Group issues sharing the same **Parent issue** or **Component** — fixing a class of bugs together
  is more efficient than fixing them one at a time across different sprints.

[Babel issue tracker]: https://github.com/NCATSTranslator/Babel/issues/
[Babel sprints GitHub project]: https://github.com/orgs/NCATSTranslator/projects/36
[babel-validation]: https://github.com/TranslatorSRI/babel-validation
[assertion types]: https://github.com/TranslatorSRI/babel-validation/blob/main/src/babel_validation/assertions/README.md
[babel-validation dashboard]: https://translatorsri.github.io/babel-validation/
