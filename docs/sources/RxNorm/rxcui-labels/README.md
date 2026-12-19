# RXCUI labels

Rule `get_rxnorm_labels_and_synonyms` writes `RXCUI/labels` and `RXCUI/synonyms` from RxNorm's
`RXNCONSO.RRF` (`umls.pull_rxnorm_labels_and_synonyms()`), and `config.yaml` lists `RXCUI` in
`chemical_labels` and `chemical_synonyms`. Only `SAB=RXNORM` atoms that are English and not
suppressed are read, the same atoms `write_rxnorm_ids()` selects RXCUIs by:

- **Label**: the RxNorm normalized name, the one atom whose term type isn't a prescribable name
  (`PSN`), synonym (`SY`), Tall Man synonym (`TMSY`) or entry term (`ET`). Every RXCUI in RxNorm
  12072026 has exactly one, and a second would raise rather than make the label depend on row order.
- **Synonyms**: every such atom's string, the normalized name included.

Without these files an RXCUI was named only through another member of its clique, usually the UMLS
CUI that carries it in MRCONSO. A clique with no such member was served with no name
([#1508](https://github.com/NCATSTranslator/Babel/issues/1508)).

## What this changes in a build

`scripts/measure_rxcui_labels.py` replays `choose_preferred_name()` over a finished build's DuckDB
export, once with the build's own labels and once with an RXCUI labels file added. Run over Babel
2026jul22, with labels from RxNorm 12072026, it wrote
[`2026jul22/report.txt`](2026jul22/report.txt):

- It reproduces the build's name for 125,832 of the 125,833 chemical cliques holding an RXCUI. The
  other one, in [`replay_mismatches.tsv`](2026jul22/replay_mismatches.tsv), orders PubChem CIDs by
  `pubchemsort()`, which the replay leaves out.
- **8,209 cliques were unnamed** (3,838 MolecularMixture, 3,250 Drug, 1,121 ChemicalEntity), and
  RXCUI labels name 8,144 of them. The other 65 RXCUIs are no longer in RxNorm 12072026.
- **3,568 named cliques change name**, all listed in
  [`renamed_cliques.tsv`](2026jul22/renamed_cliques.tsv). RXCUI precedes UMLS in `biolink:Drug`'s
  `id_prefixes`, so a Drug clique with no boosted prefix (`preferred_name_boost_prefixes`) now
  takes RxNorm's name instead of its UMLS CUI's:
  - 3,063 change only letter case: UMLS ranks RxNorm's Tall Man synonym first, so the clique was
    "guaiFENesin / HYDROcodone bitartrate Oral Solution [Tussicare DH]" and is now "guaifenesin /
    hydrocodone bitartrate Oral Solution [Tussicare DH]".
  - Most of the other Drug renames replace another source's wording with RxNorm's: "Tetracycline
    Hydrochloride Capsules" becomes "tetracycline hydrochloride Oral Capsule", "plazomicin single
    use injection" becomes "plazomicin Injection".
  - 12 non-Drug cliques change because a short RxNorm name now beats a boosted label that
    `demote_labels_longer_than` demotes for being over 25 characters: `DRUGBANK:DB00045` "Lyme
    disease vaccine (recombinant OspA)" becomes "OspA protein", and `DRUGBANK:DB18001` "Neutral
    Protamine Hagedorn (NPH) insulin" becomes "insulin isophane".

## Why so many RXCUIs had no other member

With `--mrconso` and `--mrsty`, the script also reports where each unnamed RXCUI's UMLS CUI ended
up. In 2026jul22, 5,365 were in leftover UMLS (`umls.txt`), mostly T121 Pharmacologic Substance
alone (3,856) or T203 Drug Delivery Device (1,364), which chemicals' `write_umls_ids()` doesn't
select; 1,486 were in Protein, which takes no RXCUIs; and for 1,141 UMLS 2026AA had no usable atom.
In the first two groups the concept is split across two cliques. Labels name the RXCUI clique but
don't rejoin it; that is the second part of
[#1508](https://github.com/NCATSTranslator/Babel/issues/1508).

## Rerunning

The script reads a build's DuckDB Parquet export (`duckdb/parquet/` in a build directory) and an
RXCUI labels file, which rule `get_rxnorm_labels_and_synonyms` writes
(`uv run snakemake -c1 babel_downloads/RXCUI/labels`, which needs `UMLS_API_KEY` to download
RxNorm):

```bash
uv run python docs/sources/RxNorm/rxcui-labels/scripts/measure_rxcui_labels.py \
    --parquet-dir <build>/duckdb/parquet \
    --rxcui-labels babel_downloads/RXCUI/labels \
    --mrconso babel_downloads/UMLS/MRCONSO.RRF --mrsty babel_downloads/UMLS/MRSTY.RRF \
    --out data/rxcui-labels/<build>
```

It takes a few minutes, most of it reading MRCONSO. It also writes `unnamed_cliques.tsv` (every
unnamed clique and the name it would get), which is left out of this directory for size.
