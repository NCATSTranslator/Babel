# EFO disease classes joined by label

`build_efo_label_concord()` (in `src/createcompendia/diseasephenotype.py`, rule
`disease_efo_label_concord`) writes the `EFO_label` concord. This page records what it links and
how often EFO's own cross-references agree.

## Why a label match

EFO's disease classes are concorded through their `exactMatch`es only (see
[`../README.md`](../README.md)), and only a few dozen have one. Without this concord, the other
classes ship as single-identifier cliques, and about 670 of them carry a label that an existing
clique already has: [`EFO:0009025`](http://www.ebi.ac.uk/efo/EFO_0009025) "Bardet-Biedl syndrome 5"
beside `MONDO:0014434`, for instance. NameRes would then return both.

EFO's `hasDbXref` annotations often name the same disease, but Babel doesn't concord them for
disease classes, because some name a broader or related concept and merged unrelated cliques. So the
label is the signal, used with the rule and guards of GARD's label concord
([`../../GARD/label-matches/README.md`](../../GARD/label-matches/README.md)):

- Only EFO classes typed `biolink:Disease` that no other disease concord names are considered.
  Measurement and phenotype classes are left out: a measurement named like a disease is not that
  disease.
- Labels are compared case-insensitively against the vocabularies in
  `config.yaml: disease_efo_label_match_prefixes`, in priority order: MONDO, DOID, Orphanet, MeSH,
  NCIT, UMLS. The first vocabulary with a match decides, and a label two of its identifiers share is
  skipped.
- At most one row is written per EFO class. Each one joins a single-identifier clique to one
  existing clique, so this concord can never merge two existing cliques.

`EFO_label` runs just before `GARD_label` in `disease_concords`. Each one reads every concord ahead
of it.

## What it links

[`scripts/efo_label_match_report.py`](scripts/efo_label_match_report.py) runs the production
function over a finished build and checks each row against EFO's xrefs. Its output is in
[`efo_label_match_report.txt`](efo_label_match_report.txt), and every row is in
[`label-matches.csv`](label-matches.csv). The run measured here used a local `disease` build of the
branch of #1332 (2026-12-02, EFO 3.95.0), with these numbers:

- Of EFO's 1,100 disease classes, 24 are placed by another concord.
- Of the remaining 1,076, 667 get a row: 187 to MONDO, 153 to UMLS, 144 to MeSH, 132 to NCIT and
  51 to DOID.

That build predates #1306, so its Orphanet ids don't match their labels, and Orphanet got no rows.
In a current build, some rows will go to Orphanet instead of the vocabularies after it.

## How often EFO's xrefs agree

For each row, the report asks whether the clique the target is in also holds one of the EFO class's
xref targets:

| Verdict | Rows |
|---|---|
| Agrees: the target's clique holds one of the class's xref targets | 533 |
| Disagrees: the class's xrefs are all in other cliques | 14 |
| No xref of the class is in the build | 114 |
| The target is in no compendium | 6 |

So 533 of the 547 rows that can be checked agree, or 97.4%. The six whose target is in no compendium
are DOID terms in HP-led cliques, such as `DOID:1824` "status epilepticus". Biolink doesn't
register DOID for `PhenotypicFeature`, so the DOID term isn't written. The EFO class joins that
phenotype clique, where its xref to the HP term already points.

Most of the 14 disagreements are exact-label targets where EFO's xref names something broader or
merely related. [`EFO:0004278`](http://www.ebi.ac.uk/efo/EFO_0004278) "sudden cardiac arrest" joins
`MONDO:0100511` "sudden cardiac arrest", while its xrefs point at "sudden cardiac failure,
infantile" and "cardiac conduction defect". A few land in a clique that is itself questionable:
[`EFO:0010956`](http://www.ebi.ac.uk/efo/EFO_0010956) "peroxisome biogenesis disorder,
complementation group 7" matches a UMLS concept in the clique of "peroxisome biogenesis disorder 6A
(Zellweger)". The CSV lists all 14 with `verdict` = `disagrees`.

## Regenerating

```bash
uv run python docs/sources/EFO/label-matches/scripts/efo_label_match_report.py \
    --intermediate-dir babel_outputs/intermediate --download-dir babel_downloads \
    --compendia-dir babel_outputs/compendia > docs/sources/EFO/label-matches/efo_label_match_report.txt
```

The build has to have run the disease pipeline: the script reads `intermediate/disease/ids` and
`concords`, `babel_downloads/<PREFIX>/labels` and `EFO/efo.owl`, and the `Disease` and
`PhenotypicFeature` compendia.
