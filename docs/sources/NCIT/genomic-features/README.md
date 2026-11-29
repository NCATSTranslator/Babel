# NCIT genomic features with a concrete Biolink class

NCIT files gene features (exons, promoters, enhancers) and DNA sequences under "Anatomic Structure,
System, or Substance", so Babel used to ship them as `AnatomicalEntity` or `CellularComponent`. The
anatomy pipeline now leaves them out ([`../anatomy-exclusions/`](../anatomy-exclusions/README.md)).
The `genomicfeature` pipeline (`src/createcompendia/genomicfeature.py`) gives the ones that fit a
concrete Biolink class a compendium per class.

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
| [`NCIT:C13716`](http://purl.obolibrary.org/obo/NCIT_C13716) "Internal Ribosome Entry Site" | none: left out |

The code comments beside each root give the reasoning. The internal ribosome entry site is left
out because it regulates translation, not transcription, so Biolink's `RegulatoryRegion`
definition doesn't fit it.

None of these classes registers a prefix in the Biolink Model, so the pipeline passes
`extra_prefixes=[NCIT]` to `write_compendium()`.

## What moves

[`rehomed.tsv`](rehomed.tsv) and [`summary.tsv`](summary.tsv) are measured against 2026jul22. All
20 terms were single-identifier cliques: 18 typed `CellularComponent` and 2 typed
`AnatomicalEntity`. No anatomy clique loses a partner. The full list:

| Biolink class | Terms |
| --- | --- |
| `RegulatoryRegion` (10) | "Regulatory Element", "Enhancer", "Proximal Enhancer Element", "Distal Enhancer Elements", "Upstream Enhancer", "Downstream Enhancer", "Promoter", "APC Promoter 1B", "High Occupancy Target Region", "Cis-Acting Sequence" |
| `TranscriptionFactorBindingSite` (5) | "Response Element", "Androgen Response Element", "Cyclic AMP Response Element", "Hypoxia-Responsive Elements", "Retinoic Acid Response Element" |
| `NucleicAcidSequenceMotif` (2) | "TATA Box", "Poly-A Addition Site" |
| `Exon` (1) | "Exon" |
| `CodingSequence` (2) | "Coding Region", "Open Reading Frame" |

## What it leaves out

The other excluded genomic terms have no concrete Biolink class. They stay out of every compendium:

- 1,026 genomic coordinates under
  [`NCIT:C64389`](http://purl.obolibrary.org/obo/NCIT_C64389) "Genomic Feature Physical Location"
- 1,052 chromosome bands and 55 chromosome arms
- 13 loci, such as "Quantitative Trait Locus"
- the rest of the gene features (introns, untranslated regions, CpG islands)
- most DNA sequences (repeats, restriction sites, the internal ribosome entry site)

`biolink:GenomicEntity` covers all of them, but it is a mixin, and bmt does not treat it as a
valid category.

## Regenerating

After building the pipeline's ids file (`uv run snakemake --cores 1 genomicfeature_ncit_ids`):

```bash
uv run python docs/sources/NCIT/scripts/rehoming_report.py \
    path/to/intermediate babel_downloads/NCIT/labels docs/sources/NCIT/genomic-features \
    babel_outputs/intermediate/genomicfeature/ids/NCIT
```
