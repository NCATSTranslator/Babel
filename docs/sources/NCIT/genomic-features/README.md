# NCIT genomic features

NCIT files gene features (exons, promoters, enhancers) and DNA sequences under "Anatomic Structure,
System, or Substance", so Babel used to ship them as `AnatomicalEntity` or `CellularComponent`. The
anatomy pipeline now leaves them out ([`../anatomy-exclusions/`](../anatomy-exclusions/README.md)).
The `genomicfeature` pipeline (`src/createcompendia/genomicfeature.py`) gives the ones that fit a
concrete Biolink class a compendium per class. **The rest go in `GenomicEntity.txt` as a
placeholder** until someone decides where they belong (see below).

## What the pipeline takes

`genomicfeature.NCIT_GENOMIC_FEATURE_ROOTS` maps NCIT branch roots to types. A term under several
roots takes the type of the most specific one, so the response elements, which are also under
"Regulatory Element", become `TranscriptionFactorBindingSite`.

| NCIT root | Biolink class |
| --- | --- |
| [`NCIT:C13734`](http://purl.obolibrary.org/obo/NCIT_C13734) "Regulatory Element" | `RegulatoryRegion` |
| [`NCIT:C13370`](http://purl.obolibrary.org/obo/NCIT_C13370) "Cis-Acting Sequence" | `RegulatoryRegion` |
| [`NCIT:C13372`](http://purl.obolibrary.org/obo/NCIT_C13372) "Response Element" | `TranscriptionFactorBindingSite` |
| [`NCIT:C13293`](http://purl.obolibrary.org/obo/NCIT_C13293) "TATA Box" | `NucleicAcidSequenceMotif` |
| [`NCIT:C13639`](http://purl.obolibrary.org/obo/NCIT_C13639) "Poly-A Addition Site" | `NucleicAcidSequenceMotif` |
| [`NCIT:C13231`](http://purl.obolibrary.org/obo/NCIT_C13231) "Exon" | `Exon` |
| [`NCIT:C48691`](http://purl.obolibrary.org/obo/NCIT_C48691) "Coding Region" | `CodingSequence` |
| [`NCIT:C13292`](http://purl.obolibrary.org/obo/NCIT_C13292) "Open Reading Frame" | `CodingSequence` |
| [`NCIT:C13716`](http://purl.obolibrary.org/obo/NCIT_C13716) "Internal Ribosome Entry Site" | `GenomicEntity` (placeholder) |
| [`NCIT:C64389`](http://purl.obolibrary.org/obo/NCIT_C64389) "Genomic Feature Physical Location" | `GenomicEntity` (placeholder) |
| [`NCIT:C13377`](http://purl.obolibrary.org/obo/NCIT_C13377) "Chromosome Structure" | `GenomicEntity` (placeholder) |
| [`NCIT:C13299`](http://purl.obolibrary.org/obo/NCIT_C13299) "DNA Sequence" | `GenomicEntity` (placeholder) |

The code comments beside each root give the reasoning. The internal ribosome entry site doesn't
count as a `RegulatoryRegion` because it regulates translation, not transcription.

None of these classes registers a prefix in the Biolink Model, so the pipeline passes
`extra_prefixes=[NCIT]` to `write_compendium()`.

## What moves

[`rehomed.tsv`](rehomed.tsv) and [`summary.tsv`](summary.tsv) are measured against 2026jul22: 2,223
terms in all.

### Concrete classes (20)

All 20 were single-identifier cliques (18 `CellularComponent`, 2 `AnatomicalEntity`), so no
anatomy clique loses a partner:

| Biolink class | Terms |
| --- | --- |
| `RegulatoryRegion` (10) | "Regulatory Element", "Enhancer", "Proximal Enhancer Element", "Distal Enhancer Elements", "Upstream Enhancer", "Downstream Enhancer", "Promoter", "APC Promoter 1B", "High Occupancy Target Region", "Cis-Acting Sequence" |
| `TranscriptionFactorBindingSite` (5) | "Response Element", "Androgen Response Element", "Cyclic AMP Response Element", "Hypoxia-Responsive Elements", "Retinoic Acid Response Element" |
| `NucleicAcidSequenceMotif` (2) | "TATA Box", "Poly-A Addition Site" |
| `Exon` (1) | "Exon" |
| `CodingSequence` (2) | "Coding Region", "Open Reading Frame" |

### Placeholder: `GenomicEntity` (2,203)

These have no concrete Biolink class. `biolink:GenomicEntity` covers them all, but it is a mixin,
and bmt doesn't treat it as a valid category. They are typed with it here so they keep
normalizing while their real home is decided:

- **1,152 were single-identifier cliques** (1,062 `AnatomicalEntity`, 90 `CellularComponent`):
  1,026 genomic coordinates, plus introns, untranslated regions, CpG islands, repeats, loci and a
  few chromosome bands and arms.
- **1,051 shared a `CellularComponent` clique** with a UMLS CUI (and, in a few, MeSH, SNOMED CT or
  FMA identifiers). Almost all are chromosome bands, whose CUIs UMLS gives the semantic type T026
  "Cell Component". Each NCIT term leaves its clique, and its partners stay in anatomy as
  `CellularComponent`. This splits two identifiers for the same band into different compendia.

Samples:

| CURIE | Label | Shipped as | Partner left in anatomy |
| --- | --- | --- | --- |
| [`NCIT:C41631`](http://purl.obolibrary.org/obo/NCIT_C41631) | "7: 86987215-86777599" | `AnatomicalEntity` | |
| [`NCIT:C13590`](http://purl.obolibrary.org/obo/NCIT_C13590) | "20q13.1" | `CellularComponent` | `UMLS:C1521062` |
| [`NCIT:C13380`](http://purl.obolibrary.org/obo/NCIT_C13380) | "5q" | `CellularComponent` | |
| [`NCIT:C13295`](http://purl.obolibrary.org/obo/NCIT_C13295) | "Telomere" | `CellularComponent` | `MESH:D016615`, `UMLS:C0085187` |
| [`NCIT:C113414`](http://purl.obolibrary.org/obo/NCIT_C113414) | "Quantitative Trait Locus" | `CellularComponent` | |
| [`NCIT:C13249`](http://purl.obolibrary.org/obo/NCIT_C13249) | "Intron" | `CellularComponent` | |
| [`NCIT:C13373`](http://purl.obolibrary.org/obo/NCIT_C13373) | "3' Untranslated Region" | `CellularComponent` | |
| [`NCIT:C54668`](http://purl.obolibrary.org/obo/NCIT_C54668) | "CpG Island" | `CellularComponent` | |
| [`NCIT:C129404`](http://purl.obolibrary.org/obo/NCIT_C129404) | "Alu Element" | `AnatomicalEntity` | |
| [`NCIT:C54666`](http://purl.obolibrary.org/obo/NCIT_C54666) | "Restriction Site" | `AnatomicalEntity` | |
| [`NCIT:C13716`](http://purl.obolibrary.org/obo/NCIT_C13716) | "Internal Ribosome Entry Site" | `CellularComponent` | |

### Still to decide

The placeholder is not meant to ship. Before it does, someone needs to settle:

- **Where each group belongs.** Genomic coordinates could perhaps be dropped outright. Chromosome
  bands and arms might stay `CellularComponent`, as GO treats chromosome parts. Introns and
  untranslated regions might wait for Biolink classes.
- **The split cliques.** For the 1,051 concord-backed terms, either move their UMLS and MeSH
  partners along with them (UMLS ownership, see `docs/sources/UMLS/CuiFollowsMesh.md`), or leave
  these terms in anatomy and re-home only the singletons. "Telomere", for example, is arguably a
  cellular component and probably shouldn't move at all.

## Regenerating

After building the pipeline's ids file (`uv run snakemake --cores 1 genomicfeature_ncit_ids`):

```bash
uv run python docs/sources/NCIT/scripts/rehoming_report.py \
    path/to/intermediate babel_downloads/NCIT/labels docs/sources/NCIT/genomic-features \
    babel_outputs/intermediate/genomicfeature/ids/NCIT
```
