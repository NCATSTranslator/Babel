# CHEBI

ChEBI is ingested from UberGraph and from four files pulled by `src/datahandlers/chebi.py`:

- `ChEBI_complete.sdf` — the structure file, read by `make_chebi_relations()` for secondary
  identifiers and KEGG COMPOUND / PubChem Compound cross-references. (Labels come from the OBO
  ontology via UberGraph, not from here; the SDF's `ChEBI NAME` tag is read only as a canary — see
  `CHEBI_SDF_KEYS`.)
- `database_accession.tsv` — the flat cross-reference table, covering the ChEBI entries that have no
  structure and so never appear in the SDF.
- `source.tsv` and `status.tsv` — the lookup tables that turn `database_accession.tsv`'s numeric
  `source_id` and `status_id` into a database name and a curation state.

Which ChEBI terms exist, and which are chemicals or roles, comes from UberGraph: both `ids/CHEBI`
files (chemicals' and chemical role's), the labels and the synonyms. UberGraph's copy can be older
than the files above, and nothing checks. A chemical it lacks has no ids row or label, and a role it
lacks isn't recognized as one, so a cross-reference can put it in a chemical clique.
[#1557](https://github.com/NCATSTranslator/Babel/issues/1557) plans to read both ids files from
ChEBI's own ontology file, and has a script that lists what UberGraph is missing. Move both ids
files together: a term ChEBI has reclassified could otherwise be in both, or in neither.

## Roles

ChEBI has two disjoint roots: [`CHEBI:24431`](http://purl.obolibrary.org/obo/CHEBI_24431) "chemical
entity" (what a chemical *is*) and [`CHEBI:50906`](http://purl.obolibrary.org/obo/CHEBI_50906)
"role" (what it *does*: "antidepressant", "vitamin (role)", "fluorescent dye"). Chemicals'
`ids/CHEBI` takes the first; the ChemicalRole compendium (`src/createcompendia/chemical_role.py`)
takes the second, typed `biolink:ChemicalRole`, together with MeSH's D27 Chemical Actions and Uses
descriptors and the UMLS CUIs that follow them
([`MeSH/Ingestion.md`](../MeSH/Ingestion.md#chemical-roles-d27-yields-to-every-other-pipeline)).

Roles used to reach `ChemicalEntity.txt` without ever being in an ids file: a MeSH↔ChEBI or PubChem
cross-reference pulled them into a chemical clique as concord-only members, so
[`CHEBI:35482`](http://purl.obolibrary.org/obo/CHEBI_35482) "opioid analgesic" normalized as a
chemical, and [`CHEBI:33229`](http://purl.obolibrary.org/obo/CHEBI_33229) "vitamin (role)" sat in
the vitamin E clique. In the 2026 dev NodeNorm, 214 of the 1,649 roles were in chemical cliques,
and 6 of those shared a clique with a specific compound's identifiers
([#101](https://github.com/NCATSTranslator/Babel/issues/101),
[#390](https://github.com/NCATSTranslator/Babel/issues/390)). Chemical role also takes the UMLS CUIs
whose MeSH atoms, entry terms included, are all on its MeSH descriptors and whose semantic types are
a substance's (`chemical_role.write_umls_ids()`). Of the protein-typed ones it takes only a
descriptor's own main heading, such as
[`UMLS:C1449702`](https://uts.nlm.nih.gov/uts/umls/concept/C1449702) "Protein Kinase Inhibitors",
and not the two that name a class of proteins or peptides (`PROTEIN_CLASS_CUIS`: Hemagglutinins and
Incretins), which stay in Protein apart from their descriptors. A few MeSH descriptors outside D27
are roles too, each named in chemical role's section of `src/datahandlers/mesh/tree_numbers.py`:
[`MESH:D015415`](http://id.nlm.nih.gov/mesh/D015415) "Biomarkers", for one, is in a clique with
[`CHEBI:59163`](http://purl.obolibrary.org/obo/CHEBI_59163) "biomarker". The main-heading CUI of
such a descriptor is taken whatever its semantic types, because UMLS types
[`UMLS:C0005516`](https://uts.nlm.nih.gov/uts/umls/concept/C0005516) "Biomarkers" as a Clinical
Attribute. Chemicals leaves out every CUI whose MeSH atoms are all on role descriptors, RxNorm
ingredients included: "Estrogens" and "Vitamin B Complex" are roles, and `RXCUI:4100` and
`RXCUI:11251` stay in chemicals without them. Chemical role owns its ChEBI, MeSH and UMLS ids
outright (`umls.ids_owned_outright()`), so chemicals' clique build skips every concord pair naming
one, and `chemicals.check_no_ids_owned_elsewhere()` fails the build if an ids file or the UniChem
partial lists one. It owns its roles' ChEBI secondary IDs the same way
(`chemical_role.write_secondary_chebi_ids()`), since `rule chemical_role_compendia` writes each one
after its role. Gene and process don't apply ownership, so `umls.write_mesh_ownership()` fails the
build if either selects a CUI chemical role owns; none does in UMLS 2026AA
(`scripts/count_role_cuis_in_gene_process.py`). Skipping concord pairs is all that keeps a role out
of another pipeline's cliques, so the DuckDB check `chemical_role_curies_in_one_compendium`
(`src/reports/duckdb_checks/`) fails the build if a role CURIE turns up in any other compendium.

### Identifiers whose only link is to a role

Skipping those pairs would also lose any identifier that is in no ids file and is cross-referenced
only to a role, so chemical role has to keep them itself. There were twelve in the 2026jul22 build:

- **Ten KEGG compounds**, on eight roles. KEGG has compounds for the generic participants in a
  reaction, such as `KEGG.COMPOUND:C00028` on
  [`CHEBI:15339`](http://purl.obolibrary.org/obo/CHEBI_15339) "acceptor".
  `chemical_role.build_chebi_relationships()` takes every KEGG compound that ChEBI lists *only*
  under roles. One also listed under a chemical stays with chemicals: `KEGG.COMPOUND:C00701` is on
  [`CHEBI:18282`](http://purl.obolibrary.org/obo/CHEBI_18282) "nucleobase" and on `CHEBI:22695`,
  which isn't a role.
- **Two MeSH descriptors outside D27**, which Wikidata pairs with a role:
  [`MESH:D000078622`](http://id.nlm.nih.gov/mesh/D000078622) "Nutrients" with
  [`CHEBI:33284`](http://purl.obolibrary.org/obo/CHEBI_33284) "nutrient", and
  [`MESH:D019587`](http://id.nlm.nih.gov/mesh/D019587) "Dietary Supplements" with
  [`CHEBI:50733`](http://purl.obolibrary.org/obo/CHEBI_50733) "nutraceutical". They are in trees no
  pipeline takes, so `tree_numbers.py` names them as chemical role's, which puts them in its
  `ids/MESH`.

The completeness reports can't show a loss like this, because they start from the ids files.
[`scripts/find_ids_linked_only_to_roles.py`](./scripts/find_ids_linked_only_to_roles.py) lists any
that a build still loses.

### UMLS concepts apart from their role

A role's clique has at most one UMLS concept: the one whose MeSH main heading is the role's
descriptor. In UMLS 2026AA, 314 of chemical role's CUIs are linked to a descriptor only by an entry
term, which Babel never concords, so each is a clique of its own. Another 99 CUIs that MED-RT calls
a synonym of a role are in leftover UMLS, all but one.
[`scripts/count_unjoined_role_cuis.py`](./scripts/count_unjoined_role_cuis.py) lists both groups,
and [#1573](https://github.com/NCATSTranslator/Babel/issues/1573) is about joining them.

### Extra prefixes

Biolink registers only `CHEBI` for `ChemicalRole`, so MESH, UMLS and KEGG.COMPOUND are extra
prefixes (`config.yaml: chemical_role_extra_prefixes_by_biolink_class`;
[#1546](https://github.com/NCATSTranslator/Babel/issues/1546) asks Biolink for the first two): a
ChEBI role leads its clique, and a MeSH- or UMLS-only role clique is kept, led by its MeSH or UMLS
id.

## Reading `database_accession.tsv`

The file has six columns:

```text
id  compound_id  accession_number  type  status_id  source_id
9   3            C06147            MANUAL_X_REF     3   45
```

### What `source_id` means, and the one type where it differs

`source_id` names the database ChEBI recorded the value from. For `MANUAL_X_REF`, `CITATION` and
`REGISTRY_NUMBER` that database is also the identifier's **namespace** — `source.tsv`'s `prefix`
column gives it (`kegg.compound`, `pubmed`, `reaxys`). A PMID belongs to PubMed, a Reaxys registry
number to Reaxys, and Agricola citations look nothing like PubMed's (`IND20495852` vs `22183881`).

**`CAS` is the exception.** A CAS registry number is a shared identifier that dozens of databases
redistribute, so there `type` fixes the namespace and `source_id` records only *who supplied it*.
`498-15-7` appears under KEGG COMPOUND, ChemIDplus and NIST Chemistry WebBook — the same number,
three sources. 27% of CAS values are shared across sources, against 2 of 106,179 for `CITATION`.

So `source_id` on its own never identifies an accession *namespace*. Reading it as "the target
database" for a CAS row is the mistake that makes `17  7  498-15-7  CAS  1  45` — a CAS number ChEBI
sourced *from* KEGG COMPOUND — look like the KEGG accession `498-15-7`.

The audit script's "Does `source_id` name the identifier's namespace?" table regenerates that
evidence; read its caveat about bare-integer namespaces colliding by coincidence.

### The filter

A row is taken as a cross-reference only when **all three** of these hold:

- `type` is `MANUAL_X_REF`, so `accession_number` is the source database's own identifier. Dropping
  this condition would emit 10,615 CAS numbers as KEGG/PubChem CURIEs (10,476 under KEGG COMPOUND,
  139 under PubChem Compound).
- `source_id` resolves, via `source.tsv`, to a name in `CHEBI_DBX_SOURCE_NAMES` — today
  `KEGG COMPOUND` (45) and `PubChem Compound` (68). Resolving by *name* rather than pinning the
  numbers means a renumbering raises instead of silently emptying the ingest.
- `status_id` resolves, via `status.tsv`, to `CHECKED` or `OK`. ChEBI's third state is `SUBMITTED`
  — a depositor's claim that has not been reviewed. Concord rows feed `glom()` as equivalences, so
  an unreviewed one merges cliques on nobody's authority; 793 KEGG COMPOUND rows and 30 of the 55
  PubChem Compound rows are `SUBMITTED`, so excluding them costs little.
  [#957](https://github.com/NCATSTranslator/Babel/issues/957) tracks checking against ChEBI's own
  documentation whether `SUBMITTED` is in fact verified by some other route.

Ingesting the `CAS`-typed rows as `CAS:` cross-references in their own right is a separate question,
tracked in [#956](https://github.com/NCATSTranslator/Babel/issues/956) — they are excluded here
because they are not KEGG or PubChem accessions, not because CAS is unwanted.

Filtered that way the file yields **17,672 KEGG COMPOUND and 25 PubChem Compound** cross-references,
and every accession matches its expected shape (`C\d+`, and all-digits respectively). Rows whose
CHEBI already appears in the SDF are skipped, since the SDF is authoritative for those.

Note that `KEGG.COMPOUND` is not in `config.yaml`'s `chemical_ids` (it was dropped from UniChem in
[#834](https://github.com/NCATSTranslator/Babel/issues/834)), so these xrefs act as *bridges* rather
than adding compendium members: 1,058 KEGG accessions are shared by more than one ChEBI entry, which
lets `glom()` merge the 2,196 ChEBI entries involved. That merging is the point — it is also the
main risk of this ingest, and worth a `babel-clique-diff` if something downstream looks wrong.

Regenerate those counts with
[`scripts/audit_database_accession.py`](./scripts/audit_database_accession.py), which imports the
same `read_chebi_lookup_ids()`, `CHEBI_DBX_ACCESSION_TYPE` and `CHEBI_DBX_ACCEPTED_STATUSES` the
build matches on, so the audit cannot drift from the pipeline. Its output for the 2026-07-21 file is
committed as
[`dbx_audit_2026-07-21.md`](./dbx_audit_2026-07-21.md):

```bash
uv run python docs/sources/CHEBI/scripts/audit_database_accession.py \
    database_accession.tsv.gz source.tsv.gz status.tsv.gz
```

### History: this half read nothing at all until [#955](https://github.com/NCATSTranslator/Babel/pull/955)

The code originally expected columns `ID / COMPOUND_ID / SOURCE / TYPE / ACCESSION_NUMBER`, matching
column 3 against the literal strings `KEGG COMPOUND accession` and `Pubchem accession`. After ChEBI
reshaped the file, column 3 was `type` (only ever `MANUAL_X_REF`, `CITATION`, `CAS` or
`REGISTRY_NUMBER`), so neither branch could fire — and the accession was being read from column 4,
by then `status_id`. The branch matched **0 of 422,561 rows**.

This is the same silent-upstream-reshape failure as the SDF tag renames
([#951](https://github.com/NCATSTranslator/Babel/pull/951)), on the other input. Neither
`check_chebi_sdf_keys()` nor the `count_xrefs` guard could catch it, because the SDF supplies
~197,000 xrefs on its own — a reminder that a whole-output emptiness check does not protect an
individual input. `make_chebi_relations()` now counts this file's contribution separately from the
SDF's and raises if it is zero, which is what would have caught this the release it appeared.

## Deliberately ignored: PubChem substance xrefs

The SDF carries PubChem cross-references under two separate tags, and Babel reads only one of them:

| Tag | Entries in babel-1.18 | Ingested? |
| --- | --- | --- |
| `PubChem Compound Database Links` | 180,991 | yes, as `PUBCHEM.COMPOUND` |
| `PubChem Substance Database Links` | 191,573 | **no** |

This is a deliberate choice, not an oversight. A PubChem substance is a submitter-deposited record,
so it is a much weaker equivalence assertion than a PubChem compound — several substance records
routinely describe the same chemical, and what they assert is "some depositor submitted this" rather
than "this is the same chemical". Compound IDs are the normalized entries and are what we want for
clique building.

`PUBCHEM.SUBSTANCE` does exist as a prefix (`src/prefixes.py`), so ingesting these later is a small
change if we ever want them: read the substance tag in `make_chebi_relations()` the same way the
compound tag is read. Consider first whether substance-level equivalence is strong enough for
`glom()`, which treats every concord row as an equivalence.

Note that this is not a behaviour change from before the babel-1.18 tag renames. ChEBI previously
published both under a single `PubChem Database Links` tag holding `SID: nnn CID: nnn` pairs, and
the code that parsed it extracted only the CIDs. ChEBI now does that separation for us.

## SDF tag names

ChEBI renames the SDF's data-item tags between releases, and an unrecognized tag is silently
ignored rather than raising — which in `babel-1.18` emptied both the secondary-identifier and
PubChem ingests without failing the build. See
[`sdf_tags/README.md`](./sdf_tags/README.md) for what broke, the checks that now catch it, and how
to re-audit the tags against a fresh download.
