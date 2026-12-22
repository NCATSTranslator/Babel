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
MolecularActivity cliques. In 2026jul22 every row naming a Pathway-typed GO term was written twice
(below), and the overuse filter drops a doubled row.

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

- 55 join a GO term to a Reactome pathway it was apart from, such as `GO:0006915` "apoptotic
  process" and `REACT:R-HSA-109581` "Apoptosis". Each Reactome identifier was a clique of its own.
  The clique takes the GO term's type, so 54 of them move from Pathway to BiologicalProcess; the
  other was already a MolecularActivity. 2026jul22 already had 517 Reactome identifiers in
  BiologicalProcess cliques. One pair is a looser match than the rest:
  [`GO:0044238`](http://purl.obolibrary.org/obo/GO_0044238) "primary metabolic process" with the
  narrower `REACT:R-HSA-71291` "Metabolism of amino acids and derivatives", which is GO's own
  mapping.
- 2 join a GO activity to a TCDB family ([`GO:0140358`](http://purl.obolibrary.org/obo/GO_0140358)
  "P-type transmembrane transporter activity" and `TCDB:3.A.3`). Neither TCDB family is in an
  ids file, but TCDB is registered for MolecularActivity, so both ship in the GO term's clique.
- 11 name MetaCyc or UM-BBD pathways. No process class registers those prefixes, so they are dropped
  on output.

## Each row written once

`build_sets()` runs once for each of the three roots in `GO_XREF_ROOTS`, and a term under both
[`GO:0007165`](http://purl.obolibrary.org/obo/GO_0007165) "signal transduction" and
[`GO:0008150`](http://purl.obolibrary.org/obo/GO_0008150) "biological_process" is returned by both
walks. The overuse filter counts rows, so a row written once per walk reads as a target two GO terms
claim, and is dropped. `ubergraph.write_concord_from_roots()` writes each row once, as it does for
MONDO's two roots ([#1054](https://github.com/NCATSTranslator/Babel/issues/1054)). A pipeline test,
`tests/pipeline/test_overuse_filtered_concords.py`, fails on a built concord that repeats a row the
overuse filter reads.

[`replay_write_once.txt`](replay_write_once.txt) is the output of
[`scripts/replay_write_once.py`](scripts/replay_write_once.py), which replays the process cliques
over 2026jul22's `intermediate/process/` with the GO concord written each way, Wikipedia rows left
out of both:

```bash
uv run python docs/sources/GO/xref-renames/scripts/replay_write_once.py <build>/intermediate \
  --labels babel_downloads/GO/labels > replay_write_once.txt
```

It runs in a couple of seconds. 2026jul22's GO concord repeats 114 of its non-Wikipedia rows, for 90
GO terms. Written once, they make 75 new cliques, each a Pathway-typed GO term and the Reactome
pathway it maps to, such as [`GO:0007219`](http://purl.obolibrary.org/obo/GO_0007219) "Notch
signaling pathway" and `REACT:R-HSA-157118`. 44 of them also hold the GO term's UMLS CUI. Every
part was a Pathway clique already, so no identifier changes type, and no clique splits. The other
GO terms with repeated rows have two or more xrefs, which the overuse filter drops either way.
