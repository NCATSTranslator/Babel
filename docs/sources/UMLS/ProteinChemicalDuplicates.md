# UMLS and MeSH identifiers duplicated between Protein and the chemical compendia

Babel issue [#308] (2024) reported UMLS CUIs in both a chemical compendium and `Protein.txt`, so
that a CUI and its MeSH descriptor no longer normalized to the same clique; [#513] describes the
same duplicates from the DrugBank and MeSH side. This page traces those duplicates in
**2026jul22, the last build made before a UMLS CUI followed its MeSH descriptor**. That rule
([`CuiFollowsMesh.md`](CuiFollowsMesh.md), [#1124]) closes most of the routes described here. "What
the rule should leave" below says which remain. No build has been made with the rule yet, so its
effect is a prediction until [#1158] checks it.

| Shared by Protein and a chemical compendium | 2026jul22 | Predicted with the rule |
|---------------------------------------------|----------:|------------------------:|
| UMLS CUIs                                   |       542 |                      76 |
| MeSH descriptors                            |    17,631 |                   1,061 |

The numbers can be regenerated: see [Regenerating the analysis](#regenerating-the-analysis).

## How they were duplicated in 2026jul22

The ids files were not the cause. [#444] (May 2025) made `chemicals.write_umls_ids()` blocklist the
three protein semantic-type trees that `protein.write_umls_ids()` claims: `A1.4.1.2.1.7` "Amino
Acid, Peptide, or Protein" (T116), Enzyme (T126) and Receptor (T192). No duplicated CUI traced
below is in both `protein/ids/UMLS` and `chemicals/ids/UMLS`. Cross-references joined again what the
ids files had separated.

### 542 UMLS CUIs

The build's `reports/umls/duplicate-curies.csv` (written by `leftover_umls`, which never fails the
build) lists 577 UMLS CUIs in more than one compendium. 542 of them are in Protein and a chemical
compendium:

| Compendia                  | CUIs |
|----------------------------|-----:|
| Protein + SmallMolecule    |  268 |
| ChemicalEntity + Protein   |  252 |
| MolecularMixture + Protein |   21 |
| Food + Protein             |    1 |

They arrived by two routes, in opposite directions:

- **526 CUIs claimed by `protein/ids/UMLS` and pulled into a chemical clique by DrugCentral.** On
  the Protein side, 522 of the 542 cliques are led by a UMLS CUI and have no UniProtKB member. Many
  are plainly small molecules, such as 5-hydroxytryptophan, acetylcysteine and 6-aminocaproic acid,
  because T116 includes amino acids by definition. `build_drugcentral_relations()`
  (`src/createcompendia/chemicals.py`) writes DrugCentral's `UMLSCUI` column as `xref` edges without
  looking at the CUI's semantic types, and DrugCentral's entries are approved drugs with UNII and
  ChEBI structures, so the CUI landed in a chemical clique led by one of those.
- **16 CUIs claimed by `chemicals/ids/UMLS` and pulled into a UniProtKB-led Protein clique by
  `protein/concords/UMLS_UniProtKB`**, the UMLS to UniProtKB mapping from [#361]. These are ordinary
  human proteins, such as `UMLS:C1144523` "TNRC6A protein, human", not protein drugs. Chemicals
  claimed them because UMLS gives them only other semantic types: 7 are Immunologic Factor (T129), 8
  are Organic Chemical (T109), and `UMLS:C5226505` "GASK1B protein, human" is Nucleic Acid,
  Nucleoside, or Nucleotide (T114). The pair with UniProtKB is right, so each CUI belongs in the
  Protein clique. The rule puts it there when Protein's `ids/MESH` claims the CUI's MeSH record.
  When chemicals claims the record, as for `UMLS:C3883873` "SPAG7 protein, human", the rule splits
  the CUI from its accession ([#1497]).

### 17,631 MeSH descriptors

[#495] added `protein.build_umls_relationships()`, which maps every CUI in `protein/ids/UMLS` to its
MeSH descriptor and DrugBank ID through `MRCONSO.RRF`, without checking whether those are chemicals.
Usually they were. `reports/duckdb/duplicate_curies.tsv` has 17,631 MeSH descriptors and 1,145
DrugBank IDs in both Protein and a chemical compendium:

| Where the MeSH descriptor is listed                  | Descriptors |
|------------------------------------------------------|------------:|
| `chemicals/ids/MESH`                                 |      15,658 |
| `protein/ids/MESH`                                   |       1,967 |
| reaches Protein only through `protein/concords/UMLS` |      15,664 |

So Protein held about 15,600 MeSH descriptors that the MeSH ingest routes to chemicals
([`MeSH/Ingestion.md`](../MeSH/Ingestion.md)), each brought in by a T116 CUI. A CUI whose own
descriptor is in a chemical D-tree is very likely a chemical, which is the reasoning behind the rule
that a CUI follows its descriptor.

### What NodeNorm served as a result

NodeNorm keeps one clique per CURIE, so which side won was arbitrary for each identifier. Against
2026jul22 (dev NodeNorm, September 2026):

- `UMLS:C0000608` "6-aminocaproic acid" → a **Protein** clique `[UMLS:C0000608, NCIT:C47391,
  MESH:D015119, DRUGBANK:DB00513]`, while `CHEBI:16586` → a SmallMolecule clique that also lists the
  UMLS, MeSH and DrugBank identifiers.
- `MESH:D000111` "acetylcysteine" and `DRUGBANK:DB06151` → a Protein clique made only of UMLS CUIs;
  `CHEBI:28939` is the SmallMolecule.
- `MESH:D006916` "5-hydroxytryptophan" → SmallMolecule `CHEBI:17780`, but `NCIT:C52181` → Protein
  `UMLS:C0000578`.
- [#308]'s second example, `UMLS:C0079633` "interleukin-8", is a lone Protein clique: UMLS 2026AA
  maps `MESH:D016209` to `UMLS:C5886868` instead, and PubChem's MeSH concord takes the descriptor to
  `PUBCHEM.COMPOUND:74974005`.

The BabelTests in [#308] assert where the small molecules belong.

## What the rule should leave

Each CUI now goes to the one pipeline whose `ids/MESH` claims its descriptor, and the other
pipelines skip every concord pair that names it. Applying that to 2026jul22's own inputs
([`2026jul22-with-mesh-ownership.md`](protein-chemical-duplicates/2026jul22-with-mesh-ownership.md))
leaves:

- **76 CUIs to which the rule gives no owner** (rule 3 in `CuiFollowsMesh.md`). 75 are claimed by
  `protein/ids/UMLS` and named by DrugCentral. The other is claimed by `chemicals/ids/UMLS` and
  named by `UMLS_UniProtKB`.
- **1,061 MeSH descriptors, nearly all of which `protein/ids/MESH` claims and a chemical concord
  names directly.** The rule is about CUIs, so it doesn't touch a concord that joins a descriptor to
  a chemical without one. `PUBCHEM_MESH` names 948 of them; nearly all the rest come from
  `wikipedia_mesh_chebi` and DrugCentral. [#1600] has examples of the wrong PubChem links, and says
  why most of the others are right.

Related work is tracked separately: which clique a protein drug belongs in ([#1497], under [#849]),
the NCIt IDs that stay in Protein ([#1496]), and CUIs that ontology xrefs and downloaded mappings
carry between pipelines ([#1287]).

## Regenerating the analysis

```bash
uv run python -m src.reports.duplicate_curie_routes --build 2026jul22 \
    --output docs/sources/UMLS/protein-chemical-duplicates/2026jul22.md
```

It reads four files from a copy of the build in `data/2026jul22/`:
`reports/umls/duplicate-curies.csv`, `reports/duckdb/duplicate_curies.tsv`,
`duckdb/Identifier.parquet` and `duckdb/Concord.parquet`. 2026jul22 is a Translator-only release, so
ask the maintainer for them. A public release that has all four needs no copy: the script downloads
the two reports and queries the Parquet files in place (see "Querying a published build without
downloading it" in [`docs/DataFormats.md`](../../DataFormats.md)), which takes about two minutes.
2025dec11 doesn't have them ([#1609]), so that needs a later public release. `--side-a` and
`--side-b` choose another pair of compendia.

`protein-chemical-duplicates/scripts/predict_remaining_duplicates.py` writes the prediction from the
same four files and a UMLS download; its docstring has the command and says what it can't see.

`tests/pipeline/test_compendia_duplicates.py` makes the same two counts over a build directory. It
xfails while duplicates remain and fails if there are more than the prediction, so it fails on
2026jul22.

[#308]: https://github.com/NCATSTranslator/Babel/issues/308
[#361]: https://github.com/NCATSTranslator/Babel/pull/361
[#444]: https://github.com/NCATSTranslator/Babel/pull/444
[#495]: https://github.com/NCATSTranslator/Babel/pull/495
[#513]: https://github.com/NCATSTranslator/Babel/issues/513
[#849]: https://github.com/NCATSTranslator/Babel/issues/849
[#1124]: https://github.com/NCATSTranslator/Babel/pull/1124
[#1158]: https://github.com/NCATSTranslator/Babel/issues/1158
[#1287]: https://github.com/NCATSTranslator/Babel/issues/1287
[#1496]: https://github.com/NCATSTranslator/Babel/issues/1496
[#1497]: https://github.com/NCATSTranslator/Babel/issues/1497
[#1600]: https://github.com/NCATSTranslator/Babel/issues/1600
[#1609]: https://github.com/NCATSTranslator/Babel/issues/1609
