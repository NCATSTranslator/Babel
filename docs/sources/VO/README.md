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
- The genuinely new content is about 4,500 research, veterinary and cancer vaccines and adjuvants.
  VO is not registered in the Biolink Model, and Babel has no settled type for a vaccine.

All counts are from VO release 2026-11-30, and from Node Normalization and Name Resolution (the last
released build) on the same day.

## What VO contains

VO 2026-11-30 has 13,967 live `VO_` classes. It also imports about 1,200 terms from NCBITaxon, DOID,
OBI and other ontologies. VO tags its classes with `oboInOwl:inSubset`:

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

- RxNorm ID (`VO_0003198`)
- CVX code (`VO_0005438`)
- OMOP concept ID (`VO_0010151`), which is a standard RxNorm concept or an OHDSI "RxNorm Extension"
  concept
- VIOLIN vaccine ID (`VO_0001818`)

UMLS CUIs and MeSH ids are `hasDbXref`s. The NCBIGene annotations (`OGG_0000000006`) sit almost all
on cancer vaccines and name the vaccine's *target* gene, so they are not equivalences.

The vaccine subset, by the best external identifier each class carries:

| Best identifier | Classes |
| --- | ---: |
| RxNorm | 2,029 |
| UMLS or MeSH only | 181 |
| CVX only | 259 |
| OMOP / RxNorm Extension only | 4,060 |
| VIOLIN only | 3,009 |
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
- **UMLS and MeSH:** 445 of VO's 464 UMLS CUIs normalize (370 Drug, 52 Protein, 23
  ChemicalEntity), as do all 24 MeSH ids.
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
from reading samples of the matches and non-matches by hand.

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

- **Clique misses: about 1,500, roughly 12%,** not counting the protein group's false matches. Most
  land on UMLS-only cliques (often from NCIt or SNOMED). VO has no mapping that would reach them,
  because it doesn't cross-reference NCIt or SNOMED. One possible route is that UMLS carries CVX as
  a source vocabulary, so VO's CVX codes might reach UMLS CUIs. This was not checked against
  MRCONSO.
- **About 5,300 drug-product formulations that Babel leaves out on purpose.** These are the
  RxNorm-Extension and obsolete-RxNorm groups: VO's copy of drug catalogues, not new knowledge.
- **About 4,500 vaccine concepts Babel doesn't have.** These are research and USDA veterinary
  vaccines, the cancer vaccines and adjuvants that didn't match, and vaccines with no identifier.
  This is the specialized content VO is for.
- **About 1,100 pathogen genes and antigens.** These are almost certainly in NCBIGene or UniProt
  already, but VO gives no identifiers. Ingesting them would put duplicates beside the real genes
  and proteins, in pipelines that are not about vaccines.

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
- **Vaccines have no settled Biolink type in Babel.** Even the ~4,500 new vaccine concepts would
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
prints the counts quoted in the first three sections and writes `vo-classes.tsv` and
`vo-xref-normalization.tsv`. `match_singletons.py` reads both, and its sample is seeded, so a rerun
draws the same classes. Both scripts query the live NodeNorm and NameRes services, so a later
release will move the numbers. The NameRes cache is large (about 150 MB) and is scratch: keep it
under `data/`.
