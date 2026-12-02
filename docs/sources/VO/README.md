# VO — the Vaccine Ontology, and why Babel does not ingest it

Babel does not ingest the [Vaccine Ontology](https://github.com/vaccineontology/VO) (VO), and as of
November 2026 there is no plan to. This page records the investigation behind that decision, so the
question doesn't have to be reopened from scratch.

In short:

- Only about 1,000 of VO's ~14,000 terms map to anything already in Babel.
- Of the rest, roughly 12% are concepts Babel already has under another identifier, with no mapping
  VO could join through.
- Most of the remainder are copies of drug-product catalogues that Babel leaves out on purpose:
  obsolete RxNorm formulations, and OHDSI's international packaged products.
- The genuinely new content is about 4,400 research, veterinary and cancer vaccines and adjuvants.
  VO is not registered in the Biolink Model, and Babel has no settled type for a vaccine.

All counts are from VO release 2026-11-30, and from Node Normalization and Name Resolution (the last
released build) on the same day.

## What VO contains

VO 2026-11-30 has 13,967 live `VO_` classes. It also imports about 1,200 terms from NCBITaxon, DOID,
OBI and other ontologies. [`vo-classes-summary.json`](vo-classes-summary.json) has this section's
counts, with each as a fraction of the live classes. VO tags its classes with `oboInOwl:inSubset`:

| Subset | Classes | What they are |
| --- | ---: | --- |
| vaccine | 10,624 | Licensed vaccines and their RxNorm formulations, research and veterinary vaccines |
| cancer vaccine | 829 | Almost all are research vaccines from VIOLIN |
| protein | 786 | Pathogen antigens such as "EBOV GP", with no UniProt or NCBIGene ids |
| vaccine adjuvant | 481 | Adjuvant products such as "Montanide ISA51" and "NanoAlum", with no CHEBI or UNII ids |
| vaccine component | 390 | Vectors, strain antigens, polysaccharides |
| gene | 309 | Pathogen genes such as "manA from B. melitensis", with no NCBIGene ids |
| other | ~550 | Upper-level terms: roles, processes, qualities, routes of administration |

VO records most of its external identifiers as VO-specific annotation properties, not
`oboInOwl:hasDbXref`:

- [`VO:0003198`](http://purl.obolibrary.org/obo/VO_0003198) "RxNorm ID"
- [`VO:0005438`](http://purl.obolibrary.org/obo/VO_0005438) "CVX code"
- [`VO:0010151`](http://purl.obolibrary.org/obo/VO_0010151) "OMOP concept ID", which is a standard
  RxNorm concept or an OHDSI "RxNorm Extension" concept
- [`VO:0001818`](http://purl.obolibrary.org/obo/VO_0001818) "VIOLIN vaccine ID"

UMLS CUIs and MeSH ids are `hasDbXref`s. The NCBIGene annotations
([`OGG:0000000006`](http://purl.obolibrary.org/obo/OGG_0000000006) "NCBI GeneID") sit almost all on
cancer vaccines and name the vaccine's *target* gene, so they are not equivalences.

The vaccine subset, by the best external identifier each class carries. Each class is counted once,
in the first row whose identifier it has, in the order RxNorm, UMLS or MeSH, CVX, OMOP, VIOLIN. So a
row counts the classes with that identifier and none of the ones above it, and they may also carry
the ones below. For example, 262 vaccine classes have a CVX code: 3 are counted in the first two
rows, and 209 of the 259 in the CVX row also have an OMOP or VIOLIN id.

| Best identifier | Classes |
| --- | ---: |
| RxNorm | 2,029 |
| UMLS or MeSH, no RxNorm | 181 |
| CVX, none of the above | 259 |
| OMOP / RxNorm Extension, none of the above | 4,060 |
| VIOLIN, none of the above | 3,009 |
| none | 1,086 |

## How much of VO joins existing cliques

[`vo-xref-normalization.tsv`](vo-xref-normalization.tsv) normalizes every RxNorm, UMLS and MeSH id
that VO asserts.

- **The VO→RxNorm mapping is exactly 1:1:** 2,060 classes and 2,060 RXCUIs. That is the signature of
  a curated mapping.
- **Most of those RXCUIs are not in Babel.** Only 661 normalize: 537 to `biolink:Drug` cliques and
  124 to `biolink:ChemicalEntity`, mostly two-member RXCUI+UMLS cliques. The other 1,399 are
  obsolete or not-current RxNorm concepts, many of them old seasonal-flu formulations. So most of
  VO's RxNorm-linked branch is a mirror of RxNorm, retired concepts included.
- **UMLS and MeSH:** 443 of VO's 462 distinct UMLS CUIs normalize (368 Drug, 52 Protein, 23
  ChemicalEntity), as do all 24 MeSH ids. VO asserts 464 class–CUI pairs, because two CUIs sit on
  two VO classes each: `UMLS:C4033789` on two Fluzone 2015-2016 formulations and `UMLS:C4718905` on
  two Heplisav-B products. An ingest would merge each of those pairs of VO classes into one clique.
- **Overall, 1,011 VO classes would join an existing clique.** Almost all join one clique each.

Eight VO classes would bridge two cliques: an RXCUI clique typed `ChemicalEntity` and a UMLS clique
typed `Protein`, for the same vaccine. Hepatitis B surface antigen vaccine and Japanese encephalitis
vaccine are two of them. That split is already in Babel and is not caused by VO. The same pattern
shows up in Name Resolution: "BCG vaccine" is both `UMLS:C0004886` (typed Protein) and
`MESH:D001500` (typed ComplexMolecularMixture). Vaccines are spread across Protein, ChemicalEntity,
Drug and ComplexMolecularMixture cliques today.

## Would-be singletons: clique misses, or new concepts?

That leaves 12,956 VO classes that would become single-identifier cliques. A specialized vocabulary
*should* add concepts nobody else has, so singletons are a reason to look, not a verdict. The
question is whether these are concepts Babel already holds under another identifier (clique misses),
or concepts Babel doesn't have.

[`scripts/match_singletons.py`](scripts/match_singletons.py) groups them, samples up to 150 classes
per group, and looks up each class's names in Name Resolution. A class counts as matched when one of
its names equals a hit's label or synonym after normalizing case, punctuation and whitespace. The
results are in [`vo-singleton-matches.tsv`](vo-singleton-matches.tsv), and the right-hand column is
from reading samples of the matches and non-matches by hand. NameRes answered every sampled name, so
no class is left unchecked. The script prints that count, and leaves any class it could not check
out of its group's rate. Each group's size, as a share of VO's live classes and of the would-be
singletons, is under `groups` in [`vo-classes-summary.json`](vo-classes-summary.json).

| Group | Classes | Sampled | Matched | Est. matches | Hand review |
| --- | ---: | ---: | ---: | ---: | --- |
| vaccine: CVX | 259 | 150 | 98% | 254 | Real misses, mostly UMLS-only cliques (e.g. "typhoid live oral vaccine", KCONVAC) |
| cancer vaccine | 827 | 150 | 58% | 480 | Real misses: UMLS CUIs from NCIt (e.g. "TARP 27-35 Peptide Vaccine") |
| vaccine: no id | 1,086 | 150 | 16% | 174 | Mostly real: veterinary vaccines in UMLS through SNOMED |
| vaccine adjuvant | 481 | 150 | 37% | 176 | Chemical matches are real (Montanide ISA 51, GMDP); gene matches ("CCL19 vaccine adjuvant") are the protein used as an adjuvant |
| protein | 784 | 150 | 31% | 240 | Mostly false: bare gene symbols ("Omp1", "Cpn60") hitting genes in the wrong species |
| vaccine: VIOLIN | 3,009 | 150 | 7% | 201 | Brand names (Menveo, Typherix); the rest are new research and USDA veterinary vaccines |
| other | 548 | 150 | 19% | 106 | Generic terms (routes of administration, "toxoid") |
| vaccine component | 361 | 150 | 13% | 46 | Influenza strain antigens and vectors |
| vaccine: RxNorm (not in Babel) | 1,220 | 150 | 5% | 65 | Formulations that reach Babel only as UMLS CUIs |
| vaccine: UMLS/MeSH (not in Babel) | 12 | 12 | 17% | 2 | |
| vaccine: OMOP / RxNorm Extension | 4,060 | 150 | 0% | 0 | OHDSI international packaged products ("… Box of 10 by Emra-Med") |
| gene | 309 | 150 | 1% | 4 | Pathogen genes; VO gives no NCBIGene ids |

### What that adds up to

The five buckets below split the 12,956 would-be singletons with no overlap, using the table's
"Est. matches" column. A group's unmatched part is its "Classes" minus its "Est. matches".

- **Clique misses: about 1,500, roughly 12%** (1,508: the estimated matches of every group except
  protein, whose matches are mostly false). Most land on UMLS-only cliques (often from NCIt or
  SNOMED). VO has no mapping that would reach them, because it doesn't cross-reference NCIt or
  SNOMED. One possible route is that UMLS carries CVX as a source vocabulary, so VO's CVX codes
  might reach UMLS CUIs. This was not checked against MRCONSO.
- **About 5,200 drug-product formulations that Babel leaves out on purpose** (5,215: all 4,060 of
  the RxNorm Extension group and the unmatched 1,155 of the obsolete-RxNorm group). This is VO's
  copy of drug catalogues, not new knowledge.
- **About 4,400 vaccine concepts Babel doesn't have** (4,372: the unmatched part of the VIOLIN
  group, 2,808; vaccines with no identifier, 912; cancer vaccines, 347; and adjuvants, 305). These
  are research and USDA veterinary vaccines, cancer vaccines and adjuvants. This is the specialized
  content VO is for.
- **About 1,100 pathogen genes and antigens** (1,089: all 784 of the protein group and the
  unmatched 305 of the gene group). These are almost certainly in NCBIGene or UniProt already, but
  VO gives no identifiers. Ingesting them would put duplicates beside the real genes and proteins,
  in pipelines that are not about vaccines.
- **About 770 others** (772: the unmatched parts of the "other" group, 442, and the vaccine
  component group, 315, plus 15 left over from the CVX and UMLS/MeSH groups). These are generic
  upper-level terms, influenza strain antigens and vectors, none of which changes the decision.

## Why Babel does not ingest it

- **Little of it joins, and the joinable part adds nothing.** The ~1,000 classes that join existing
  cliques would add a VO identifier and a few synonyms to cliques that are already right. That is
  only worth having if someone holds VO CURIEs.
- **The biggest blocks are things Babel excludes on purpose,** or would duplicate (genes and
  proteins).
- **VO is not in the Biolink Model.** Biolink 4.4.3 has no `VO` entry in its prefix map, and no
  class lists `VO` in its `id_prefixes`. So `write_compendium()` would drop every VO CURIE unless
  Biolink registered the prefix or we used `extra_prefixes`.
- **There is no demand yet.** VO is not in `config.yaml: ubergraph_ontologies`, FRINK's UberGraph
  has no label for [`VO:0000771`](http://purl.obolibrary.org/obo/VO_0000771) "BCG vaccine", and no
  Translator KG was found emitting VO CURIEs. This was not searched exhaustively.
- **Vaccines have no settled Biolink type in Babel.** Even the ~4,400 new vaccine concepts would
  first need a typing decision.

## What would change this

- **A Translator KG emits VO CURIEs** that NodeNorm needs to normalize. VAERS-derived or
  immunization data are the likeliest sources. Even then, scope the ingest to the vaccine, cancer
  vaccine and adjuvant subsets: drop the RxNorm-Extension and obsolete-RxNorm formulations and VO's
  genes and proteins, and join through current RxNorm, UMLS, MeSH and (if it works) CVX.
- **Biolink registers `VO`** in a class's `id_prefixes`.
- **Babel settles how vaccines are typed.** That is worth doing anyway, given the split cliques
  described above.

## Regenerating the tables

```bash
mkdir -p data/vo-investigation/download
curl -sL -o data/vo-investigation/download/vo.owl \
    http://purl.obolibrary.org/obo/vo/releases/2026-11-30/vo.owl
uv run python docs/sources/VO/scripts/characterize_vo.py data/vo-investigation/download/vo.owl
uv run python docs/sources/VO/scripts/match_singletons.py data/vo-investigation/download/vo.owl \
    data/vo-investigation/nameres_cache.json
```

The dated PURL redirects to the `v2026-11-30` tag of the VO GitHub repository. `characterize_vo.py`
prints the counts quoted in the first three sections and writes `vo-classes-summary.json` and
`vo-xref-normalization.tsv`. The summary stands in for the full class table (one row per live class,
~14,000 rows), which is not committed: `class_table()` in that script rebuilds it from the OWL.
`match_singletons.py` reads the xref table, rebuilds the class table the same way, and seeds its
sample, so a rerun draws the same classes. Both scripts query the live NodeNorm and NameRes
services, so a later release will move the numbers. The NameRes cache is large (about 150 MB) and is
scratch: keep it under `data/`.
