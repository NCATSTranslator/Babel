# The UMLS Level 0 build

Babel's main build reads the whole UMLS Metathesaurus, which only holders of a UMLS licence may
use, and some of its source vocabularies carry further restrictions of their own. NLM assigns each
source a restriction level (the `SRL` column of `MRSAB.RRF`) and publishes a
[Level 0 subset](https://www.nlm.nih.gov/research/umls/licensedcontent/umlsknowledgesources.html)
of the Metathesaurus holding only the sources at level 0, which add nothing to the UMLS licence
itself. Babel's Level 0 build is the same pipeline run on that subset, for consumers who cannot use
the rest.

How to make one, alongside a full build, is in
[RunningBabel.md](../../RunningBabel.md#building-the-umls-level-0-variant).

## What selects it

`umls.subset` in `config.yaml` is `full` or `level-0`, and
[`config/level-0.yaml`](../../../config/level-0.yaml) is the overlay that sets it. The setting does
one thing: rule `download_umls` fetches `umls-<version>-metathesaurus-level-0.zip` rather than
`…-full.zip`. Nothing downstream filters `MRCONSO.RRF` by source, so the build is Level 0 because
its download is, and only for that reason. Rule `check_umls_subset` fails the build when the
download on disk is not the configured release and subset
(`src.datahandlers.umls.check_umls_download()`).

RxNorm is a separate download (`RxNorm_full_<version>.zip`) that this setting does not change.
Babel reads only the `RXNORM`, `MSH` and `DRUGBANK` rows of `RXNCONSO.RRF`, all level 0 sources.

## What it takes out

In UMLS 2026AA, 92 current sources are level 0 and 105 are level 1 to 9. Of the sources Babel's
UMLS concords read, two are restricted:

| Source (`SAB`) | Babel prefix | Level | Read by |
|---|---|---:|---|
| `SNOMEDCT_US` | `SNOMEDCT` | 9 | disease and anatomy UMLS concords; `SNOMEDCT/labels` and `SNOMEDCT/synonyms` |
| `MDR` | `MEDDRA` | 3 | disease UMLS concord |

`MSH`, `NCI`, `HPO`, `OMIM`, `GO`, `FMA`, `DRUGBANK`, `RXNORM`, `HGNC` and `NCBI` are level 0.
The levels are from `MRSAB.RRF` in the unpacked release (`<download_directory>/UMLS/2026AA/META/`):

```bash
awk -F'|' '$22=="Y"{print $4, $14}' MRSAB.RRF      # each current source and its level
```

So a Level 0 build is expected to differ from the full build in these ways:

- **No `MEDDRA` identifiers.** The disease UMLS concord is their only source.
- **No `SNOMEDCT` identifiers from UMLS.** `SNOMEDCT` identifiers that ontologies cross-reference
  (DOID and HP, through `disease_xref_prefixes`) still arrive. They have no labels, but neither do
  the full build's: `pull_umls()` writes every `SNOMEDCT_US` name under the one identifier
  `SNOMEDCT:9`, so no SNOMED CT identifier is labelled in either build
  ([#1353](https://github.com/NCATSTranslator/Babel/issues/1353)). The full build's
  `SNOMEDCT/labels` still holds those names, which is why a Level 0 build must not inherit the file.
- **Fewer UMLS concepts.** A CUI whose atoms all come from restricted sources is absent from the
  subset, so it is in no pipeline's `ids/UMLS` and not in the leftover `umls.txt`.
- **Different labels and fewer synonyms for some CUIs**, where a restricted source supplied the
  atom that `input_data/umls_precedence.txt` ranked first.
- **Some cliques split.** Two identifiers joined only through a restricted source's atoms, or
  through a CUI that is gone, are no longer joined.

These are expectations from how the pipeline reads UMLS, not measurements. Once both builds exist,
`babel-clique-diff` measures the clique changes ([tools/CliqueDiff.md](../../tools/CliqueDiff.md)),
and each build's `reports/duckdb/prefix_report.json` gives the per-prefix counts.

## What the second build reuses

[level-0/rule-reuse.md](level-0/rule-reuse.md) splits the workflow's rules into those downstream
of the UMLS download, which a Level 0 build reruns, and the rest, which it inherits from the full
build, with the job time each side took in a finished build. Regenerate it with
`level-0/scripts/variant_rule_reuse.py`, whose docstring has the command.
