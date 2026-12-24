# GO's cross-references in the process concord

`build_process_obo_relationships()` (`src/createcompendia/processactivitypathway.py`) writes
`concords/GO` from GO's `oboInOwl:hasDbXref` targets, read from UberGraph. Two constants beside it
decide what each target becomes:

- `GO_XREF_PREFIX_RENAMES` turns GO's spelling of a prefix into Babel's: `Reactome:` into `REACT:`,
  `TC:` into `TCDB:`. A test checks that no key is a prefix the Biolink Model registers for
  Pathway, BiologicalProcess or MolecularActivity, since that rename would turn identifiers the
  model ships into ones it doesn't.
- `GO_XREF_IGNORE_PREFIXES` drops `Wikipedia:` targets. GO links many terms to the Wikipedia
  article about them ([`GO:0006915`](http://purl.obolibrary.org/obo/GO_0006915) "apoptotic
  process" to `Wikipedia:Apoptosis`). An article title is not an identifier of a process, and it is
  not a [WikiPathways](https://www.wikipathways.org/) identifier either, which is what renaming
  `Wikipedia` to `WIKIPATHWAYS` made of it: 2026jul22's `concords/GO` has 505 such rows, such as
  `WIKIPATHWAYS:Opioid_receptor`, and none with the `WP<n>` shape of a real WikiPathways ID.

None of those 505 rows reached a compendium, by luck rather than design. `WIKIPATHWAYS` is
registered only for Pathway, so `write_compendium()` drops it from BiologicalProcess and
MolecularActivity cliques. Every row naming a Pathway-typed GO term is written twice (below), and
the overuse filter drops a doubled row.

## What dropping the Wikipedia rows does

[`replay.txt`](replay.txt) is the output of
[`scripts/replay_drop_wikipedia_xrefs.py`](scripts/replay_drop_wikipedia_xrefs.py) over 2026jul22's
`duckdb/Concord.parquet`, with that build's `duckdb/parquet/` for the cliques each CURIE was in:

```bash
uv run python docs/sources/GO/xref-renames/scripts/replay_drop_wikipedia_xrefs.py \
  <build>/duckdb/Concord.parquet --parquet-dir <build>/duckdb/parquet > replay.txt
```

The script also takes a build's `intermediate/process/concords/GO` directly. It runs in under a
second.

The process pipeline runs `remove_overused_xrefs(bothways=True)` over the GO concord, which drops
every row of a GO term that has two or more rows, and of a target that two or more rows name. So a
term with a Wikipedia link and one other xref lost both. Without the Wikipedia rows, 68 pairs
survive the filter that didn't before, and every pair that stops surviving is a Wikipedia row:

- 55 pair a GO term with a Reactome pathway it was apart from. 44 of them are kept, such as
  `GO:0006915` "apoptotic process" and `REACT:R-HSA-109581` "Apoptosis", and 11 are blocked (below).
  Each Reactome identifier was a clique of its own. The clique takes the GO term's type, so 43 of
  the 44 move from Pathway to BiologicalProcess; the other was already a MolecularActivity.
  2026jul22 already had 517 Reactome identifiers in BiologicalProcess cliques.
- 2 pair a GO activity with a TCDB family. One is kept:
  [`GO:0140358`](http://purl.obolibrary.org/obo/GO_0140358) "P-type transmembrane transporter
  activity" and `TCDB:3.A.3`, the P-type ATPase superfamily. That family is in no ids file, but TCDB
  is registered for MolecularActivity, so it ships in the GO term's clique. The other is blocked.
- 11 name MetaCyc or UM-BBD pathways. No process class registers those prefixes, so they are dropped
  on output.

## Pairs that are not equivalent

The Wikipedia rows had also been hiding bad mappings. GO's Reactome xrefs mirror the GO annotation
that Reactome gives each pathway, and an annotation can be much broader than the pathway: Reactome
annotates "HIV Infection" with [`GO:0016032`](http://purl.obolibrary.org/obo/GO_0016032) "viral
process". So the two sources agreeing on a pair doesn't show that it is an equivalence.

[`reviewed_pairs.tsv`](reviewed_pairs.tsv) names both sides of all 57 Reactome and TCDB pairs, with
a verdict on each and the reason. The 12 marked `block` are in `BAD_CONCORDS`
(`src/createcompendia/processactivitypathway.py`), which drops them before cliques are built.
Four of those were close calls, to be checked with the Translator community and then reported to GO
if they are wrong ([#1568](https://github.com/NCATSTranslator/Babel/issues/1568)).
[`scripts/review_gained_pairs.py`](scripts/review_gained_pairs.py) refreshes the names, keeps the
verdicts, and fails if a pair has no verdict or if the blocked pairs differ from `BAD_CONCORDS`:

```bash
uv run python docs/sources/GO/xref-renames/scripts/review_gained_pairs.py \
  <build>/intermediate/process/concords/GO --go-labels babel_downloads/GO/labels
```

GO can add another such xref at any time. To list the pairs a later build adds, run the script on
its concord with `--baseline` naming 2026jul22's.

The 738 Reactome and TCDB pairs that 2026jul22 already joined have not been reviewed, and some are
wrong ([#1576](https://github.com/NCATSTranslator/Babel/issues/1576)). To list every pair, reviewed
or not, pass `--baseline /dev/null`, with `--review` naming a scratch file so that the unreviewed
pairs are not written into `reviewed_pairs.tsv`.

[`replay_blocked_pairs.txt`](replay_blocked_pairs.txt) is what blocking them does to 2026jul22's
process cliques: it undoes those 12 joins, and lets no other xref through. To rebuild it:

```bash
uv run python docs/sources/GO/xref-renames/scripts/replay_blocked_pairs.py <build>/intermediate \
  > docs/sources/GO/xref-renames/replay_blocked_pairs.txt
```

## Rows written twice

`build_sets()` runs once for each of the three roots, and a term under both
[`GO:0007165`](http://purl.obolibrary.org/obo/GO_0007165) "signal transduction" and
[`GO:0008150`](http://purl.obolibrary.org/obo/GO_0008150) "biological_process" is written by both
runs. The overuse filter counts rows, so it takes a doubled row for a target that two terms claim,
and drops it: 132 pairs (114 of them Reactome) for 101 GO terms in 2026jul22. The disease
pipeline's MONDO concord had the same problem, and `write_mondo_concord()` writes each row once
([#1054](https://github.com/NCATSTranslator/Babel/issues/1054)). The process pipeline still writes
these rows twice. Section 1 of `replay.txt` counts them.
