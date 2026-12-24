# UMLS "Cell or Molecular Dysfunction" (T049) as PhenotypicFeature

The disease/phenotype pipeline types UMLS concepts with the semantic type "Cell or Molecular
Dysfunction" (T049, tree number `B2.2.1.2.2`) as `biolink:PhenotypicFeature`. It used to type them
as `biolink:Disease`, which put concepts such as `UMLS:C0012860` "DNA Damage" into answers about a
gene's diseases ([#1328](https://github.com/NCATSTranslator/Babel/issues/1328)). Biolink has mapped
T049 to PhenotypicFeature since 4.6.0. A comment beside the map in `write_umls_ids()`, in
`src/createcompendia/diseasephenotype.py`, says why the disease pipeline still claims these
concepts.

This directory measures that change without a rebuild.

## How it was measured

[`count_t049_retyping.py`](scripts/count_t049_retyping.py) runs the pipeline's UMLS map through
`umls.write_umls_ids()` with T049 as each type, then replays `classify_disease_clique()` over a
finished build's Disease and PhenotypicFeature compendia with each set of UMLS types. For each
clique whose type changes, it rebuilds the node with `NodeFactory.create_node()` under the old and
the new type, to see which member leads it and whether any is dropped. Its docstring has the
command, and what it does not model: `umls_mesh_ownership`, and CUIs new since the build.

The output here was produced from:

- `MRSTY.RRF` from UMLS 2026AA, the `umls_version` in `config.yaml` when this was written;
- the 2026jul22 build's `compendia/Disease.txt` and `compendia/PhenotypicFeature.txt`, and its
  `intermediate/disease/ids/`, all from `https://stars.renci.org/var/babel_outputs/2026jul22/`.
  The intermediates there are dated four months after the compendia, so they may have been copied
  in later; the replay types every one of the build's 440,951 disease and phenotype cliques as the
  build did, which it could not if they were far out of step.

The UMLS files come from the pipeline's own download, which needs `UMLS_API_KEY` set:
`uv run snakemake babel_downloads/UMLS/MRSTY.RRF --cores 1` writes `MRSTY.RRF` and `MRCONSO.RRF`
to `babel_downloads/UMLS/`, and leaves the unzipped release, `MRHIER.RRF` included, in
`babel_downloads/UMLS/<umls_version>/META/`, the directory `ncit_breakdown.py` takes as
`--umls-meta`.

## Results

[`output/summary.json`](output/summary.json) has the counts, including the retyped cliques counted
by kind: whether the name looks like a variant, the clique's size, and the prefix of its new leader.
[`output/retyped_cliques_sample.tsv`](output/retyped_cliques_sample.tsv) lists every clique whose
preferred identifier changes and up to five examples of each kind. Pass the script
`--full-tsv data/t049/retyped_cliques.tsv` for all 5,332, which are too many to commit.

- **5,519 CUIs** change from Disease to PhenotypicFeature: those whose first mapped semantic type in
  `MRSTY.RRF` is T049. Every one is in a 2026jul22 clique.
- **5,332 cliques** change from Disease to PhenotypicFeature, about 4,550 of them a CUI alone.
  66 cliques holding a retyped CUI stay Disease, because a MONDO or HP term or a majority of their
  members says so, and 117 were PhenotypicFeature already.
- **70 of the 5,332 get a new preferred identifier**, because the two classes rank prefixes
  differently. All 5,332 are led by their UMLS CUI as Disease, and the rebuild reproduces each of
  those leaders. As PhenotypicFeature, 43 are led by an NCIt term instead, since PhenotypicFeature
  ranks `NCIT` above `UMLS` and Disease ranks it below: `UMLS:C0333865` "Cytologic atypia" becomes
  `NCIT:C8326`. The other 27 are led by an HP term, such as `UMLS:C0969675` "Uniparental
  Heterodisomy", which becomes `HP:0032383`. None of the 27 HP terms is in the build's `ids/HP`, so
  `classify_disease_clique()` gets no type from them and falls through to the members' vote; 26 of
  the 27 cliques are just the HP term and the retyped CUI. The sample lists all 70. No clique loses
  a member: PhenotypicFeature registers every prefix these cliques hold.
- **About 4,200 of the 5,332 have names that look like sequence variants or genetic alterations**
  ("EGFR NM_005228.3:c.2239_2247del9", "PMS1 Gene Mutation", "t(9;11)(p21.3;q23.3)"), by the
  name-only heuristic `VARIANT_LIKE` in the script. They are not diseases, but they are not
  phenotypic features either. They become PhenotypicFeature with the rest until
  [#1339](https://github.com/NCATSTranslator/Babel/issues/1339) gives them
  `biolink:SequenceVariant`; the next section is why that is a change of its own.

## Telling variants from phenotypes

[`ncit_breakdown.py`](scripts/ncit_breakdown.py) looks for something in UMLS that separates the two,
and writes [`output/ncit_summary.json`](output/ncit_summary.json),
[`output/ncit_ancestors.tsv`](output/ncit_ancestors.tsv) and
[`output/sequence_variation_not_variant_like.tsv`](output/sequence_variation_not_variant_like.tsv).
It reads `MRSTY.RRF`, `MRCONSO.RRF` and `MRHIER.RRF` from the same UMLS 2026AA release.

- **The semantic types can't.** Every T049 CUI has T049 as its only semantic type, and T049 has no
  children in the semantic network.
- **NCIt's hierarchy mostly can.** 4,053 of the 5,519 CUIs have an NCIt path. Under
  [`NCIT:C97926`](http://purl.obolibrary.org/obo/NCIT_C97926) "Molecular Sequence Variation", 3,370
  names look like variants and 101 do not; under
  [`NCIT:C6825`](http://purl.obolibrary.org/obo/NCIT_C6825) "Numerical Chromosomal Abnormality", 35
  do and 181 do not; and under [`NCIT:C3367`](http://purl.obolibrary.org/obo/NCIT_C3367) "Finding",
  [`NCIT:C16956`](http://purl.obolibrary.org/obo/NCIT_C16956) "Pathologic Process" and
  [`NCIT:C17828`](http://purl.obolibrary.org/obo/NCIT_C17828) "Biological Process" almost none do.
  The labels are NCIt's preferred names in UMLS, as `output/ncit_ancestors.tsv` lists them.
- **But not cleanly.** The 101 exceptions under "Molecular Sequence Variation" include
  `UMLS:C0919532` "Genomic Instability", one of
  [#1328](https://github.com/NCATSTranslator/Babel/issues/1328)'s examples, and expression or
  function states such as "Loss of MSH2 Expression". 1,466 CUIs have no NCIt path at all.

A split would also need a SequenceVariant output, which no compendium has, and `extra_prefixes`,
since Biolink 4.6.0's SequenceVariant registers neither `UMLS` nor `NCIT`.
[#1339](https://github.com/NCATSTranslator/Babel/issues/1339) tracks it.
