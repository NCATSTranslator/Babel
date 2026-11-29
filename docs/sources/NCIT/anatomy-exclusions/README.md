# NCIT branches the anatomy pipeline excludes

`anatomy.write_ncit_ids()` writes the anatomy pipeline's `ids/NCIT` from three NCIT roots:
[`NCIT:C12219`](http://purl.obolibrary.org/obo/NCIT_C12219) "Anatomic Structure, System, or
Substance", [`NCIT:C12508`](http://purl.obolibrary.org/obo/NCIT_C12508) "Cell" and
[`NCIT:C34070`](http://purl.obolibrary.org/obo/NCIT_C34070) "Cell Part". The first of these also
holds a lot that isn't anatomy, so `anatomy.NCIT_ANATOMY_EXCLUDED_BRANCHES` lists the branches to
leave out, each one with all of its subclasses:

- [`NCIT:C64389`](http://purl.obolibrary.org/obo/NCIT_C64389) "Genomic Feature Physical Location":
  genomic coordinates such as [`NCIT:C41631`](http://purl.obolibrary.org/obo/NCIT_C41631)
  "7: 86987215-86777599".
- [`NCIT:C13377`](http://purl.obolibrary.org/obo/NCIT_C13377) "Chromosome Structure": chromosome
  arms and bands, loci, and gene features such as exons, promoters and enhancers. It contains
  [`NCIT:C13432`](http://purl.obolibrary.org/obo/NCIT_C13432) "Chromosome Band", which is also
  listed on its own.
- [`NCIT:C14134`](http://purl.obolibrary.org/obo/NCIT_C14134) "Macromolecular Structure": protein
  domains and motifs, DNA and RNA sequences, glycans and chemical groups. It also contains
  [`NCIT:C13202`](http://purl.obolibrary.org/obo/NCIT_C13202) "Chromosome", the human
  chromosomes.
- [`NCIT:C13717`](http://purl.obolibrary.org/obo/NCIT_C13717) "Anatomic Site": where a procedure
  or finding happens, e.g. [`NCIT:C77680`](http://purl.obolibrary.org/obo/NCIT_C77680) "Injection
  Site". It contains [`NCIT:C122638`](http://purl.obolibrary.org/obo/NCIT_C122638) "Ostomy Site",
  which is also listed on its own.

The list was in the code for years before it took effect: the anatomy wrapper around
`obo.write_obo_ids()` accepted `exclude` and then passed `exclude=[]`, which PR #1271 fixed.

## Leaving a branch out of `ids/NCIT` doesn't always remove it

The exclusion only changes `ids/NCIT`. An excluded CURIE that a concord pairs with a kept
identifier still joins that identifier's clique, because `glom()` adds both sides of a concord
pair whether or not either side has an ids row, and NCIT is not in `anatomy_unique_prefixes`.
That clique takes its type from its other members.

Replayed over 2026jul22, the exclusion takes 2,577 CURIEs out of `ids/NCIT`, and:

- **1,433 leave the compendia.** All of them were single-identifier cliques:
  - 1,026 genomic coordinates
  - 261 macromolecular structures (protein domains and motifs, sequences, glycans), until now
    typed `AnatomicalEntity`
  - 108 chromosome-structure terms such as "Exon", "Promoter" and "5p", until now typed
    `CellularComponent`
  - 38 procedure sites such as "Colostomy Site", "Biopsy Site" and "Primary Tumor Site"
- **1,144 stay, in cliques that keep the same type.**
  - 1,051 chromosome bands and arms share a `CellularComponent` clique with a UMLS CUI (or, for
    3, a MeSH descriptor). UMLS itself gives these CUIs the semantic type T026 "Cell Component",
    e.g. [`NCIT:C13590`](http://purl.obolibrary.org/obo/NCIT_C13590) "20q13.1" with
    `UMLS:C1521062`.
  - 39 macromolecular structures stay `CellularComponent`, including all 31 chromosomes; e.g.
    [`NCIT:C13285`](http://purl.obolibrary.org/obo/NCIT_C13285) "Human Chromosome X" shares a
    clique with `MESH:D041321`.
  - 54 anatomic sites stay `AnatomicalEntity` through their UMLS CUIs, e.g. "Acupuncture Point"
    and "Cerebellar Peduncles/Cerebellum".

No CURIE changes type: taking a declared type out of a clique never changed that clique's vote.
`summary.tsv` has these counts per branch, and `excluded_curies.tsv` has one row per CURIE with
its outcome and, for the ones that stay, one clique partner.

## Decisions

Both decisions below were reviewed and accepted when this exclusion first took effect (#1271).

- **The 38 procedure sites are dropped.** They describe where a procedure or finding happens
  ("Colostomy Site", "Injection Site", "Primary Tumor Site"), not a structure, and they were on the
  original exclusion list. The ostomy sites are the strongest case for coming back as anatomical
  locations. Whether any of them should is #1284.
- **Concord pairs naming an excluded CURIE are kept.** Dropping them would remove the 1,144 NCIT
  CURIEs above from Babel without fixing anything, since the UMLS or MeSH identifier would keep
  the clique and its type. Whether a chromosome band should be a `CellularComponent` is a
  question for those UMLS cliques, not for NCIT.
- **Some removed terms are re-homed by other pipelines.** None of the excluded terms is anatomy,
  and no Biolink class that fits them registers the NCIT prefix. A pipeline that gives some of them
  a better type has to pass `extra_prefixes=[NCIT]` and add itself to config.yaml's
  `anatomy_ncit_rehoming_pipelines`, so that anatomy also drops their concord pairs.
  [`scripts/rehoming_report.py`](../scripts/rehoming_report.py) measures such a pipeline against a
  build. So far:
  - [`../genomic-features/`](../genomic-features/README.md): 20 gene features and DNA sequences
    become `RegulatoryRegion`, `TranscriptionFactorBindingSite`, `NucleicAcidSequenceMotif`,
    `Exon` or `CodingSequence`.

## Regenerating

```bash
uv run python docs/sources/NCIT/anatomy-exclusions/scripts/replay_ncit_exclusions.py \
    path/to/intermediate babel_downloads/NCIT/labels docs/sources/NCIT/anatomy-exclusions
```

It takes a build's `intermediate/` directory (only `anatomy/` is read), imports the production
`compute_cliques_for_impact_report()` and `create_typed_sets()`, and computes the excluded set
from UberGraph as production does, so it needs network access. It takes a few seconds. A replay
can only see cliques the build already produced. That is enough here, since removing ids rows can
only shrink or remove cliques, never create, split or move them.
