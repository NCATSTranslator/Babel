# Ensembl download from the new Ensembl FTP site

This document describes how Babel downloads Ensembl gene and protein identifiers, which genomes it
takes, and what it leaves out. The download handler is `src/datahandlers/ensembl.py`; the Snakemake
rule is `get_ensembl` in `src/snakefiles/datacollect.snakefile`.

## What Babel takes from Ensembl

Only identifiers: every gene stable ID and every translation stable ID in the genomes it covers,
which become `gene/ids/ENSEMBL` and `protein/ids/ENSEMBL`. Babel does not read Ensembl's labels,
descriptions or cross-references. Every join between an Ensembl ID and another vocabulary comes from
someone else's data: NCBI's `gene2ensembl` (the `NCBIGeneENSEMBL` gene concord) and UniProt (the
`UniProtKB` protein concord).

The ids files still matter. In the 2026jul22 build, 3,675,090 of `Gene.txt`'s ENSEMBL CURIEs and
3,052,956 of `Protein.txt`'s were in no concord, so they were there only because the Ensembl
download listed them. [`scripts/count_ensembl_id_sources.py`](scripts/count_ensembl_id_sources.py)
recounts this from any build's DuckDB exports.

## Why the new platform's FTP site

Ensembl's legacy platform ended with release 116. BioMart, which Babel used before, is frozen there:
`www.ensembl.org/biomart` permanently redirects to `jun2026.archive.ensembl.org`, and new genebuilds
appear only on the new platform.

The Ensembl REST API is no substitute. It has no endpoint listing a species' genes, so enumerating
millions of them means walking each genome region by region, and it is legacy too.

The new platform's FTP site (`config.yaml: ensembl_organisms_url`) is organised by assembly
accession, annotation provider and genebuild date, e.g.
`GCA/000/001/405/29/ensembl/2026_04/geneset/`, and indexed by a single `species.json` (~60 MB)
giving every genebuild's file paths. Its `README.md` describes the layout. Each genebuild's
`geneset/` holds, among other files:

- `genes.gff3.gz` — every gene (`ID=gene:<id>`, on `gene`, `ncRNA_gene`, `pseudogene` and other
  gene features) and every translation (`protein_id=<id>` on its `CDS` lines). **This is the ID
  list.** On the *Acanthochromis polyacanthus* 2020_03 genebuild it gives exactly the genes and
  translations of the genebuild's GTF.
