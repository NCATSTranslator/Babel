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
  carbon-free parent keys that script needs, from the UniChem and GtoPdb downloads (and, with
  `--pubchem-inchikeys`, PubChem's `CID-InChI-Key.gz`, as the build rule reads), for a build that
  doesn't have them.
- [`2026jul22.md`](2026jul22.md) is its output for the 2026jul22 build, with the carbon rule. Its
  DrugChemical input is that build's DuckDB `filename=DrugChemical/Conflation.parquet`, and its
  carbon-free parent keys were written by `write_carbon_free_parent_keys.py` from a UniChem
  `structure.tsv.gz` downloaded 2026-11-16, months after the build. The rule leaves 6,072 parent
  keys (13,076 cliques) ungrouped, among them water, hydroxide and oxonium; ammonia and ammonium;
  and sulfuric acid, sulfate and hydrogen sulfate.

Re-run it against a new build before changing the grouping rule, and commit the new report beside
`2026jul22.md`.

## Salts and hydrates

- [`scripts/review_salt_components.py`](scripts/review_salt_components.py) measures how completely
  [`input_data/chemical_parent_components.tsv`](../../../input_data/chemical_parent_components.tsv)
  resolves the multi-component records in curated cliques. It ranks the unreviewed components that
  still block records, and writes a review sheet in the list's own columns. Its docstring has the
  commands. The first run splits UniChem's, GtoPdb's and PubChem's InChIs with RDKit and caches the
  result; later runs take a minute or two.
- [`salt-review-2025dec11.md`](salt-review-2025dec11.md) is the report after the last review round:
  92.8% of curated multi-component records resolve, and no unreviewed component blocks more than 5.
  It predates the change of lithium and strontium from `drop` to `keep`, so it counts their salts
  of organic anions as resolved; re-running the script updates it.

To extend the list, run the script, mark the top rows of the sheet `drop` (counterion or solvent) or
`keep` (anything else, including co-actives and metal centres), append them to the list, and re-run.
Stop when the remaining blockers are a long tail of rare components.
