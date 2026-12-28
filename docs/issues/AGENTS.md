# Responding to normalization reports

How to answer a report that Babel's output is wrong for a particular identifier. These are reports
that two results are "the same thing", that one result is two things, that a CURIE has the wrong
label or type, or that a name lookup puts the wrong result first. They come in through Translator's
private Feedback tracker, the ARAX and other reasoner trackers, NodeNormalization, and this
repository. Answering a report doesn't mean opening other files in this directory, so a coding agent
won't load this one by itself. The root `AGENTS.md` points to it instead.

For a report from the Feedback tracker, read [`docs/FeedbackTriage.md`](../FeedbackTriage.md) first:
it covers claiming the report, where its drafted reply is kept, and the confidentiality rules that
come with it. This page is for finding the cause, whichever tracker the report came from.

The worked example is the duplicate-drug reports of November 2026:

- reports: [RTXteam/RTX#2952](https://github.com/RTXteam/RTX/issues/2952), #1215 and
  Translator Feedback report 1438;
- the issues filed by cause: #1206, #1207, #1208, #1209 and #1232;
- the stopgap: PR #1211.

Read those threads for the shape of a complete answer.

## 1. Find out which build each deployment serves

A report names an environment ("on test", "in ARAX CI"), and each NodeNorm and NameRes deployment
serves one Babel build. Ask it, through its `/status`:

```bash
curl -s https://nodenorm-es.test.transltr.io/status | jq .babel_version
```

The deployments and their keys (`dev`, `exp`, `ci`, `test`, `prod`) are `NODENORM_INSTANCES` and
`NAMERES_INSTANCES` in
[`src/utils/translator_services.py`](../../src/utils/translator_services.py). They match
babel-validation's `tests/targets.ini` and the `target=` keys that Babel Explorer uses. A report
against an older build than dev may already be fixed: check before investigating.

## 2. Compare the CURIEs

```bash
uv run babel-compare-resolution <CURIEs from the report> --name <each drug name> --target dev --target test
```

[`docs/tools/CompareResolution.md`](../tools/CompareResolution.md) describes the output. It covers
what used to be done by hand:

- each CURIE's clique, with and without GeneProtein and DrugChemical conflation;
- the same-named cliques that NameRes knows about;
- how each pair of separate cliques' InChIKeys relate;
- identifiers that two cliques share;
- a Babel Explorer link and a draft `babel_tests` block.

Put working files in a `data/<report>/` directory, as AGENTS.md says.

## 3. Find the cause

The relation the tool prints narrows the cause; confirming it takes the source data.

- **Go to each source's own record**, not to what Babel or UniChem made of it: the downloaded file
  in `babel_downloads/` (GtoPdb's `ligands.tsv`, which has an `InChIKey` column), or the source's
  API (PubChem's PUG REST, `/rest/pug/compound/cid/<cid>/property/InChIKey/JSON`). #1206 and
  #1207 were found this way. UniChem's key for a GtoPdb ligand or a PubChem CID differed from the
  source's own, and since cliques form on an exact InChIKey, the identifier left its drug.
- **"Why are these joined?"** is answered by the concords that fed the build:
  [babel-explorer](https://github.com/TranslatorSRI/babel-explorer)'s `xrefs` command.
  **"What did Babel decide?"** is answered by the build: NodeNorm, or the DuckDB `Edge` table,
  which can be queried in place over HTTP (see `docs/DataFormats.md`). Never answer the second
  from concords. AGENTS.md's Debugging section says why.
- **Check where the clique's label comes from.** A clique gets its preferred label from one member.
  In 2026jul22, a GtoPdb ligand in a stereo-unspecified clique lent it the drug's name, so a record
  nobody would otherwise have noticed showed up as a second copy of the drug.
  HMDB does the same: many of its records have a stereo-unspecified structure and the drug's name,
  so fixing GtoPdb (#1212) leaves those duplicates in place. Read every member's label, not just
  the one shown.

### Causes seen so far

| What the tool shows | Cause | Tracked in |
|---|---|---|
| Same skeleton; one has no stereo layer | A stereo-unspecified record beside the stereo-specific drug. Babel keeps them apart on purpose; joining them is a conflation. | #1232 (rule 2 of #1173) |
| The same, and the drug's GtoPdb ID is in the stereo-less clique | UniChem's stereo-stripped GtoPdb structures | #1206 (fixed by #1212, merged after 2026jul22) |
| A PubChem CID in a clique of its own, whose key differs from what PubChem publishes | UniChem's InChIKey for the CID is wrong | #1207 (fix: #1213) |
| A PubChem CID in a clique of its own, whose key PubChem itself publishes, with a different first block from the drug's | A tautomer: PubChem and ChEBI draw the drug differently (tetracycline) | #1208 |
| Same skeleton, different stereo layers, with the drug's MeSH and RxNorm IDs split between the cliques | Two sources give the drug two different specified structures | #1208 |
| Same structure, different protonation; or a salt or hydrate | A charge state or a salt | #1173, #1214 (ChemicalParent conflation) |
| No InChIKey, with the same name across GtoPdb, ChEMBL and UNII | A biologic with no structure, unlinked across sources | #1209 |
| An identifier in two cliques, one typed `biolink:Protein` | A UMLS CUI typed T116 "Amino Acid, Peptide, or Protein", claimed by both Protein and a chemical compendium; NodeNorm serves one copy at random. Only dev and exp show it in both cliques, so compare there. | #308 (fix for CUIs whose MeSH descriptor is in a chemical tree: #1124, merged after 2026jul22) |
| A UMLS CUI alone in a `biolink:Drug` clique, beside the chemical clique holding the DrugBank ID that MRCONSO gives the CUI (a `DRUGBANK` `IN` atom) | The CUI's only semantic type is T121 "Pharmacologic Substance", which the chemical pipeline does not select, so it falls to leftover UMLS. Check its MRSTY and MRCONSO rows. | #1326, under #302 (fix: #1187) |
| A UMLS CUI whose clique's label is the CUI itself, or a UMLS CUI that returns `null` | Every English atom of the CUI is suppressed, usually obsolete, so it has no label. Check its MRCONSO `SUPPRESS` column. Since the fix for #70, no `ids/UMLS` includes such a CUI, so it returns `null` unless another source's concord puts them in a clique (`docs/sources/UMLS/cuis-without-usable-atom/`). | #70; naming them from suppressed atoms: #1503 |
| Two cliques that a row of `drugchemical.tsv` joins, still apart with DrugChemical conflation on | The build skips the row, because one of its CURIEs is now only in the Protein compendium (lactase's `MESH:D043322`). 11 of 2026jul22's 35 rows are skipped, eight of them for this. | #1439, under #131 (redesign: #849) |
| With DrugChemical conflation on, a drug comes back under another drug's name | The group is led by the wrong clique. RxNorm's `has_form` joins trastuzumab to its conjugate trastuzumab emtansine, and the larger clique leads. | #223; choosing the leader: #322 |
| `null` from NodeNorm ES with conflation on, though the CURIE resolves with it off and on NodeNorm Redis | Another clique in its conflated group leads cliques in two compendia, and NodeNorm ES answers `null` for the whole group. Not the CURIE's own clique. | biothings/NodeNormalizationAPI#65 |

### Not duplicates

Say so in the reply, and guard them with `DoesNotResolveWith` so that no future fix merges or
conflates them:

- a class and its member: ChEBI's class of erythromycins, and erythromycin A;
- an HCPCS procedure code ("INJECTION, AZITHROMYCIN, 500 MG ADMINISTERED") and the drug;
- an RxNorm combination product (omeprazole / sodium bicarbonate) and one of its ingredients, though
  DrugChemical conflation joins some of these by mistake (#1459), and a guard for one of those
  fails;
- a racemate and an enantiomer that is a separate drug: omeprazole and esomeprazole (#559),
  citalopram and escitalopram;
- a PubChem deposit that really is another stereoisomer, whatever its depositor named it.

The racemate case also runs the other way. Milnacipran is sold as the racemate, so its
stereo-unspecified clique *is* the drug. #1232 records this so its conflation rule leaves it alone.

**Guard a pair that a conflation is meant to join with `conflations=none`** (section 6), such as a
drug and its stereo-unspecified record, which Babel keeps in separate cliques on purpose. Without it
the guard fails as soon as #1232 or a stopgap row joins the two.

### Name-lookup reports: reproduce the UI's order first

Most name-lookup reports come from the Translator UI, which re-sorts NameRes's results before
showing them (NCATSTranslator/NameResolution#314 describes how, with links to the code). It sorts by
a score, lowest first:

- **The score is an edit distance**, between the search text and the first of the result's synonyms
  that contains it, minus 10. If none contains it, the score is the distance to the closest synonym,
  with nothing taken off. A gene is scored on its symbol instead, with the 10 taken off if any of
  its synonyms contains the search text.
- **Ties put diseases first, then genes, then everything else**, and keep NameRes's order within
  each group.
- **Only the first 40 results are shown**, of the 100 the UI asks NameRes for.

The re-sort can move a result either way:

- **Up**: a clique NameRes ranks 16th can be third in the UI because it has the search text as a
  synonym. What keeps it from first is then the other cliques that carry the same synonym (#1186),
  not NameRes's ranking.
- **Down**: containing the search text does not put a result first. For "postural orthostatic" with
  the Disease filter, NameRes ranks
  [`MONDO:0011479`](http://purl.obolibrary.org/obo/MONDO_0011479) "postural orthostatic tachycardia
  syndrome" first, but these rules put it 11th, behind shorter names such as "orthostatic
  proteinuria" that do not contain the text at all.

Work out the order the reporter saw before deciding which of the two to blame, and which fix, a
Babel stopgap, a NameRes issue or a change to the UI, would change it.

### Wrong-type reports: find every member that votes

A clique's type is decided by its members: in the disease/phenotype pipeline,
`classify_disease_clique()` trusts MONDO, then HP, then MP (always PhenotypicFeature), and only then
a majority of the members' types, with ties going to Disease. A clique with a typed member from any
of those three takes that member's type, and the other members' votes never count. An EFO
measurement class votes as a PhenotypicFeature, and can make a clique that wins that vote a
ClinicalFinding (see the function's docstring).

So before blaming one identifier's mapping, look up the type every member gets from its own `ids/`
file. "Genomic Instability" (#1328) was Disease because its UMLS semantic type said Disease *and*
won a tie against its MeSH descriptor's PhenotypicFeature. Then check where an identifier would go
if its mapping were dropped rather than changed: an unclaimed UMLS CUI falls to leftover UMLS, which
types it from the Biolink Model's own semantic-type mapping.

## 4. File one Babel issue per cause

- Search first, closed issues included. A match turns "file" into "comment on" or "reopen".
- Write one issue per cause, not one per report. A report usually holds several causes (RTX#2952
  held six), and one cause usually spans several reports (#1206 explains both RTX#2952 and
  Feedback#1438).
- When a broad issue turns out to hold a piece that can be scheduled on its own, split it into a
  sub-issue:
  `gh api -X POST repos/NCATSTranslator/Babel/issues/<parent>/sub_issues -F sub_issue_id=<id>`,
  where `<id>` is the new issue's numeric `id` from `gh api repos/NCATSTranslator/Babel/issues/<N>`,
  not its number. #1232 was split from #1173 this way.
- The Babel issue carries the BabelTests. babel-validation doesn't scan the Feedback or reasoner
  repositories, so tests placed there are never run.

## 5. Stopgap: manual DrugChemical rows

When the real fix is a code change for a later release, a row in
`input_data/manual_concords/drugchemical.tsv` can join two cliques under DrugChemical conflation in
the meantime (PR #1211).

- The file has **CRLF line endings**. Edit it in a way that keeps them: Python's text mode
  rewrites every line. Check that `git diff --stat` shows only the rows you meant to change.
- Every row needs a citation in its `url` column: the GitHub issue URL, or a Feedback report as
  "Translator Feedback report N" (`input_data/manual_concords/README.md`).
  `tests/createcompendia/test_drugchemical.py` fails on anything else. A stopgap row cites the
  Babel issue, not the report. A temporary row cites the issue
  whose fix makes it redundant, and says so in its `notes`, so that one `grep` finds the set to
  delete. #1210 asks for a build report that flags redundant rows.
- Search the issues for a `DoesNotResolveWith` that names the same pair without `conflations=none`,
  closed issues included: the row makes it fail, and in a closed issue that is reported as a
  regression.
- Check that the issue a row cites tests the cliques with `conflations=none` (section 6). Otherwise
  the row makes its assertions pass before the cause is fixed, which reads as an issue ready to
  close. Add the same pair with `conflations=DrugChemical` to test the row itself.
- A row only takes effect with `drug_chemical_conflate=true`. Say that in the reply, because a
  client that doesn't set the flag sees no change.
- Each CURIE in a row must resolve to a chemical-compendium clique, or the row is skipped
  (`_validate_and_apply_manual_concords()`). Check them on dev before adding the row.
- A row can't choose which clique leads the group, and the leader gives the group its identifier and
  name, so a row can put the wrong record in front of the drug. To see each group's leader, and
  which rows are skipped, replay the file over a finished build: PR #1337 adds a script for that in
  `docs/conflation/manual-rows/`.

## 6. Write BabelTests

AGENTS.md ("GitHub pull requests and issues") gives the basics and the assertion types;
[`docs/Triage.md`](../Triage.md#adding-automated-tests-to-issues) gives the syntax. What tripped us
up:

- **The harness reads issue bodies only.** A `babel_tests` block in a comment is never run.

- **It scans five repositories:** NCATSTranslator Babel, NodeNormalization and NameResolution, and
  TranslatorSRI babel-validation and babel-explorer.

- **Decide whether the test is about the cliques or about what users see.** A NodeNorm assertion
  runs with GeneProtein and DrugChemical conflation both on, whatever the deployment's default, so
  it sees the "With conflation" column of `babel-compare-resolution`. Add `conflations=none` as the
  last parameter to ask about the cliques beside it, or name the one conflation to turn on
  ([Choosing Conflations](https://github.com/TranslatorSRI/babel-validation/blob/main/src/babel_validation/assertions/README.md#choosing-conflations)):

  ```yaml
  babel_tests:
    ResolvesWith:
      - ['MESH:D017328', 'RXCUI:50166', conflations=none]          # one clique (#1208)
      - ['MESH:D017328', 'RXCUI:50166', conflations=DrugChemical]  # joined by a stopgap row (#1211)
  ```

  - **An issue about cliques needs `conflations=none`**: two CURIEs that should share one, or a
    clique's own label or type. Without it, two cliques that a conflation joins pass a
    `ResolvesWith`, and `HasLabel` and `ResolvesWithType` see the whole group: a protein with its
    gene is a `biolink:Gene`.
  - **Leave it out when a conflation is an acceptable answer**, as for a rule that conflates (#1232)
    or two results that users should see as one.
  - #1214's ChemicalParent conflation isn't one the option can name, so it can't be tested yet.
  - NameRes assertions and `Needed` don't take the option, and a misspelled one is an error for the
    whole issue.

- **Counting:** a `ResolvesWith` list of three CURIEs counts as three assertions, so "9 failing out
  of 22" is per CURIE, not per list.

- **Assert what the fix should produce**, and add guards: `Resolves` for every CURIE, so that a
  failure can't hide a CURIE that stopped resolving altogether, and `DoesNotResolveWith` for each
  not-duplicate.

- **Run a block before relying on it.** This repository has no command for checking an issue's tests
  or a draft yet (#1234), so run it from a sibling checkout. It needs `GITHUB_TOKEN`:

  ```bash
  cd ../babel-validation
  GITHUB_TOKEN=$(gh auth token) uv run pytest tests/github_issues --target dev --issue 'NCATSTranslator/Babel#1206' -rxX
  ```

  An open issue should show as `XFAIL`, listing only the assertions its fix should change.

- **Someone else's issue:** never edit its text, except to fix, move or delete a BabelTest in it
  that can't work as written or whose issue is being closed as a duplicate or not planned, and say
  so in a comment. Do append tests at the end of the body, below a `---` line. `docs/Triage.md`
  ("Tests added to someone else's issue") has the rule, for every repository the harness scans, and
  the line to open with, which links reporters to an explanation. Then say what the tests expect and
  link the comment whose statements they check. #559, #1165 and #530 are examples. If you can't edit
  the issue, or its tests were removed, file a sub-issue carrying the block, or offer it in a
  comment for the author to add.

  First see whether tests were added before and taken out. This lists the body's versions, newest
  first, and prints nothing for one never edited. `tests=true` below a newer `tests=false` means
  that someone removed them, so don't put them back. If tests are there but may have been changed,
  read the versions themselves: `diff` holds each one's full text.

  ```bash
  gh api graphql --paginate -F n=<N> -f query='
    query($n: Int!, $endCursor: String) {
      repository(owner: "NCATSTranslator", name: "Babel") { issue(number: $n) {
        userContentEdits(first: 25, after: $endCursor) {
          pageInfo { hasNextPage endCursor } nodes { editedAt editor { login } diff } } } } }' \
    --jq '.data.repository.issue.userContentEdits.nodes[] | "\(.editedAt) \(.editor.login) tests=\(
      .diff // "" | test("babel_tests:|\\{\\{BabelTest"; "i"))"'
  ```

  Then append or correct the block. `gh issue edit` replaces the whole body, so sending back a copy
  read earlier would undo any edit the author has made since. This sends yours only if the body is
  still the one you started from. The second read goes to a file, not straight into `diff`, because
  a pipe hides a failed read: if both reads failed, two empty bodies would match, and the edit would
  replace the author's whole description with your block.

  ```bash
  cd data/<report>
  gh issue view <N> --repo NCATSTranslator/Babel --json body --jq .body > before.md &&
    cp before.md after.md    # then add or correct tests in after.md, and nothing else
  gh issue view <N> --repo NCATSTranslator/Babel --json body --jq .body > now.md &&
    diff before.md now.md &&
    gh issue edit <N> --repo NCATSTranslator/Babel --body-file after.md
  gh issue view <N> --repo NCATSTranslator/Babel --json body --jq .body | diff before.md -
  ```

  If either read before the edit fails, or the first `diff` prints anything, nothing was sent: start
  again from the first command. The last `diff` should show only the tests. If it shows more,
  restore the author's text and tell the maintainer.

## 7. Reply to the reporter

- **Draft first.** Write each reply to `data/<report>/` and have a maintainer review it before it is
  posted. A reply speaks for the project.
- **Fully qualify every cross-repository reference.** In another repository a bare `#1211` means
  *that* repository's #1211, and in this one `Feedback#1438` doesn't link at all. Write
  `NCATSTranslator/Babel#1211`, and give a Feedback report its owner in the same way. A qualified
  reference also puts the reply in the linked issue's timeline. (In a file in this repository, write
  "Translator Feedback report 1438" instead: the tracker's address stays out of those.)
- **Give one row per drug:** what is going on, what changes in the next release (and whether that
  needs `drug_chemical_conflate=true`), and the issue tracking it. Link a Babel Explorer comparison
  for each row (`babel_explorer_url()`; TranslatorSRI/babel-explorer#76 tracks documenting the
  link format), so the reporter can see each deployment change as fixes roll out.
- **An interim reply is worth sending.** The linked issues and PRs change colour as they close and
  merge, which shows progress before there is time for a final report.
- **Write each paragraph on one line.** Don't hard-wrap GitHub text; AGENTS.md covers this.
- **Correct a wrong reply with a new comment, not an edit.** GitHub notifies no one of an edited
  comment, so a correction made that way is easy to miss. Reopen the issue if it is closed and add
  a comment saying what was wrong, or open a new issue for it.
