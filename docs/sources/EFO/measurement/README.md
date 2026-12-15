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

## Measurement classes outside the lab and biomarker branches

Every class under "measurement" is typed ClinicalFinding, though only the lab and biomarker assays
clearly fit Biolink's description. The rest stay ClinicalFinding rather than being dropped because
nearly all of them normalized as PhenotypicFeature before, and ClinicalFinding is a subclass of
that. Which of them need another type, or no place in Babel, is still to be decided in
[#1418](https://github.com/NCATSTranslator/Babel/issues/1418).

Typing each class directly under "measurement" (each *branch*) separately is the wrong unit:

- Only three Biolink classes accept EFO identifiers: `Disease`, `PhenotypicFeature` and
  `ClinicalFinding`. Any other type needs an `extra_prefixes` exemption or a Biolink change.
- 263 of the 360 branches are a single class. Only 36 hold ten or more.
- [`PATO:0000070`](http://purl.obolibrary.org/obo/PATO_0000070) "amount" and
  [`OBA:0100003`](http://purl.obolibrary.org/obo/OBA_0100003) "anatomical entity attribute" aren't
  kinds of measurement. They are a second axis across EFO's own branches: 1,083 of their 1,085 and
  1,088 classes are also under an EFO branch, mostly protein and lipid measurements.

So [`group_measurement_branches.py`](scripts/group_measurement_branches.py) proposes a handful of
groups of EFO branches instead ([`branch_groups.txt`](branch_groups.txt)). A class goes to the first
group with a branch above it:

| Proposed group | Classes | Branches |
|---|---|---|
| Lab or biomarker assay | 6,629 | protein, metabolite, lipid, hematological, seropositivity and 13 more |
| Physiological or anthropometric | 195 | cardiovascular, anthropometric, bone, eye, pulmonary function, vital signs, neuroimaging |
| Behavioural or psychological | 109 | mental or behavioural disorder biomarker, personality trait, psychological |
| Exposure or consumption | 94 | drug use, diet, environmental exposure, beverage consumption |
| Temporal or population | 63 | temporal, population |
| In no group | 481 | the single-class branches and the smaller ones |

For each group, the choice is one of three: keep ClinicalFinding; give it another type, such as
`biolink:BehavioralFeature`, which accepts no identifiers today, so it would need Biolink to
register EFO; or leave its classes out of `ids/EFO`. That last option suits classes that describe
an experiment rather than a person: "passage number", "collection latitude", "CASCOT confidence
score measurement". [`branch_groups.csv`](branch_groups.csv) lists each grouped branch, and
[`ungrouped_classes.csv`](ungrouped_classes.csv) lists the 481 ungrouped classes with their
definitions, to sort by hand.

## Regenerating

```bash
uv run python docs/sources/EFO/measurement/scripts/replay_clinical_finding.py \
    babel_downloads/EFO/efo.owl --duckdb-dir <build>/duckdb > docs/sources/EFO/measurement/replay_clinical_finding.txt
uv run python docs/sources/EFO/measurement/scripts/group_measurement_branches.py \
    babel_downloads/EFO/efo.owl > docs/sources/EFO/measurement/branch_groups.txt
```

`efo.owl` is what `uv run snakemake --cores 1 babel_downloads/EFO/efo.owl` downloads, and
`<build>/duckdb` is a build's DuckDB export (`Identifier.parquet` and
`duckdbs/filename=<Type>/compendium.duckdb`). Without `--duckdb-dir` the script writes only
`measurement_branches.csv`. It runs the production `write_efo_ids()` and
`classify_disease_clique()`; its docstring says what a replay over a finished build can't see.
`test_biolink_registers_efo_but_not_umls_for_clinical_finding` fails if Biolink starts registering
UMLS, MeSH, SNOMED CT or MedDRA for ClinicalFinding, which would move many of the 151; rerun this
then.
