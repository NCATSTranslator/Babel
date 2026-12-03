# UMLS "Cell or Molecular Dysfunction" (T049) as PhenotypicFeature

The disease/phenotype pipeline types UMLS concepts with the semantic type "Cell or Molecular
Dysfunction" (T049, tree number `B2.2.1.2.2`) as `biolink:PhenotypicFeature`. It used to type them
as `biolink:Disease`, which put concepts such as `UMLS:C0012860` "DNA Damage" into answers about a
gene's diseases (#1328). The reason is a comment beside the map in `write_umls_ids()`, in
`src/createcompendia/diseasephenotype.py`.

This directory measures that change without a rebuild.

## How it was measured

[`count_t049_retyping.py`](count_t049_retyping.py) runs the pipeline's UMLS map through
`umls.write_umls_ids()` with T049 as each type, then replays `classify_disease_clique()` over a
finished build's Disease and PhenotypicFeature compendia with each set of UMLS types. Its docstring
has the command, and what it does not model: `umls_mesh_ownership`, and CUIs new since the build.

The output here was produced from:

- `MRSTY.RRF` from UMLS 2026AA, the `umls_version` in `config.yaml` when this was written;
- the 2026jul22 build's `compendia/Disease.txt` and `compendia/PhenotypicFeature.txt`, and its
  `intermediate/disease/ids/`, all from `https://stars.renci.org/var/babel_outputs/2026jul22/`.
  The intermediates there are dated four months after the compendia, so they may have been copied
  in later; the replay types every one of the build's 440,951 disease and phenotype cliques as the
  build did, which it could not if they were far out of step.

## Results

[`output/summary.json`](output/summary.json) has the counts, and
[`output/retyped_cliques.tsv`](output/retyped_cliques.tsv) every clique whose type changes.

- **5,519 CUIs** change from Disease to PhenotypicFeature: those whose first mapped semantic type in
  `MRSTY.RRF` is T049. Every one is in a 2026jul22 clique.
- **5,332 cliques** change from Disease to PhenotypicFeature, about 4,550 of them a CUI alone.
  66 cliques holding a retyped CUI stay Disease, because a MONDO or HP term or a majority of their
  members says so, and 117 were PhenotypicFeature already.
- **About 4,200 of the 5,332 have names that look like sequence variants or genetic alterations**
  ("EGFR NM_005228.3:c.2239_2247del9", "PMS1 Gene Mutation", "t(9;11)(p21.3;q23.3)"), by the
  name-only heuristic `VARIANT_LIKE` in the script. They are not diseases, but they are not
  phenotypic features either. The disease/phenotype pipeline cannot emit a variant type, so they
  become PhenotypicFeature with the rest; giving them a type of their own is a separate change.
