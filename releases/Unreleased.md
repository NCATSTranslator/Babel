# Unreleased changes

What has merged since the last release that the next release note has to mention, and what has to
be checked on the next build. A pull request adds its own entry here, in the same pull request as
the change, while whoever made the change still knows what it does to the output. When a release is
cut, its entries move into that release's note and this file goes back to its headings.

It holds two kinds of entry, and most pull requests add neither:

- **A change a consumer will notice**: identifiers that start or stop normalizing, cliques that
  merge, split or change type, a label or a file format that changes. These become the note's
  `## Bugfixes` and `## Areas that changed substantially`.
- **A check on the next build**: something a pull request could not verify without a full run,
  such as a benchmark to compare, a report to read, or a count a replay predicted.

A refactor, a test, a doc change or a new developer tool needs no entry; the pull request list that
`scripts/draft_release_notes.py` drafts already covers those.

Write each entry as one list item that names its pull request or issue, and write it for someone
who was not there: what changed, for how many identifiers, and what a consumer would see. For a
check, say what to look at and what value means it passed.

## Changes consumers will notice

- _Pending #1131._ About 9,500 UMLS-only `BiologicalProcess` and `MolecularActivity` cliques join
  the clique of the GO term they name, because process CUIs are now mapped to GO through GO's
  preferred terms only. A CUI that normalized to itself now normalizes to a GO term.
- _Pending #1131._ About 540 UMLS CUIs for signaling pathways now normalize to their GO term as
  `biolink:Pathway`. They used to normalize alone, as `biolink:MolecularActivity`,
  `biolink:PhysiologicalProcess` or `biolink:BiologicalProcess`, because the build dropped them from
  `Pathway.txt` (#1285).

## To check on the next build

- [ ] _Pending #1131._ The BabelTests on #1285 pass, and `reports/process_completeness.txt` reads
  `Missing identifiers: 0`. It listed 379 CUIs in 2026jul22.
- [ ] #1288: take the member-level duplicate counts, per prefix and pair of compendia, from
  `reports/duckdb/duplicate_curies.tsv` as the ratchet's baseline. Do it with #1158.
