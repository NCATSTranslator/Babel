# ChemicalParent conflation measurements

The ChemicalParent conflation (`src/createcompendia/chemicalparent.py`, described in
[`docs/Conflation.md`](../../Conflation.md#chemicalparent)) groups chemical cliques that are one
parent compound in different charge states, salts or hydrates.

## Charge states

- [`scripts/measure_protonation_groups.py`](scripts/measure_protonation_groups.py) replays the
  production grouping, without salts, over a published build's DuckDB `Edge.parquet` files. It
  reports group counts and sizes, the compendia each group spans, the carbon-free parent keys left
  ungrouped, and overlap with DrugChemical.
- [`scripts/write_carbon_free_parent_keys.py`](scripts/write_carbon_free_parent_keys.py) writes the
  carbon-free parent keys that script needs, from the UniChem and GtoPdb downloads, for a build
  that doesn't have them.
- [`2026jul22.md`](2026jul22.md) is its output for the 2026jul22 build, with the carbon rule. Its
  DrugChemical input is that build's DuckDB `filename=DrugChemical/Conflation.parquet`, and its
  carbon-free parent keys were written by `write_carbon_free_parent_keys.py` from a UniChem
  `structure.tsv.gz` downloaded 2026-11-16, months after the build. The carbon rule, with ammonia
  grouped anyway as `input_data/chemical_parent_carbon_free_groups.tsv` lists it, leaves 6,071
  parent keys (13,071 cliques) ungrouped, among them water, hydroxide and oxonium; and sulfuric
  acid, sulfate and hydrogen sulfate. Its last section lists the 103 of them with two or more
  curated cliques: the ones to review before adding a row to that list
  ([#1393](https://github.com/NCATSTranslator/Babel/issues/1393)). The other 5,968 have at most one
  clique with an identifier other than an InChIKey, PubChem CID or CAS number.

Re-run it against a new build before changing the grouping rule, and commit the new report beside
`2026jul22.md`.

## Salts and hydrates

- [`scripts/review_salt_components.py`](scripts/review_salt_components.py) measures how completely
  [`input_data/chemical_parent_components.tsv`](../../../input_data/chemical_parent_components.tsv)
  resolves the multi-component records in curated cliques. It ranks the unreviewed components that
  still block records, and writes a review sheet in the list's own columns. Its docstring has the
  commands. The first run splits UniChem's and GtoPdb's InChIs with RDKit and caches the result;
  later runs take a minute or two.
- [`salt-review-2025dec11.md`](salt-review-2025dec11.md) is the report after the last review round:
  92.8% of curated multi-component records resolve, and no unreviewed component blocks more than 5.
  It predates the change of lithium and strontium from `drop` to `keep`, so it counts their salts
  of organic anions as resolved; re-running the script updates it.

To extend the list, run the script, mark the top rows of the sheet `drop` (counterion or solvent) or
`keep` (anything else, including co-actives and metal centres), append them to the list, and re-run.
Stop when the remaining blockers are a long tail of rare components.
