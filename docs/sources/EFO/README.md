# EFO

The [Experimental Factor Ontology](https://www.ebi.ac.uk/efo/) is the GWAS Catalog's vocabulary for
traits, diseases and measurements. Babel reads `efo.owl` (`src/datahandlers/efo.py`) for the
disease/phenotype pipeline's EFO ids, labels and concords.

## Which EFO classes are ingested

`diseasephenotype.write_efo_ids()` writes every EFO class under one of `EFO_ID_ROOTS`, following
named `rdfs:subClassOf` links. In EFO 3.95.0:

| Root | EFO classes under it | Babel type |
|---|---|---|
| [`EFO:0000651`](http://www.ebi.ac.uk/efo/EFO_0000651) "phenotype" | 262 | `biolink:PhenotypicFeature` |
| [`EFO:0001444`](http://www.ebi.ac.uk/efo/EFO_0001444) "measurement" | 7,571 | `biolink:ClinicalFinding` ([measurement/](measurement/README.md)) |
| [`MONDO:0000001`](http://purl.obolibrary.org/obo/MONDO_0000001) "disease" | 1,111 | `biolink:Disease` |
| [`MONDO:0042489`](http://purl.obolibrary.org/obo/MONDO_0042489) "disease susceptibility" | 4 | `biolink:Disease` |

Regenerate the counts with
`uv run python docs/sources/EFO/scripts/count_root_descendants.py babel_downloads/EFO/efo.owl`;
given a build's compendium DuckDBs, it also says where that build put each root's classes.

- **The disease roots are MONDO's.** EFO deprecated its own disease root,
  [`EFO:0000408`](http://www.ebi.ac.uk/efo/EFO_0000408), in EFO 3.88.0 ("Replaced by Mondo term
  MONDO_0000001"), and files its disease classes under its copy of MONDO's roots. Walking from
  `EFO:0000408` reaches only that one deprecated class, so none of EFO's disease classes would be
  ingested; 1,088 of them reached no 2026jul22 compendium.
- **A class under two roots takes the first one's type.** The phenotype roots come first, so the 13
  classes under both a phenotype and a disease root, such as
  [`EFO:0003895`](http://www.ebi.ac.uk/efo/EFO_0003895) "epistaxis", stay `PhenotypicFeature`.
- **Disease classes are concorded through `exactMatch` only** (`EFO_EXACT_MATCH_ONLY_TYPES`). Other
  EFO classes fall back to their `oboInOwl:hasDbXref` xrefs when they have no `exactMatch`; for
  disease classes those xrefs merged unrelated cliques. A disease class no concord places is joined
  to an identically labelled identifier by the `EFO_label` concord, if one vocabulary has exactly
  one ([label-matches/](label-matches/README.md)), and is otherwise a clique of its own.

## Xrefs to what a class measures

EFO gives many measurement classes a `hasDbXref` to the thing they measure, which a concord row
would turn into an equivalence. Most name a protein or a metabolite, and are dropped by prefix,
along with xrefs to people and web pages: `EFO_ALLOWED_XREF_PREFIXES` keeps only xrefs to
vocabularies of traits ([xref-allowlist/](xref-allowlist/README.md)).

A few use a prefix that EFO's good mappings use too, so each needs a row in
`input_data/efo_badxrefs.txt`. [`EFO:0803536`](http://www.ebi.ac.uk/efo/EFO_0803536) "multiple
sclerosis symptom measurement" has only one xref, to
[`MONDO:0005301`](http://purl.obolibrary.org/obo/MONDO_0005301) "multiple sclerosis", so it
normalized to the disease. With that row dropped, the class has a clique of its own.
[`EFO:0009172`](http://www.ebi.ac.uk/efo/EFO_0009172) "thyroxine-binding globulin measurement" has
an xref to `OMIM:300932` "Thyroxine-binding globulin quantitative trait locus", a locus that affects
the level it measures. The pair were a clique, so the measurement was a `biolink:Disease`
([replay](bad-xref-replays/EFO_0009172-OMIM_300932.2026-12-02-local.tsv)).

The
[replay over 2025dec11](https://github.com/NCATSTranslator/Babel/blob/04b91593/docs/sources/EFO/bad-xref-replays/EFO_0803536-MONDO_0005301.2025dec11.tsv)
has the cliques that the row changes in that build: it takes the class out of the multiple
sclerosis clique, and changes no other. To measure another row, see
[MONDO's README](../MONDO/README.md#measuring-a-row-of-mondo_badxrefstxt):

```bash
uv run python docs/sources/MONDO/scripts/replay_bad_xref.py <build>/intermediate \
    EFO EFO:0803536 MONDO:0005301 \
    --output docs/sources/EFO/bad-xref-replays/EFO_0803536-MONDO_0005301.2025dec11.tsv
```
