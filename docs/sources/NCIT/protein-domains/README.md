# NCIT protein domains as `biolink:ProteinDomain`

NCIT files its protein domains under "Anatomic Structure, System, or Substance", so Babel used to
ship them as `biolink:AnatomicalEntity`. The anatomy pipeline now leaves them out
([`../anatomy-exclusions/`](../anatomy-exclusions/README.md)), and the `proteindomain` pipeline
(`src/createcompendia/proteindomain.py`) gives them their own compendium, `ProteinDomain.txt`.

## What the pipeline takes

Every subclass of [`NCIT:C13379`](http://purl.obolibrary.org/obo/NCIT_C13379) "Protein Domain",
typed `biolink:ProteinDomain`, one clique per term. One branch is left out:
[`NCIT:C13189`](http://purl.obolibrary.org/obo/NCIT_C13189) "Epitope". An epitope is defined by
what an antibody binds, not by protein structure, and the branch also holds
[`NCIT:C13239`](http://purl.obolibrary.org/obo/NCIT_C13239) "Hapten", which is a small molecule.
The rest of NCIT:C14134 "Macromolecular Structure" stays out of every compendium. That includes
post-translational modification sites, secondary structure, sequences and glycans.

The Biolink Model registers no prefixes for `ProteinDomain`, so the pipeline passes
`extra_prefixes=[NCIT]` to `write_compendium()`, which would otherwise drop every CURIE. As with
any extra prefix, the CURIE is kept but can never win the preferred-identifier contest. Here that
makes no difference, since each clique holds only its one NCIT CURIE.

## What moves

[`rehomed.tsv`](rehomed.tsv) lists all 150 re-homed CURIEs, and [`summary.tsv`](summary.tsv)
counts them. Both are measured against 2026jul22:

- **147 were single-identifier `AnatomicalEntity` cliques.** They now become `ProteinDomain`
  cliques.
- **3 shared a `CellularComponent` clique** with a UMLS CUI or MeSH descriptor. Those partners stay
  in anatomy, still `CellularComponent`, and the NCIT term leaves the clique: anatomy skips concord
  pairs naming a re-homed CURIE (config.yaml: `anatomy_ncit_rehoming_pipelines`), so the term isn't
  in two compendia.
  - [`NCIT:C13746`](http://purl.obolibrary.org/obo/NCIT_C13746) "Ring Finger Domain" leaves
    `MESH:D054829` and `UMLS:C1521759`.
  - [`NCIT:C13457`](http://purl.obolibrary.org/obo/NCIT_C13457) "Cytoplasmic Domain" leaves
    `UMLS:C1511625`.
  - [`NCIT:C13405`](http://purl.obolibrary.org/obo/NCIT_C13405) "Drug Binding Site" leaves
    `UMLS:C1512067`.

Samples:

| CURIE | Label | Note |
| --- | --- | --- |
| [`NCIT:C13339`](http://purl.obolibrary.org/obo/NCIT_C13339) | "SH2 Domain" | a named domain |
| [`NCIT:C13732`](http://purl.obolibrary.org/obo/NCIT_C13732) | "Bromodomain" | a named domain |
| [`NCIT:C13290`](http://purl.obolibrary.org/obo/NCIT_C13290) | "Kringle Domain" | a named domain |
| [`NCIT:C14075`](http://purl.obolibrary.org/obo/NCIT_C14075) | "Tyrosine Kinase Domain" | a named domain |
| [`NCIT:C97565`](http://purl.obolibrary.org/obo/NCIT_C97565) | "Forkhead Box" | DNA-binding domain |
| [`NCIT:C13294`](http://purl.obolibrary.org/obo/NCIT_C13294) | "C2H2 Zinc Finger" | DNA-binding domain |
| [`NCIT:C13291`](http://purl.obolibrary.org/obo/NCIT_C13291) | "Leucine Zipper" | structural motif |
| [`NCIT:C14084`](http://purl.obolibrary.org/obo/NCIT_C14084) | "KDEL Motif" | short sequence motif |
| [`NCIT:C13288`](http://purl.obolibrary.org/obo/NCIT_C13288) | "RGD Motif" | short sequence motif |
| [`NCIT:C47935`](http://purl.obolibrary.org/obo/NCIT_C47935) | "Active Site" | a site, not a domain |
| [`NCIT:C13246`](http://purl.obolibrary.org/obo/NCIT_C13246) | "Fab Fragment" | antibody fragment |
| [`NCIT:C13247`](http://purl.obolibrary.org/obo/NCIT_C13247) | "Immunoglobulin Fc" | antibody fragment |

## Open questions

- **Motifs, sites and immunoglobulin fragments.** Biolink defines a protein domain as a part of a
  protein that can "evolve, function, and exist independently". Short motifs (KDEL, RGD, Walker-A),
  sites (Active Site, Drug Binding Site) and antibody fragments (Fab, Fc) don't strictly meet that
  definition, but they are typed `ProteinDomain` because no closer Biolink class exists.
- **The three split cliques.** "Ring Finger Domain" leaves a MeSH descriptor and a UMLS CUI that are
  themselves about protein domains. The clique is typed `CellularComponent` because UMLS gives all
  three partner CUIs the semantic type T026 "Cell Component". Moving those partners as well would
  mean giving this pipeline UMLS and MeSH ownership (see `docs/sources/UMLS/CuiFollowsMesh.md`),
  which is out of scope here.

## Regenerating

After building the pipeline's ids file (`uv run snakemake --cores 1 proteindomain_ncit_ids`):

```bash
uv run python docs/sources/NCIT/scripts/rehoming_report.py \
    path/to/intermediate babel_downloads/NCIT/labels docs/sources/NCIT/protein-domains \
    babel_outputs/intermediate/proteindomain/ids/NCIT
```

See the script's docstring for what it replays and asserts.
