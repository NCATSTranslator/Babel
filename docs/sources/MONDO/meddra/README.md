# MONDO's MedDRA mappings: the `MONDO_MEDDRA` concord

MONDO asserts its MedDRA mappings as `oboInOwl:hasDbXref` and only three of them as
`skos:exactMatch`, so the `MONDO` concord, which reads exact matches, sees almost none of them
([#1045](https://github.com/NCATSTranslator/Babel/issues/1045)). Since that issue, Babel reads them
as a concord of their own, `MONDO_MEDDRA`, written by `build_disease_obo_relationships()` in
`src/createcompendia/diseasephenotype.py`. This page records what the mappings are, what reading
them changes, and why the concord is glommed late and filtered as it is.

## What MONDO's MedDRA mappings are

[`xref-summary.json`](xref-summary.json) describes the concord as built from UberGraph on
2026-12-21: 1,469 rows from 1,397 MONDO terms to 1,441 MedDRA codes, after two rows whose code
isn't eight digits were left out (below). 984 of the codes are MedDRA preferred terms and 450
lowest-level terms. Seven are grouping terms (High Level Group Terms, High Level Terms and one
Standardised MedDRA Query).

**Most come from Orphanet.** `mondo.obo` keeps the `source` annotation on each xref, which UberGraph
does not serve: 1,184 rows come from Orphanet's own MedDRA mappings, which Orphanet marks exact
(`source="Orphanet:437/e"`), and 248 come from EFO. Orphanet maps each of its diseases to the
nearest MedDRA term, so an "exact" Orphanet mapping is often a broader MedDRA term on a narrower
disease: [`MONDO:0002629`](http://purl.obolibrary.org/obo/MONDO_0002629) "bone osteosarcoma" maps to
[`MEDDRA:10031291`](http://identifiers.org/meddra/10031291) "Osteosarcoma". That is why the
mappings are read late (below).

**They are not 1:1.** 26 MedDRA codes are claimed by two or three MONDO terms
([`collisions.csv`](collisions.csv)). Most are a code naming a disease with subtypes MedDRA doesn't
split: [`MEDDRA:10001843`](http://identifiers.org/meddra/10001843) "Alport's syndrome" is claimed by
"Alport syndrome" and its autosomal recessive and X-linked forms. `OVERUSE_FILTERED_CONCORDS`
drops every row of such a code, scoped to MEDDRA; `tests/pipeline/test_mondo_meddra.py` fails if the
share of shared codes, or the worst fan-out, grows enough to need another look.

**Two codes are typos.** `MEDDRA:1008095` on
[`MONDO:0006694`](http://purl.obolibrary.org/obo/MONDO_0006694) "cerebral atherosclerosis" is a
digit short, and `MEDDRA:100233350` on
[`MONDO:0006733`](http://purl.obolibrary.org/obo/MONDO_0006733) "dry eye syndrome" a digit long.
Every MedDRA code in UMLS 2026AA has eight digits, so `MEDDRA_CODE_PATTERN` leaves out any that
doesn't, and `metadata-MONDO_MEDDRA.yaml` lists the rows it left out.

## Most of them already reached their MONDO term through UMLS

UMLS files every MedDRA code under a CUI, and the `UMLS` concord joins the two; a MONDO term with an
exact match to that CUI then holds the code. Replayed over a disease build of 2026-12-02,
**1,265 of the 1,469 rows were already in their MONDO term's clique without `MONDO_MEDDRA`**
([`replay/codes.tsv`](replay/codes.tsv), outcome `unchanged`).

Where the two routes disagree, UMLS is more often right. Glommed before `UMLS`, as #1045 first
proposed, `MONDO_MEDDRA` took 106 codes out of another MONDO term's clique, such as
[`MEDDRA:10028641`](http://identifiers.org/meddra/10028641) "Myopathy" out of
[`MONDO:0005336`](http://purl.obolibrary.org/obo/MONDO_0005336) "myopathy" and into
[`MONDO:0020120`](http://purl.obolibrary.org/obo/MONDO_0020120) "skeletal muscle disorder". It also
moved members between 11 pairs of MONDO cliques, since the CUI a code carries then follows the
code ([`replay-before-umls/`](replay-before-umls/summary.json)). So `config.yaml: disease_concords`
lists `MONDO_MEDDRA` after `UMLS`, `DOID`, `EFO` and `Manual`. There it can only place a code that
no other concord places, or join the clique of a UMLS concept that no other MONDO term claims, since
MONDO is a unique prefix. The other 107 rows are outcome `elsewhere` in
[`replay/codes.tsv`](replay/codes.tsv): the code stays where UMLS put it.

## What it changes

In config order, with the bad-xrefs rows below, `MONDO_MEDDRA` places 3 codes nothing else does:

| MONDO term | MedDRA code |
| --- | --- |
| [`MONDO:0005594`](http://purl.obolibrary.org/obo/MONDO_0005594) "severe cutaneous adverse reaction" | [`MEDDRA:20000020`](http://identifiers.org/meddra/20000020) "Severe cutaneous adverse reactions (SMQ)" |
| [`MONDO:0008214`](http://purl.obolibrary.org/obo/MONDO_0008214) "Pelger-Huet anomaly" | [`MEDDRA:10029377`](http://identifiers.org/meddra/10029377) "Neutrophil Pelger-Huet anomaly present" |
| [`MONDO:0015469`](http://purl.obolibrary.org/obo/MONDO_0015469) "craniosynostosis" | [`MEDDRA:10048907`](http://identifiers.org/meddra/10048907) "Premature closure of cranial sutures" |

and joins 17 pairs of cliques ([`replay/merges.tsv`](replay/merges.tsv) lists every member). Each
`MEDDRA:` clique is a UMLS concept with its MedDRA codes, named by its first member:

| MONDO clique | joined with the clique of |
| --- | --- |
| [`MONDO:0002546`](http://purl.obolibrary.org/obo/MONDO_0002546) "schwannoma" (20 ids) | [`MEDDRA:10029235`](http://identifiers.org/meddra/10029235) "Neurilemmoma benign" (4 ids) |
| [`MONDO:0006664`](http://purl.obolibrary.org/obo/MONDO_0006664) "atrial septal defect" (23 ids) | [`MEDDRA:10068864`](http://identifiers.org/meddra/10068864) "Interauricular communication" (2 ids) |
| [`MONDO:0006730`](http://purl.obolibrary.org/obo/MONDO_0006730) "drug psychosis" (9 ids) | [`MEDDRA:10013741`](http://identifiers.org/meddra/10013741) "Drug psychosis, unspecified" (3 ids) |
| [`MONDO:0007243`](http://purl.obolibrary.org/obo/MONDO_0007243) "Burkitt lymphoma" (29 ids) | [`MEDDRA:10053518`](http://identifiers.org/meddra/10053518) "Small non-cleaved cell lymphoma" (2 ids) |
| [`MONDO:0010027`](http://purl.obolibrary.org/obo/MONDO_0010027) "free sialic acid storage disease, infantile form" (11 ids) | [`MEDDRA:10067532`](http://identifiers.org/meddra/10067532) "Infantile free sialic acid storage disease" (2 ids) |
| [`MONDO:0010913`](http://purl.obolibrary.org/obo/MONDO_0010913) "Caroli disease" (16 ids) | [`MEDDRA:10013003`](http://identifiers.org/meddra/10013003) "Dilatation intrahepatic duct congenital" (3 ids) |
| [`MONDO:0011676`](http://purl.obolibrary.org/obo/MONDO_0011676) "PHACE syndrome" (9 ids) | [`MEDDRA:10068032`](http://identifiers.org/meddra/10068032) "PHACES syndrome" (3 ids) |
| [`MONDO:0015247`](http://purl.obolibrary.org/obo/MONDO_0015247) "opsoclonus-myoclonus syndrome" (11 ids) | [`MEDDRA:10053854`](http://identifiers.org/meddra/10053854) "Opsoclonus myoclonus" (4 ids) |
| [`MONDO:0016505`](http://purl.obolibrary.org/obo/MONDO_0016505) "aldosterone-producing adrenal cortex adenoma" (8 ids) | [`MEDDRA:10056950`](http://identifiers.org/meddra/10056950) "Aldosteronoma" (3 ids) |
| [`MONDO:0017395`](http://purl.obolibrary.org/obo/MONDO_0017395) "fixed pigmented erythema" (10 ids) | [`MEDDRA:10048796`](http://identifiers.org/meddra/10048796) "Fixed pigmented erythema" (2 ids) |
| [`MONDO:0017607`](http://purl.obolibrary.org/obo/MONDO_0017607) "caudal regression sequence" (12 ids) | [`MEDDRA:10068896`](http://identifiers.org/meddra/10068896) "Caudal dysplasia syndrome" (2 ids) |
| [`MONDO:0018215`](http://purl.obolibrary.org/obo/MONDO_0018215) "paraneoplastic neurologic syndrome" (8 ids) | [`MEDDRA:10072106`](http://identifiers.org/meddra/10072106) "Paraneoplastic neurological syndrome" (2 ids) |
| [`MONDO:0018898`](http://purl.obolibrary.org/obo/MONDO_0018898) "primary cutaneous lymphoma" (9 ids) | [`MEDDRA:10051708`](http://identifiers.org/meddra/10051708) "Lymphoma cutis" (4 ids) |
| [`MONDO:0019204`](http://purl.obolibrary.org/obo/MONDO_0019204) "respiratory bronchiolitis-interstitial lung disease syndrome" (8 ids) | [`MEDDRA:10066393`](http://identifiers.org/meddra/10066393) "Respiratory bronchiolitis-associated interstitial lung disease" (3 ids) |
| [`MONDO:0020321`](http://purl.obolibrary.org/obo/MONDO_0020321) "acute undifferentiated leukemia" (13 ids) | [`MEDDRA:10045516`](http://identifiers.org/meddra/10045516) "Undifferentiated type acute leukaemia" (3 ids) |
| [`MONDO:0020356`](http://purl.obolibrary.org/obo/MONDO_0020356) "coloboma of iris" (11 ids) | [`MEDDRA:10052642`](http://identifiers.org/meddra/10052642) "Iris coloboma" (3 ids) |
| [`MONDO:0100114`](http://purl.obolibrary.org/obo/MONDO_0100114) "dry age related macular degeneration" (9 ids) | [`MEDDRA:10075567`](http://identifiers.org/meddra/10075567) "Dry age-related macular degeneration" (2 ids) |

That replay also had 21 more pairs to join, which `input_data/mondo_badxrefs.txt` stops, as it does
[`MONDO:0006973`](http://purl.obolibrary.org/obo/MONDO_0006973) "skin appendage carcinoma"'s mapping
to the grouping term [`MEDDRA:10040798`](http://identifiers.org/meddra/10040798) "Skin appendage
conditions". Ten would have merged an HP phenotype's clique into a narrower MONDO disease's, since
MedDRA has no disease/phenotype split: [`HP:0100660`](http://purl.obolibrary.org/obo/HP_0100660)
"Dyskinesia" into [`MONDO:0006732`](http://purl.obolibrary.org/obo/MONDO_0006732) "drug-induced
dyskinesia". Eleven would have joined a broader UMLS concept to a narrower MONDO term: "Vitamin E
deficiency" to "familial isolated deficiency of vitamin E". The file names each row's two cliques; a
row comes out once MONDO drops the mapping, or a replay shows it no longer joins them.

## Regenerating

`analyze_meddra_xrefs.py` needs a `MONDO_MEDDRA` concord (`uv run snakemake -c 1
get_disease_obo_relationships` writes one in seconds), MONDO's labels, UMLS's `MRCONSO.RRF`, and,
for the provenance counts, `mondo.obo`:

```bash
mkdir -p data/mondo-meddra/download
curl -sL -o data/mondo-meddra/download/mondo.obo http://purl.obolibrary.org/obo/mondo.obo
uv run python docs/sources/MONDO/meddra/scripts/analyze_meddra_xrefs.py \
    --concord babel_outputs/intermediate/disease/concords/MONDO_MEDDRA \
    --mondo-labels babel_downloads/MONDO/labels --mrconso babel_downloads/UMLS/MRCONSO.RRF \
    --mondo-obo data/mondo-meddra/download/mondo.obo \
    --summary docs/sources/MONDO/meddra/xref-summary.json \
    --collisions docs/sources/MONDO/meddra/collisions.csv
```

`mondo.obo` was the 2026-12-01 release, a newer MONDO than UberGraph served, so two of the
concord's rows are not in it (`"not in mondo.obo"` in the summary).

`replay_mondo_meddra.py` replays the disease cliques with and without the concord. It needs a
disease build's `intermediate/` with `disease/concords/MONDO_MEDDRA` in it, and rebuilds the
`UMLS_followers` concord from `MRCONSO.RRF` and `MRSTY.RRF`, so codes that follow an unclaimed CUI
([#1169](https://github.com/NCATSTranslator/Babel/issues/1169)) are placed in both runs, as in a
build. Add `--before-umls` for the order the build rejected:

```bash
uv run python docs/sources/MONDO/meddra/scripts/replay_mondo_meddra.py <build>/intermediate \
    --downloads babel_downloads --mrconso babel_downloads/UMLS/MRCONSO.RRF \
    --mrsty babel_downloads/UMLS/MRSTY.RRF --out docs/sources/MONDO/meddra/replay
```

The outputs here come from a local disease build of 2026-12-02 brought up to current code with
`docs/sources/EFO/pmid-xrefs/scripts/assemble_current_inputs.py` and a `UMLS` concord rebuilt from
UMLS 2026AA, plus the `MONDO_MEDDRA` concord above. The first build made with this concord has all
of them in its `intermediate/`, so the replay can be rerun over that build as it stands.
