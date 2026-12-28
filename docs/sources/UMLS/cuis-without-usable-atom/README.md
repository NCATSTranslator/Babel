# UMLS CUIs without a usable atom

Babel reads only the MRCONSO atoms that `check_mrconso_line()` (`src/datahandlers/umls.py`)
accepts: English, and not suppressed (`SUPPRESS` other than `O` "obsolete" and `E` "suppressible by
an editor"). Some CUIs that MRSTY gives a semantic type have no such atom. All of their English
atoms are suppressed, nearly always as obsolete, or they have no English atom at all. `pull_umls()`
writes no label and no synonym for such a CUI.

Until [#70](https://github.com/NCATSTranslator/Babel/issues/70), each pipeline selected CUIs by
semantic type alone, so it wrote these CUIs into its `ids/UMLS` and they became cliques with no
name. NodeNorm then shows the CURIE as the label. Leftover UMLS already skipped them, so a CUI that
no pipeline selected didn't normalize at all. Now `umls.drop_cuis_without_label()` leaves them out
of every `ids/UMLS`, and gene's `write_umls_ids()` makes the same check from MRCONSO. A concord from
another source can still put one of these CUIs in a clique, which then takes its name from another
member.

The three CUIs in #70 are examples, and each one's English atoms are all obsolete SNOMED CT atoms:

- `UMLS:C1268823` "Prophylactic substance" (T121 only, so it fell to leftover UMLS and didn't
  normalize);
- `UMLS:C0650607` "Basal insulin" (T116, so it was an unnamed Protein clique);
- `UMLS:C1277075` "Recombinant human insulin analog-containing product" (T116, also an unnamed
  Protein clique).

Whether to name these CUIs from their suppressed atoms instead, for NameRes at least, is
[#1503](https://github.com/NCATSTranslator/Babel/issues/1503).

## Counting them

`scripts/count_cuis_without_usable_atom.py` counts these CUIs in a UMLS download. Given a build's
DuckDB Parquet export, it also counts, per compendium, how many of them that build has and how many
are alone in an unnamed clique:

```bash
uv run python docs/sources/UMLS/cuis-without-usable-atom/scripts/count_cuis_without_usable_atom.py \
    babel_downloads/UMLS/MRCONSO.RRF babel_downloads/UMLS/MRSTY.RRF \
    --parquet <build>/duckdb/parquet --write-cuis data/cuis-without-usable-atom/cuis.tsv
```

`--parquet` takes a local directory holding `filename=<Compendium>/Edge.parquet` and
`Clique.parquet`. 2026jul22 isn't published under `var/babel/`, so read its export from a
downloaded copy.

## Results

UMLS 2026AA, the release 2026jul22 was built from:

| CUIs with a semantic type but no usable atom | count |
|---|---|
| suppressed English atoms only | 188,628 |
| no English atom | 501 |
| total | 189,129 |

In 2026jul22:

| compendium | these CUIs | alone in their clique | in a clique with no name |
|---|---|---|---|
| Drug | 115,527 | 115,527 | 115,527 |
| Disease | 10,506 | 10,496 | 10,496 |
| MolecularActivity | 5,602 | 5,602 | 5,602 |
| BiologicalProcess | 4,303 | 4,303 | 4,303 |
| OrganismTaxon | 2,824 | 2,824 | 2,824 |
| ChemicalEntity | 2,772 | 2,772 | 2,772 |
| AnatomicalEntity | 1,335 | 1,335 | 1,335 |
| PhenotypicFeature | 425 | 423 | 423 |
| CellularComponent | 391 | 391 | 391 |
| Protein | 221 | 221 | 221 |
| Cell | 6 | 6 | 6 |
| total | 143,912 | 143,900 | 143,900 |

The 12 that share a clique got there through another source's concord, and keep their place.
Running `protein.write_umls_ids()` and `chemicals.write_umls_ids()` over UMLS 2026AA drops 221 and
118,299 CUIs, matching the Protein row and the Drug and ChemicalEntity rows together. Most of the
Drug CUIs are obsolete RxNorm branded products. The Disease and PhenotypicFeature CUIs are mostly
Read and SNOMED CT "NOS" and "NEC" codes, and the MolecularActivity, BiologicalProcess and
CellularComponent CUIs are mostly obsolete GO terms.
