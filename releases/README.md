# Babel Releases

Each release has a directory named after its **build**, holding the note as `README.md` and — for
most releases — an archive of that build's summary tables and provenance metadata. See
[`ARTIFACTS.md`](ARTIFACTS.md) for what the archived files are and how to read them.

For the Translator-named releases the build name is not the release name (`TranslatorFuguJuly2024`
was built as `2024jul13`); the note's own title still names the release.

A note links its build only when the build is a public release, in the public download directory
that [`../docs/Downloads.md`](../docs/Downloads.md) names, and `releases.yaml` marks it
`public: true`. A Translator-only release (`public: false`) has its outputs shared with Translator
teams alone, so its note names the build without a link.

A build's outputs on Stars are deleted to save space after a time (see the retention policy in
[`../slurm/README.md`](../slurm/README.md#retention-policy)). When one is, keep the build's name in
its note and write "(deleted from Stars to save space)" after it, in place of a public release's
link or of "a Translator-only build", so the note doesn't offer a build that is gone.

## General releases

- TODO

## Translator-specific releases

- [2026jul22](2026jul22/README.md) ([summary tables](2026jul22/reports/tables/))
- [2025sep1](2025sep1/README.md)
- [Babel 1.11](2025sep1/v1.11.md) — tagged but never deployed, so it has no build of its own; its
  changes first shipped in 2025sep1, and the note is filed there.
- [2025mar31](2025mar31/README.md)
- [2025jan23](2025jan23/README.md)
- [Translator "Hammerhead" November 2024](2024oct24/README.md)
- [Translator "Guppy" August 2024](2024aug18/README.md)
- [Translator "Fugu" July 2024](2024jul13/README.md)
- [May 2024](2024mar24/README.md)
- [December 2023](2023nov5/README.md)

## Between releases

[`unreleased/`](unreleased/) collects, as pull requests merge, the changes the next note has to
mention and the checks to make on the next build: one small file per pull request, named for its
number. [`docs/PullRequests.md`](../docs/PullRequests.md) says which pull requests add one and what
goes in it. To read them all in one place:

```bash
uv run python releases/scripts/draft_release_notes.py --unreleased
```

The draft of the next release starts from the files committed at its build's tag, since pull
requests keep merging while the build runs and a later one's change isn't in the build. Reading the
tag also means a release tagged from a branch other than `main` gets that branch's files and no
others. The checks become a checklist at the top of the draft, and the changes are listed under
`## Bugfixes` to triage. **Delete those files, and only those, in the commit that adds the note**: a
comment near the top of the draft has the `git rm` command naming them. A file added after the tag
stays for the next release. A file that changed after the tag by more than its ticks is drafted as
it was at the tag and listed in the same comment to trim by hand, so that what a later pull request
added isn't deleted untested; a file the checkout lacks is read from the tag. An entry also
committed at the previous release's tag is left out, since that note covered it: a build tagged
before the previous note was committed still has its files. Without a tag the draft reads every
file, including the `post-build` BabelTest files below, and deletes none: the comment lists each to
delete by hand once you have checked that its pull request is in the build.

The same goes for [`tests/babel_tests/`](../tests/babel_tests/), the BabelTests kept in the
repository rather than only on an issue. Each file there says why in its `purpose`. The draft's
`git rm` also names the build's `post-build` files, and each becomes a checklist item to check
the build against it first, so none is deleted without having been run. Each `no-issue` file
becomes a checklist item to move its BabelTests onto an issue. Each `long-term` file becomes a
checklist item to check the build against it too, and stays: nothing else runs those files. The item
says so when the file changed after the build's tag, or the build has no tag here, since the build
may then lack what the file asserts.

The `git rm` also names every bad-xref replay (`docs/sources/<SOURCE>/bad-xref-replays/`) committed
at the build's tag. A replay is evidence for the pull request that added its row, and once the build
has the row, the build's output and the row's BabelTests show what it does
([`docs/sources/MONDO/README.md`](../docs/sources/MONDO/README.md#how-long-a-replay-stays-and-what-lasts-instead)).
A replay added or changed after the tag stays, as the other files do.

## Preparing a release note

[`releases.yaml`](releases.yaml) records which Babel build shipped with which NodeNorm and NameRes
versions. It is the input to [`scripts/draft_release_notes.py`](scripts/draft_release_notes.py),
which drafts the mechanical parts of a new note -- the pull request list across all three
repositories, the upstream version bumps, and the per-compendium count table:

```bash
uv run python releases/scripts/draft_release_notes.py 2026jul22 \
    --build-dir /path/to/a/copy/of/the/build > releases/2026jul22/README.md
```

Add the new release to `releases.yaml` first; the entry below it supplies the comparison baselines,
so the pull request ranges are derived rather than remembered. The entry must say whether the build
is a public release (`public: true` or `public: false`), or the drafter stops. Then triage: every PR
comes out as an unchecked checklist item, to be promoted into the section it belongs in or deleted.
`## Bugfixes` leads the note and is deliberately empty: it is for behaviour a consumer may have
relied on that was wrong before and is right now, so they can check whether it affected their
analyses.

Archive the build's reports under the release name in the same pass, which is also what commits the
baseline the *next* release will be compared against:

```bash
uv run python releases/scripts/archive_build.py 2026jul22 --build-dir /path/to/a/copy/of/the/build
```

While the archive is open, check `bad_xref_pairs_unmatched` in any chemical compendium's
`metadata/*.yaml`: entries of `input_data/chemical_badxrefs.txt` that no concord row named in this
build. Most were fixed upstream and can be removed. One whose source renamed an identifier has come
back under the new one, which a `babel-inchikey-audit` run on the build shows
([`docs/tools/InchikeyAudit.md`](../docs/tools/InchikeyAudit.md)). `bad_xref_pairs_redirected`,
beside it, lists entries that name a ChEBI ID since retired. They still work; check that each one's
comment is still true of the entry that replaced it.

Read the report-only DuckDB checks too, the ones whose `expect` is `report` in the build's
`reports/duckdb/checks/summary.json`. They can't fail a build, so nobody sees their results
otherwise. Each check's `description` says what to look for. Compare the row counts with the
previous release's, and explain or file whatever is new. The summary keeps only the first 20 rows of
each check, and the full results aren't archived, so to see which rows are new in a longer one, run
the checks over the previous release's build and diff the TSVs
([`docs/tools/DuckDBChecks.md`](../docs/tools/DuckDBChecks.md)):

```bash
uv run babel-duckdb-checks <previous build> --check <name> --out data/duckdb-checks/<previous build>
```

The remaining steps -- bumping `release_name` and `previous_release` in `config.yaml`, adding the
index line above, and setting the previous note's `Next release:` link -- are listed in
[`docs/RunningBabel.md`](../docs/RunningBabel.md#archiving-a-builds-reports).
Claude Code users can run `/release-notes`, which walks the whole process.
