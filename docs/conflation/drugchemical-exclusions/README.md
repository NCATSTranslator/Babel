# Why a DrugChemical conflation came apart

This page is for "these identifiers used to be conflated and now aren't" in the DrugChemical
conflation. It says where `build_conflation()` (`src/createcompendia/drugchemical.py`) drops a
pair of identifiers, how to read the exclusion report that records each drop, and how to trace a
regression between two builds. Issue [#754](https://github.com/NCATSTranslator/Babel/issues/754)
(Carbidopa) is the worked example. [`docs/Conflation.md`](../../Conflation.md) describes the
conflation output itself.

## The worked example: Carbidopa (#754)

Read from `https://stars.renci.org/var/babel_outputs/<build>/conflation/DrugChemical.txt` in June
2026:

- **2024oct24**: one conflation led by `CHEBI:3395`:
  `["CHEBI:3395", "CHEBI:39585", "PUBCHEM.COMPOUND:146037278", RXCUI:…×27, "UMLS:C1881339"]`.
- **2025sep1**: `CHEBI:3395` and `PUBCHEM.COMPOUND:146037278` are gone, `CHEBI:192511` is new, and
  the ~27 RxCUIs and `UMLS:C1881339` remain. That line also listed `CHEBI:39585` and `CHEBI:192511`
  twice each; `build_conflation()` now de-duplicates the members of each conflation, so a build made
  with it can't repeat one.

Since the RxCUIs barely changed and the two chemical identifiers dropped out, the likeliest cause is
in the chemical compendia: `CHEBI:3395` and `PUBCHEM.COMPOUND:146037278` no longer sharing a clique
with any of the RxCUIs. That is unconfirmed, because 2024oct24 published no `intermediate/` tree to
compare concords against, and it is no longer on stars.renci.org at all.

## Where `build_conflation()` drops a pair

`build_conflation()` collects pairs of identifiers, normalizes each to its clique leader, merges the
pairs with `glom()`, and writes each merged set as one conflation. The pairs come from four places,
and each can drop one:

- **The RXNORM and UMLS concords** (`intermediate/drugchemical/concords/{RXNORM,UMLS}`). Both sides
  of a row are RxCUIs. A row is kept only if both belong to a clique in `Drug.txt` or a chemical
  compendium (`load_cliques_containing_rxcui()`); otherwise it is dropped. This is the bridge from a
  drug to its ingredient's chemical clique, so it is the likeliest place for a conflation to lose a
  member.
- **The PUBCHEM_RXNORM concord** (`RXCUI:… linked PUBCHEM.COMPOUND:…`). The code looks up both
  sides in the same RxCUI-to-clique maps. The object is never an RxCUI, so every row is dropped
  with "object not in any Drug or chemical clique", and this concord adds no pairs. The later checks
  on this path (no preferred CURIE, both sides in one clique, a non-chemical type) can't be reached
  until that lookup changes. In 2026jul22 that splits about 1,600 salts and hydrates from their
  parent drug's set ([#1533](https://github.com/NCATSTranslator/Babel/issues/1533)).
- **The manual concord file** (`input_data/manual_concords/drugchemical.tsv`). A row is dropped if
  either CURIE is in no chemical compendium, or if both are in the same clique.
- **After `glom()`**, a merged set that normalizes to a single clique is dropped, since it would
  conflate nothing.

Before any of this, `build_rxnorm_relationships()` leaves out an RxNorm relationship whose subject
has more than one object (a multi-ingredient drug), so that one product doesn't conflate all its
ingredients. That happens in a different rule, so the exclusion report doesn't record it.

An RxCUI's clique depends on how `write_rxnorm_ids()` (`src/datahandlers/umls.py`) typed it from its
RxNorm term types: `DF` (dose form) is left out, `IN` or `PIN` makes it a `ChemicalEntity`, `MIN` a
`MolecularMixture`, and anything else a `Drug`. Every one of these is a `biolink:ChemicalEntity`
descendant (`Drug` by way of `MolecularMixture` and `ChemicalMixture`, in Biolink 4.6.0), so the
non-chemical-type check never drops a pair because an RxCUI was typed `Drug`. That check catches a
clique of another kind entirely, such as `MESH:C415772`, which is a gene. What the typing does
change is which compendium, and so which clique, the RxCUI ends up in.

## The exclusion report

The `drugchemical_conflation` rule writes one row per dropped pair to
`babel_outputs/reports/drugchemical/excluded_pairs.tsv.gz`, published with the rest of `reports/`.
`ConflationExclusionRecorder` writes it. Its columns:

| Column                            | Meaning                                                                          |
|-----------------------------------|----------------------------------------------------------------------------------|
| `source`                          | `RXNORM`, `UMLS`, `PUBCHEM_RXNORM`, `Manual` or `glom`                           |
| `reason`                          | Which check dropped it (below)                                                   |
| `subject`, `object`               | The pair as the check saw it: raw RxCUIs, or clique leaders for later checks     |
| `subject_clique`, `object_clique` | The clique leader each raw RxCUI resolved to; empty if it resolved to none       |
| `subject_type`, `object_type`     | The Biolink types, for `non_chemical_type`                                       |
| `detail`                          | A short explanation, e.g. which side was in which kind of clique                 |

The reasons are `rxcui_not_in_any_clique`, `no_preferred_curie`, `self_pair`, `non_chemical_type`,
`manual_concord_not_in_compendium`, `manual_concord_self_pair` and `single_identifier_conflation`.
The count for each source and reason is also logged, and is written to
`babel_outputs/metadata/DrugChemical.yaml` under `Exclusions`.

A conflation is a list of clique leaders, and the report gives the clique leader beside every raw
RxCUI. So to find every drop that touched a conflation, search the report for each identifier in
the conflation as it was in a build where it was intact:

```bash
grep -F '"CHEBI:3395"' <intact-build>/conflation/DrugChemical.txt | jq -r '.[]' > members.txt
zcat <broken-build>/reports/drugchemical/excluded_pairs.tsv.gz | grep -F -w -f members.txt
```

Searching for one CURIE alone misses most drops: an RXNORM or UMLS row names RxCUIs, never
`CHEBI:3395` itself, and only names that clique's leader in `subject_clique` or `object_clique`.

A member with no row was never offered as a pair. Check whether its concord edge exists (next
section); if it does, the edge's RxCUIs were in no clique at all, or `build_rxnorm_relationships()`
left the relationship out.

## Tracing a regression between two builds

1. **Confirm it** in `conflation/DrugChemical.txt` from both builds.
2. **Compare the cliques** of the identifiers that dropped out: which clique each is in, and whether
   that clique still contains the RxCUIs. [`babel-clique-diff`](../../tools/CliqueDiff.md) reports
   which cliques split or lost members between two builds, and a build's DuckDB `Edge` table gives
   one CURIE's clique in one query (`docs/DataFormats.md`).
3. **Check the concords.** `duckdb/Concord.parquet` holds every concord edge of a build, including
   the three DrugChemical concords (`docs/DataFormats.md`), so it says whether an `RXCUI ↔ RXCUI`
   edge for the conflation's RxCUIs still exists.
4. **Read the exclusion report** as above, for a build made since it was added.
5. **Fix it, and pin the result in a test.** `tests/createcompendia/test_drugchemical.py` runs
   `build_conflation()` over a handful of small input files; a test like those can assert the
   conflation's members. If the fix is a curated pair, add it to
   `input_data/manual_concords/drugchemical.tsv`, following
   [`input_data/manual_concords/README.md`](../../../input_data/manual_concords/README.md).

## Re-running the conflation locally

The conflation doesn't need the chemical compendia rebuilt (a 512 GB rule that takes about five and
a half hours) or any source downloaded. Copy these from a build's published output, which
[`docs/FeedbackTriage.md`](../../FeedbackTriage.md#checking-a-build) says where to find, to the same
paths under `babel_outputs/`:

- `intermediate/drugchemical/concords/{RXNORM,UMLS,PUBCHEM_RXNORM}` and their `metadata-*.yaml`
- `compendia/Drug.txt` and the other chemical compendia (`chemical_outputs` in `config.yaml`)
- `icRDF.tsv`, into `babel_downloads/`

`input_data/manual_concords/drugchemical.tsv` is already in the repository. Then run the
`drugchemical_conflation` rule. It loads every chemical compendium into memory, and peaked at 57
GiB on the full 2026jul22 build (its `mem=` is 96G), so give it a large-memory machine or trimmed
compendia. Only builds that published an `intermediate/` tree have the concords.

## What the report doesn't cover

- Relationships `build_rxnorm_relationships()` leaves out while building the RXNORM concord, which
  happens in a different rule.
- The GeneProtein and ChemicalParent conflations. `ConflationExclusionRecorder` isn't specific to
  DrugChemical, so either could use it.
