# What each manual DrugChemical row does

A row of
[`input_data/manual_concords/drugchemical.tsv`](../../../input_data/manual_concords/README.md#drugchemicaltsv)
can be skipped, or can put the wrong clique at the head of a conflation, and a build only says so in
its log. [`scripts/replay_manual_rows.py`](scripts/replay_manual_rows.py) shows what the rows do
before a build: it runs the production `build_conflation()` (`src/createcompendia/drugchemical.py`)
over the cliques of a finished build that the rows touch. It takes about a minute, where the rule
itself needs 96 GB. Its docstring says how to run it and what it needs.

[`2026jul22.md`](2026jul22.md) is its report on the rows in this checkout, replayed on 2026jul22.
Run it again after adding or removing a row.

## Reading the report

- **Does the replay match the build?** The script first replays the rows the build was made with. A
  leader that differs from the build's own means that an input is wrong, often an `icRDF.tsv` from
  another date, so settle that before reading the rest.
- **Rows to look at** lists the applied rows that may do harm:
  - The group is led by a stereo-unspecified record, ahead of a clique that specifies the same
    skeleton. The leader gives the group its identifier and preferred name, so the drug would be
    served as the vaguer record.
  - The two sides are still in different groups, because `glom()` refused the merge.
- **Skipped rows** do nothing. "Only in Protein" means that the identifier was a chemical when the
  row was written and is now a protein. No other row can bring it into a DrugChemical conflation,
  which holds chemicals only ([#849](https://github.com/NCATSTranslator/Babel/issues/849) is the
  redesign).
- **Every row** names each group's leader, which is worth reading too: the script only recognises a
  bad leader by its InChIKey, so it can't tell that a biologic is led by a different drug.

## What it can't show

- **Anything outside the cliques of that build.** A source or a typing rule that has changed since
  then can move an identifier, so confirm the result in the next build's
  `metadata/DrugChemical.yaml` (`count_concords_skipped`) and `conflation/DrugChemical.txt`.
- **The order of name-lookup results**, which NameRes decides.

It needs a build whose `duckdb/` directory has `Concord.parquet` and the DrugChemical
`Conflation.parquet`. `--duckdb-dir` takes a local directory or the directory's URL as it is, so a
build served over HTTP needs no download first (six minutes, against one from local files).
2025dec11 has neither table, and 2026jul22, which has both, is a Translator-only release, so ask the
maintainer for a copy. [#1609](https://github.com/NCATSTranslator/Babel/issues/1609) tracks naming a
public release here once one has both.
