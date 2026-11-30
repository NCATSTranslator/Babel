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
  such as a benchmark to compare, a report to read, or a count a replay predicted. For a pull
  request with a file in `tests/babel_tests/`, it is one item saying the BabelTests on its issue
  pass. Until the next build ships, that item is also what says the closed issue's failing result
  on a deployed NodeNorm is expected, not a regression.

A refactor, a test, a doc change or a new developer tool needs no entry; the pull request list that
`scripts/draft_release_notes.py` drafts already covers those.
[`docs/PullRequests.md`](../docs/PullRequests.md) says which pull requests need an entry, and
`babel-check-pr` checks for one.

Write each entry as one list item that names its pull request or issue, and write it for someone
who was not there: what changed, for how many identifiers, and what a consumer would see. For a
check, say what to look at and what value means it passed.

## Changes consumers will notice

- #1110 (#1109): three malformed identifiers stop normalizing: `UniProtKB:P0DP24|P0DP23|P0DP25`,
  `UniProtKB:P0DTC1|P0DTD1` and `UniProtKB:P0DJD7|P0DJD9|P0DJD8`. NCIt lists several SwissProt
  accessions for one concept, and the build joined them into one CURIE that led a `Protein` clique.
  The NCIt concepts behind them still normalize, to cliques of their own and no longer to a
  UniProtKB identifier: [`NCIT:C16375`](http://purl.obolibrary.org/obo/NCIT_C16375) "Calmodulin",
  [`NCIT:C184960`](http://purl.obolibrary.org/obo/NCIT_C184960) "SARS-CoV-2 3C-Like Proteinase
  Nsp5" and [`NCIT:C225339`](http://purl.obolibrary.org/obo/NCIT_C225339) "Pepsin A".

## To check on the next build

- [ ] #1110: the BabelTests on #1109 pass (`tests/babel_tests/1109.yaml`).
- [ ] #1288: take the member-level duplicate counts, per prefix and pair of compendia, from
  `reports/duckdb/duplicate_curies.tsv` as the ratchet's baseline. Do it with #1158.
