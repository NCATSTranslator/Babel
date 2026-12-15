# EFO measurement classes as `biolink:ClinicalFinding`

`diseasephenotype.EFO_ID_ROOTS` types the 7,571 EFO classes under
[`EFO:0001444`](http://www.ebi.ac.uk/efo/EFO_0001444) "measurement" (EFO 3.95.0)
[`biolink:ClinicalFinding`](https://biolink.github.io/biolink-model/ClinicalFinding/), not
`biolink:PhenotypicFeature`. ClinicalFinding is a subclass of PhenotypicFeature, so these classes
still answer a query for one. This page records the case for that type, what it changes, and
examples of the classes concerned, so that the choice can be reviewed.

## Why ClinicalFinding

EFO's measurement classes are what the GWAS Catalog reports associations for: blood levels of
proteins and metabolites, anthropometric and cardiovascular measures, questionnaire scores.
Biolink 4.4.3 describes ClinicalFinding as "broad enough to tag clinical lab measurements and other
biological attributes taken as 'clinical traits' with some statistical score, for example, a p value
in genetic associations", and registers EFO for it. #569 moved UMLS's "Finding" and "Laboratory or
Test Result" off PhenotypicFeature for the same reason.

The other candidates fit worse:

- [`biolink:Phenomenon`](https://biolink.github.io/biolink-model/Phenomenon/), #569's choice for
  UMLS T033 "Finding", registers no prefixes, so EFO ids would need an `extra_prefixes`
  exemption. It also isn't a `DiseaseOrPhenotypicFeature`, the class that trait associations are
  modelled against, so these classes would leave it.
- `biolink:ClinicalMeasurement` is an `Attribute`, a property of an edge, not a node class.
- Biolink has no `Finding` class.

## Are they clinical findings?

That is the question to review. EFO defines most of these classes as *measurements*, the act of
quantifying something, rather than as an observation about a patient: 3,812 are under "protein
measurement" and 2,212 under "metabolite measurement", nearly all defined as "Quantification of the
amount of X in a sample". A minority name an observation, a demographic fact or a behaviour.

The table takes one example from each of ten branches under "measurement", picked by hand to show
that range: four of the largest branches and six smaller ones of different kinds. Each example is
one of the five that `measurement_branches.csv` gives for its branch. "In 2026jul22" is what
`classify_disease_clique()` makes of the class's clique in that build (see below).

| Branch (EFO classes under it) | Example | EFO's definition | In 2026jul22 |
|---|---|---|---|
| protein measurement (3,812) | [`EFO:0802400`](http://www.ebi.ac.uk/efo/EFO_0802400) "chymotrypsin-like elastase family member 3B measurement" | Quantification of chymotrypsin-like elastase family member 3B in a sample. | ClinicalFinding |
| metabolite measurement (2,212) | [`EFO:0800839`](http://www.ebi.ac.uk/efo/EFO_0800839) "X-22162 measurement" | Quantification of the amount of X-22162 in a sample. | ClinicalFinding |
| lipid or lipoprotein measurement (665) | [`EFO:0010419`](http://www.ebi.ac.uk/efo/EFO_0010419) "triacylglycerol 54:1 measurement" | The quantification of triacylglycerol 54:1 levels in some body fluid, used as a biomarker for disease. | ClinicalFinding |
| seropositivity measurement (128) | [`EFO:0803688`](http://www.ebi.ac.uk/efo/EFO_0803688) "SARS coronavirus seropositivity" | The result of a measurement of circulating antibodies specific to a SARS coronavirus antigen. | ClinicalFinding |
| hematological measurement (120) | [`EFO:0004305`](http://www.ebi.ac.uk/efo/EFO_0004305) "erythrocyte count" | The number of red blood cells per unit volume in a sample of venous blood. | PhenotypicFeature (MeSH, SNOMED CT) |
| anthropometric measurement (71) | [`EFO:0003965`](http://www.ebi.ac.uk/efo/EFO_0003965) "very low birth weight infant" | An infant whose weight at birth is less than 1500 grams (3.3 lbs), regardless of gestational age. | Disease (vote) |
| temporal measurement (53) | [`EFO:0004953`](http://www.ebi.ac.uk/efo/EFO_0004953) "date of diagnosis" | The point at which a clinical diagnosis is made. | PhenotypicFeature (SNOMED CT) |
| drug use measurement (34) | [`EFO:0009942`](http://www.ebi.ac.uk/efo/EFO_0009942) "Glucocorticoid use measurement" | Quantification of some aspect of the use of glucocorticoids. | ClinicalFinding |
| vital signs (11) | [`EFO:0006336`](http://www.ebi.ac.uk/efo/EFO_0006336) "diastolic blood pressure" | The blood pressure after the contraction of the heart while the chambers of the heart refill with blood. | PhenotypicFeature (MedDRA, SNOMED CT) |
| personality trait measurement (9) | [`EFO:0007660`](http://www.ebi.ac.uk/efo/EFO_0007660) "neuroticism measurement" | Quantification of some aspect of neuroticism or neurotic behaviour, such as severity or frequency of neurotic behaviour. This is usually assessed via a standardised questionnaire. | ClinicalFinding |

[`measurement_branches.csv`](measurement_branches.csv) has all 360 branches with a ClinicalFinding
class under them: each branch's count and up to five examples, spread evenly across the branch in
CURIE order, with their labels and definitions. A class under several branches is counted in each:
EFO also files many measurement classes under imported OBA and PATO classes, so "anatomical entity
attribute" and "amount" overlap the protein and metabolite branches.

## Which cliques become ClinicalFinding

A ClinicalFinding member votes as a PhenotypicFeature, so it never changes whether a clique is a
Disease. A clique the vote makes a PhenotypicFeature becomes a ClinicalFinding only if:

- its ClinicalFinding members are at least as many as its PhenotypicFeature members; and
- Biolink registers every member's prefix for ClinicalFinding (LOINC, NCIT and EFO in 4.4.3).

Otherwise it stays a PhenotypicFeature, as it was. Typing it ClinicalFinding would make
`write_compendium()` drop the members Biolink doesn't register for ClinicalFinding: UMLS, MeSH,
SNOMED CT and MedDRA codes. ClinicalFinding cliques are written to `PhenotypicFeature.txt`, with
their own type, so no new compendium file is needed.

Replayed over the 2026jul22 build with EFO 3.95.0
([`replay_clinical_finding.txt`](replay_clinical_finding.txt)):

| Cliques holding a measurement class | Count |
|---|---|
| PhenotypicFeature → ClinicalFinding, the class alone | 7,303 |
| PhenotypicFeature → ClinicalFinding, with NCIT ids | 95 |
| Stay PhenotypicFeature: a member's prefix isn't registered for ClinicalFinding | 151 |
| Stay PhenotypicFeature: outvoted by PhenotypicFeature members | 2 |
| Stay Disease | 5 |

**The best-known traits stay PhenotypicFeature.** Classes such as
[`EFO:0004340`](http://www.ebi.ac.uk/efo/EFO_0004340) "body mass index",
[`EFO:0004612`](http://www.ebi.ac.uk/efo/EFO_0004612) "high density lipoprotein cholesterol
measurement" and [`EFO:0000246`](http://www.ebi.ac.uk/efo/EFO_0000246) "age" share a clique with
UMLS, MeSH, SNOMED CT or MedDRA codes for the same thing, so they are among the 151. What becomes a
ClinicalFinding is mostly the long tail of protein and metabolite assays that nothing else names.
Four of the 151 are blood groups, such as
[`EFO:0600060`](http://www.ebi.ac.uk/efo/EFO_0600060) "blood group A", whose HP partner is outside
[`HP:0000118`](http://purl.obolibrary.org/obo/HP_0000118) "Phenotypic abnormality", the only HP
root Babel ingests. That leaves the HP term untyped, so it can't lead the clique, and Biolink
doesn't register HP for ClinicalFinding.

[`kept_phenotypic_feature.tsv`](kept_phenotypic_feature.tsv) lists all 158 cliques that hold a
measurement class but aren't typed ClinicalFinding. It gives each clique's reason and every member,
with its label and declared type.

## Regenerating

```bash
uv run python docs/sources/EFO/measurement/scripts/replay_clinical_finding.py \
    babel_downloads/EFO/efo.owl --duckdb-dir <build>/duckdb > docs/sources/EFO/measurement/replay_clinical_finding.txt
```

`efo.owl` is what `uv run snakemake --cores 1 babel_downloads/EFO/efo.owl` downloads, and
`<build>/duckdb` is a build's DuckDB export (`Identifier.parquet` and
`duckdbs/filename=<Type>/compendium.duckdb`). Without `--duckdb-dir` the script writes only
`measurement_branches.csv`. It runs the production `write_efo_ids()` and
`classify_disease_clique()`; its docstring says what a replay over a finished build can't see.
`test_biolink_registers_efo_but_not_umls_for_clinical_finding` fails if Biolink starts registering
UMLS, MeSH, SNOMED CT or MedDRA for ClinicalFinding, which would move many of the 151; rerun this
then.