- `xref.tsv.gz` — cross-references by gene, transcript and translation. It is **not** a usable ID
  list: it omits genes with no cross-references at all (23 of that genebuild's 24,565).
- `md5sum.txt` — an MD5 for each file, which the download checks.

## Which genomes

`species.json` covered ~17,000 species and ~25,000 assemblies on 2026-11-18, most of them from other
providers (Prokka, BRAKER, RefSeq imports), so the download has to choose. It takes the genomes
listed in [`input_data/ensembl_genomes.tsv`](../../../input_data/ensembl_genomes.tsv), one row each
with the assembly accession and the annotation provider to take. To add or remove a genome, edit
that file and adjust `config.yaml: ensembl_min_genebuilds`. Its 267 genomes are those legacy Ensembl
covered in its final release, 116 (yeast, worm and fly among them), apart from the two groups below
that it leaves out.

`select_genebuilds()` matches each listed genome to a genebuild in three steps:

1. **Assembly.** The same accession, or failing that the highest newer version of it
   (`GCA_003047355.1` → `.2`). A different accession for the same species is a different assembly,
   and is not taken.
2. **Provider.** The listed one, even where the assembly has others. It is `ensembl` for all but
   five, whose annotation legacy Ensembl imported and served: *S. cerevisiae* has `community` (SGD's
   annotation), *C. elegans* `wormbase`, *D. melanogaster* `flybase`, and *Mus caroli* and
   *Mus pahari* `community`. No other provider is taken, even as the assembly's only one, because
   its gene IDs would be written as `ENSEMBL` CURIEs without being Ensembl's. The genome is reported
   as unselected instead.
3. **Genebuild.** The provider's latest genebuild that has a `genes.gff3.gz`.

If a version of the assembly has no such provider or no such genebuild, the next is tried: the
listed version first, then the newer ones from the highest down. A genome is unselected only when
none of them will do, and its reason then covers each version tried.

On `species.json` of 2026-12-09 this selects all 267. `babel_downloads/ENSEMBL/selection.json`
records each genebuild chosen, and the reason for any listed genome without one.

**Strains and breeds left out.** 75 genomes of release 116 are commented out at the end of the list:
further strains, breeds and assemblies of a species that has another genome in it, such as 16 mouse
strains, 15 pig breeds and 11 sheep breeds. The last BioMart build, 2026jul22, had none of their IDs
in its ids files, and no concord names any of their 3.3M gene IDs, so each would be an unlabelled
single-identifier clique. [#1389](https://github.com/NCATSTranslator/Babel/issues/1389) asks whether
to add them, which means uncommenting their rows. They are listed by name because no rule on the
names fits: BioMart did serve 12 other pig breeds, and some three-part names are a species' only
genome (*Colobus angolensis palliatus*).

**Genomes that can't be matched.** The other 17 of release 116's 359 genomes aren't in the list at
all:

- 13 have no assembly accession in release 116's species list. They are old low-coverage genomes,
  such as *Choloepus hoffmanni* and *Tupaia belangeri*.
- 4 are on the new platform only under a different assembly, or not at all: *Bos mutus*,
  *Mustela putorius furo*, *Notamacropus eugenii* and *Pelodiscus sinensis*.

Seven of the 17 do have an `ensembl` genebuild on the new platform under another accession, e.g. the
*Tursiops truncatus* GCA_011762595.1. [#1438](https://github.com/NCATSTranslator/Babel/issues/1438)
asks how to choose genomes from `species.json` directly, which would pick those up, and new
species too. `scripts/species_json_filters.py` lists the 17 with those accessions, and measures how
close simple filters on `species.json` come to the current list.

The download fails, rather than building without them, if any of `REQUIRED_SPECIES` in
`ensembl.py` goes unselected (human, mouse, rat, zebrafish, yeast, worm and fly), or if fewer than
`config.yaml: ensembl_min_genebuilds` genomes are selected. Either means the selection is broken;
one other genome going missing does not. The error lists the species concerned with the reason for
each, because Snakemake deletes `selection.json` when the rule fails.

### Alternate loci and patches

An assembly can carry alternate versions of a region beside its primary sequence, such as the human
MHC haplotypes, and patches. Ensembl gives the genes on them stable IDs of their own: TNF is
`ENSG00000232810` on chromosome 6 and `ENSG00000204490` on the MHC COX haplotype
(`HSCHR6_MHC_COX_CTG1`). BioMart served these genes, but the new platform's GFF3s leave out every
such sequence.

Release 116's GFF3 directories have a `chr_patch_hapl_scaff` file that includes them for two of the
359 legacy genomes, human and zebrafish, so `download_alternate_loci()` takes them from there
(`config.yaml: ensembl_alternate_loci_gff3s`). It keeps only the alternate sequences, writing them
to `babel_downloads/ENSEMBL/legacy/release-116/gff3/<species>/alternate_loci.gff3.gz`. The genes on
the primary assembly come only from the new platform, so that one a later genebuild retires is not
brought back by the frozen file.

| Species | Genes | Proteins | Proteins named by a 2026jul22 concord |
|---|---|---|---|
| Human | 7,470 | 11,513 | 11,414 |
| Zebrafish | 4,721 | 6,029 | 284 |

`scripts/alternate_loci_cliques.py` recounts these from any build's DuckDB exports; its docstring
says how. These are exactly the human and zebrafish IDs that 2026jul22 had and the new platform's
GFF3s lack. No gene concord names any of the genes, so each is a single-identifier clique with no
label, as in 2026jul22. [#1436](https://github.com/NCATSTranslator/Babel/issues/1436) asks
Translator whether to keep them, and [#153](https://github.com/NCATSTranslator/Babel/issues/153)
asks for them to join the primary gene's clique.

### Compared with the BioMart download

The selection covers more than BioMart served. Against 2026jul22, the last BioMart build, the new
download has about 1.8M gene and 2.8M protein IDs that build's ids files lacked, and lacks about
418K gene and 238K protein IDs that only its ids files had (no concord names them).
`scripts/compare_ensembl_ids.py` and `scripts/genome_coverage.py` measure both; their docstrings say
how to run them.

- **Added:** 69 species 2026jul22 has no ids-file ID from, among them rainbow trout, which the
  BioMart download skipped. NCBI's `gene2ensembl` or UniProt already brought many of their IDs into
  cliques.
- **Re-annotated:** the new FTP has cattle (`GCA_002263795.4`), sheep (`GCA_016772045.2`),
  *Oryzias melastigma* and *Kryptolebias marmoratus* only as newer annotations whose IDs share
  nothing with release 116's (cattle `ENSBTAG00070…` in place of `ENSBTAG00000…`, sheep
  `ENSOARG00285…` in place of `ENSOARG00020…`). Babel takes the new IDs; the release-116 ones still
  reach cliques wherever a concord names them. NCBI or UniProt already cite about 21,000 of the new
  cattle gene IDs. Taking the release-116 GFF3 for these four from the frozen legacy FTP instead is
  the way back, if users need the old IDs.
- **Dropped:** the 17 unmatched genomes above, and about 2,100 gene IDs that a selected genome's
  current genebuild no longer has, nearly all of them the greater horseshoe bat's `ENSRFEG…` ones.

## Download and resumability

`pull_ensembl()` writes `selection.json`, downloads each selected genebuild's `genes.gff3.gz` to
`babel_downloads/ENSEMBL/<its FTP path>`, then the alternate loci, and finally writes
`genesets.tsv`, the manifest the ids writers read. Each genebuild is checked against its
`md5sum.txt`, and each frozen alternate-loci file against the SHA-256 in `config.yaml`, and written
through `atomic_hashed_write()`, so a truncated or corrupt download never sits under its final name.

Every fetch goes through `src/utils/http_download.py`, which retries with doubling waits, since
`ftp.ebi.ac.uk` refuses connections in bursts of several minutes. A genebuild that never succeeds,
or whose checksum is wrong, is set aside until the rest are done, and the job then fails. A
`md5sum.txt` can be out of date upstream: `KNOWN_STALE_MD5SUMS` pins the MD5 actually served for
such a file, so the check still catches a corrupt transfer of it. Its one entry, the Wuzhishan
pig's, is reported upstream in [#1392](https://github.com/NCATSTranslator/Babel/issues/1392), and
the network test `test_live_known_stale_md5sums_are_still_needed` fails once Ensembl fixes it.

The rule declares only the manifest and `selection.json` as outputs, never the directory, so a
failed run keeps its downloads, and the retry skips any genebuild whose file is already present. A
file's path includes its genebuild date, so a newer genebuild is a new download. Superseded files
are left in place, and the manifest only names current ones. Ensembl does sometimes rewrite an
existing genebuild's files in place, which only a fresh download directory picks up, as a full run
on the cluster has. The alternate loci are checked more closely, since their paths don't change with
their `config.yaml` entry: a rerun downloads a frozen file again if the copy present doesn't have
the entry's SHA-256, and always filters it again.

There is no release number to pin: each run takes each genome's latest genebuild, and
`selection.json` records which. The alternate loci are the exception, pinned to release 116.

## Downstream consumers

| Rule | Function | Output |
|------|----------|--------|
| `gene_ensembl_ids` (gene.snakefile) | `gene.write_ensembl_gene_ids()` | `gene/ids/ENSEMBL` |
| `protein_ensembl_ids` (protein.snakefile) | `protein.write_ensembl_protein_ids()` | `protein/ids/ENSEMBL` |

Both take each genebuild's IDs with `ensembl.read_manifest_ids()` and write each CURIE once, in
manifest order. A genebuild that gives no gene IDs or no protein IDs fails the build: all of them
have thousands of both, so none means the provider changed how its GFF3 names them.

### Yeast protein IDs are gene IDs

Ensembl's *Saccharomyces cerevisiae* annotation is imported from SGD and reuses the systematic name
as the gene, transcript and translation ID: gene `YOR125C`, transcript `YOR125C_mRNA`, translation
`YOR125C`. In the 2018_10 genebuild all 6,600 translation IDs are also gene IDs. The gene pipeline
claims the ID (`gene.write_ensembl_gene_ids()`), so `protein.write_ensembl_protein_ids()` skips
any translation ID that is also a gene ID of the same genebuild, and logs the per-genebuild count.
Before that, ~6,600 `ENSEMBL:Y…` CURIEs led a singleton clique in both `Gene.txt` and `Protein.txt`
([#276](https://github.com/NCATSTranslator/Babel/issues/276)). UniProt has no `Ensembl`
cross-reference for yeast entries (they are under EnsemblFungi), so the UniProtKB→Ensembl concord
never re-introduces them. A second genebuild with the same convention would show up in that log
line.

## Related code and issues

- `src/datahandlers/ensembl.py` — `read_genome_list()`, `select_genebuilds()`, `check_selection()`,
  `pull_ensembl()`, `download_alternate_loci()`, `read_manifest_ids()`.
- `src/createcompendia/gene.py` — `write_ensembl_gene_ids()`.
- `src/createcompendia/protein.py` — `write_ensembl_protein_ids()`.
- `src/snakefiles/datacollect.snakefile` — `get_ensembl` rule.
- `input_data/ensembl_genomes.tsv` — the genomes to take.
- `config.yaml` → `ensembl_organisms_url`, `ensembl_min_genebuilds`,
  `ensembl_alternate_loci_gff3s`.
- [#1381](https://github.com/NCATSTranslator/Babel/issues/1381) — why the download left BioMart.
- [#1438](https://github.com/NCATSTranslator/Babel/issues/1438) — choosing genomes from
  `species.json` directly.
- [#1389](https://github.com/NCATSTranslator/Babel/issues/1389) — whether to add the strain and
  breed genomes BioMart never served.
- [#1436](https://github.com/NCATSTranslator/Babel/issues/1436) — whether to keep the genes on
  alternate loci.
- [#1392](https://github.com/NCATSTranslator/Babel/issues/1392) — reporting the Wuzhishan pig's
  stale `md5sum.txt` to Ensembl.
