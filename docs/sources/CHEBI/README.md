# CHEBI

ChEBI is ingested from UberGraph and from these files pulled by `src/datahandlers/chebi.py`:

- `chebi_lite.obo.gz` — ChEBI's own ontology, which says which entries there are and which are
  chemicals or roles; see
  [Which entries Babel takes](#which-entries-babel-takes-and-from-which-release).
- `ChEBI_complete.sdf` — the structure file, read by `make_chebi_relations()` for KEGG COMPOUND /
  PubChem Compound cross-references, and for the InChIKeys that show which polymers are
  [drawn as another substance](#polymers-drawn-as-another-substance-get-no-inchikey-or-pubchem-link).
  (Labels don't come from here; the SDF's `ChEBI NAME` and `SECONDARY_ID` tags are read only as
  canaries — see `CHEBI_SDF_KEYS`.)
- `secondary_ids.tsv` — every entry's secondary (obsoleted) identifiers; see
  [Secondary identifiers](#secondary-identifiers).
- `compounds.tsv` — every entry ChEBI publishes, read to tell which of `secondary_ids.tsv`'s
  replacements still exist, to name entries that UberGraph has no label for, and to check the
  ontology's release.
- `database_accession.tsv` — the flat cross-reference table, covering the ChEBI entries that have no
  structure and so never appear in the SDF.
- `source.tsv` and `status.tsv` — the lookup tables that turn `database_accession.tsv`'s numeric
  `source_id` and `status_id` into a database name and a curation state.

Labels and synonyms come from UberGraph.

## Which entries Babel takes, and from which release

Both `ids/CHEBI` files, chemicals' and chemical role's, are written from `chebi_lite.obo.gz`: every
entry under [`CHEBI:24431`](http://purl.obolibrary.org/obo/CHEBI_24431) "chemical entity" or
[`CHEBI:50906`](http://purl.obolibrary.org/obo/CHEBI_50906) "role". They used to come from
UberGraph, whose copy of ChEBI can be older than the other files here
([#1557](https://github.com/NCATSTranslator/Babel/issues/1557)). A chemical it lacked had no ids
row, and a role it lacked wasn't recognized as one, so a cross-reference could put it in a chemical
clique. Keep the two ids files on the same source: a term ChEBI has reclassified could otherwise be
in both, or in neither.

UberGraph still supplies the labels and synonyms. For an entry it has no label for,
`read_missing_chebi_labels()` takes the name from `compounds.tsv`, and `write_compendium()` writes
it both as the label and among the names Name Resolver searches. Such an entry has no other
synonyms, and no information content, until UberGraph catches up. On 2026-12-30
UberGraph lacked 433 entries, all chemicals, and had no label for 427 of them. To count the entries
it lacks again:

```bash
uv run python docs/sources/CHEBI/scripts/compare_ubergraph_ids.py \
    babel_downloads/CHEBI/chebi_lite.obo.gz
```

An entry's Biolink type comes only from its place in the ontology: racemate, peptide, mixture, or
else `biolink:ChemicalEntity`. `chebi_lite.obo.gz` has no structures.
[#1086](https://github.com/NCATSTranslator/Babel/issues/1086) is to type the rest by the SMILES in
the SDF.

### Checking that the files are one release

ChEBI replaces its files over a few hours on release day, and only the ontology says which release
it is. So `check_chebi_release()` compares what the files list, and `rule get_chebi` fails, and
downloads them again, if they disagree:

- The ontology's entries are exactly those in `compounds.tsv`, and its `alt_id`s exactly the pairs
  in `secondary_ids.tsv`. The ontology also has 288 entries that ChEBI has withdrawn, which have no
  name; those are not counted as entries.
- No entry is also a secondary ID. One that was would be in two cliques, as
  [Retired IDs that other sources still use](#retired-ids-that-other-sources-still-use) explains.
- Every entry in the SDF is in the ontology. This is weaker, because nothing says which entries
  should be in the SDF: an SDF one release older passes unless ChEBI has withdrawn an entry since.

The first two hold exactly in each of releases 254 to 258. If a new release fails the check however
often it is downloaded, see whether ChEBI has changed what it publishes, and compare it with
archived releases:

```bash
uv run python docs/sources/CHEBI/scripts/check_archived_releases.py 254 255 256 257
```

`babel_downloads/CHEBI/metadata.yaml` records the release (`chebi/258`), and each chemical
compendium's metadata includes it.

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
Incretins), which stay in Protein apart from their descriptors. Chemicals leaves out every CUI whose
MeSH atoms are all on role descriptors, RxNorm ingredients included: "Estrogens" and "Vitamin B
Complex" are roles, and `RXCUI:4100` and `RXCUI:11251` stay in chemicals without them. Chemical role
owns its ChEBI, MeSH and UMLS ids outright (`umls.ids_owned_outright()`), so chemicals' clique build
skips every concord pair naming one, and `chemicals.check_no_ids_owned_elsewhere()` fails the build
if an ids file or the UniChem partial lists one. It owns its roles' ChEBI secondary IDs the same way
(`chemical_role.write_secondary_chebi_ids()`), since `rule chemical_role_compendia` writes each one
after its role. Gene and process don't apply ownership, so `umls.write_mesh_ownership()` fails the
build if either selects a CUI chemical role owns; none does in UMLS 2026AA
(`scripts/count_role_cuis_in_gene_process.py`). Skipping concord pairs is all that keeps a role out
of another pipeline's cliques, so the DuckDB check `chemical_role_curies_in_one_compendium`
(`src/reports/duckdb_checks/`) fails the build if a role CURIE turns up in any other compendium.

Wikidata is the only source that joins a MeSH role to its ChEBI role, and anyone can edit it. A link
it loses can be put back in `input_data/manual_concords/chemical_role.txt`
([how](../../../input_data/manual_concords/README.md#chemical_roletxt)), as for "non-steroidal
anti-inflammatory drug", [`CHEBI:35475`](http://purl.obolibrary.org/obo/CHEBI_35475).

### Identifiers whose only link is to a role

Skipping those pairs would also lose any identifier that is in no ids file and is cross-referenced
only to a role, so chemical role keeps such pairs itself. There were twelve in the 2026jul22 build:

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
  [`CHEBI:50733`](http://purl.obolibrary.org/obo/CHEBI_50733) "nutraceutical".
  `chemical_role.MESH_ROLES_OUTSIDE_D27` lists them.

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
[#1546](https://github.com/NCATSTranslator/Babel/issues/1546) asks Biolink for the first two, and
[#1585](https://github.com/NCATSTranslator/Babel/issues/1585) is about the third): a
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

## Secondary identifiers

ChEBI publishes each entry's secondary identifiers in two places: the SDF's `SECONDARY_ID` tag and
the `secondary_ids.tsv` flat file (`compound_id`, `secondary_id`, both bare numbers). Babel reads
the flat file, which `make_chebi_relations()` turns into `hasAlternativeId` properties that
`write_compendium()` adds to the clique after their primary CURIE.

The SDF holds only entries with a structure, so reading it lost every secondary ID of a
structureless entry: [`CHEBI:21241`](http://purl.obolibrary.org/obo/CHEBI_21241), a secondary ID of
[`CHEBI:176783`](http://purl.obolibrary.org/obo/CHEBI_176783) "vitamin C", is the reported case
([#621](https://github.com/NCATSTranslator/Babel/issues/621)). In the December 2026 release the two
files agree on every entry the SDF lists, and the flat file adds 2,401 secondary IDs on 1,185
entries the SDF leaves out, 840 of them chemical entities and 57 of them roles
([`secondary_ids_2026-12-20.md`](./secondary_ids_2026-12-20.md)). Re-run the comparison against a
new release with:

```bash
uv run python docs/sources/CHEBI/scripts/compare_secondary_ids.py \
    babel_downloads/CHEBI/ChEBI_complete.sdf babel_downloads/CHEBI/secondary_ids.tsv \
    babel_downloads/CHEBI/compounds.tsv relation.tsv.gz relation_type.tsv.gz
```

The last two are in <https://ftp.ebi.ac.uk/pub/databases/chebi/flat_files/>; the pipeline does
not download them.

### Retired IDs that other sources still use

`write_compendium()` adds a secondary ID to its replacement's clique after `glom()`, without
checking whether the ID is already in another clique. So if a source that lags behind ChEBI gives
`glom()` a retired ID, that ID ends up in two cliques
([#1125](https://github.com/NCATSTranslator/Babel/issues/1125)). The functions that write such
sources' concords (Wikidata, DrugCentral and UniChem) therefore look every ChEBI ID up in
`secondary_ids.tsv` (`read_chebi_replacements()`). The `ids/CHEBI` files need no such step, since
`check_chebi_release()` fails the download if the ontology still has a retired ID.

The concords go through `redirect_retired_chebi_ids()`, which redirects a row to the replacement,
unless the same source already has a row for the replacement. Then the retired ID's row is dropped.
A Wikidata or DrugCentral row listed in `input_data/chemical_badxrefs.txt` doesn't count, because
the build skips it: dropping the retired ID's row as well would leave neither. Chemical role reads
Wikidata for itself, and counts only rows that join two roles.

Redirecting keeps links that would otherwise be lost: Wikidata gives
[`MESH:D003912`](https://id.nlm.nih.gov/mesh/D003912.html) "Dextrins" only the retired
`CHEBI:23652`, now [`CHEBI:28675`](http://purl.obolibrary.org/obo/CHEBI_28675) "dextrin". The
exception is there because a second row for the replacement does harm:

- In Wikidata's and DrugCentral's concords, `remove_overused_xrefs()` drops every row for a ChEBI ID
  that has more than one, so the redirected row would take the correct one with it.
- In UniChem's, the retired ID's structure is often one ChEBI has since corrected. All 15 such rows
  in 2026jul22 are dropped, and 11 of them give a different InChIKey from the replacement's own row.
  For the same reason, if UniChem has no row for the replacement but gives the IDs it replaced
  different InChIKeys, all of their rows are dropped (`redirect_retired_unichem_rows()`).

**A replacement that is newer than UberGraph's copy of ChEBI has no information content there.**
`write_compendium()` then takes the lowest of its retired IDs', if nothing else in the clique has
one. It is only a fallback because UberGraph gives every ID it knows to be retired an information
content of 100, the maximum: all 19,428 of them in November 2026. An ID that UberGraph still has as
a current entry keeps its real value, so the lowest is the one to use. No published replacement in
the December 2026 release needs this. To count both again:

```bash
uv run python docs/sources/CHEBI/scripts/count_retired_ic.py \
    babel_downloads/icRDF.tsv babel_downloads/CHEBI/secondary_ids.tsv \
    babel_downloads/CHEBI/compounds.tsv
```

**A pair in `input_data/chemical_badxrefs.txt` still applies after ChEBI retires its ID.** The
concords name the replacement, so `build_untyped_compendia()` skips each listed pair under the
replacement as well as under the ID it lists, and the file needs no edit when ChEBI merges an entry.
The untyped compendium's metadata lists such pairs as `bad_xref_pairs_redirected`.

**A retired ID whose replacement ChEBI no longer publishes is left as it is.** `secondary_ids.tsv`
has 288 replacements that are not in `compounds.tsv`, such as `CHEBI:16203`, which replaced the
`CHEBI:3324` that Wikidata gives [`MESH:D002147`](https://id.nlm.nih.gov/mesh/D002147.html)
"Calmodulin". Such an ID has no label, and redirecting to it could make it the clique's leader. The
retired ID can lead a clique too, so a concord row that names one is worth checking by hand: that
one, the only one in 2026jul22, is in `input_data/chemical_badxrefs.txt`, since calmodulin is a
protein.

Replayed over 2026jul22 with the December 2026 `secondary_ids.tsv`, this takes the retired IDs in
two cliques from 14 to none ([`retired_ids_2026jul22.md`](./retired_ids_2026jul22.md)). To repeat it
for another build:

```bash
uv run python docs/sources/CHEBI/scripts/replay_retired_ids.py \
    <build>/duckdb babel_downloads/CHEBI/secondary_ids.tsv babel_downloads/CHEBI/compounds.tsv
```

A new source of ChEBI IDs needs the same treatment. The build check `chebi_ids_in_one_clique`
([`docs/DuckDBChecks.md`](../../DuckDBChecks.md)) fails the build if a retired ID gets through.

### Reproducing the December 2026 reports

The December 2026 counts on this page, and the reports it links to that name that month's ChEBI
files, come from the release whose files ChEBI dated 2026-12-17. The pipeline downloads whichever
release is current. ChEBI moves each earlier one, with its `flat_files/` and `SDF/`, to
<https://ftp.ebi.ac.uk/pub/databases/chebi/archive/>, under a release number (`relNNN`), so look
there for the folder whose files have that date. Unlike ChEBI's files, UberGraph's `icRDF.tsv` has
no archive that we know of, so `count_retired_ic.py` can only be run on a current copy, and its
counts may differ a little.

## Polymers drawn as another substance get no InChIKey or PubChem link

ChEBI draws a polymer as its repeat unit inside a polymer Sgroup in the molfile: a structural repeat
unit (`SRU`), a copolymer (`COP`) or a monomer (`MON`), with a formula such as `(O3P)n.HO`. InChI
ignores Sgroups, so the SDF's `INCHI` and `INCHIKEY` for such a record describe the repeat unit
alone, and so does its `PubChem Compound Database Links` value. CHEBI:16838 "polyphosphate"
carries hydrogenphosphate's InChIKey and CID; CHEBI:15693 "aldose" carries glyceraldehyde's.
UniChem takes the same InChIKey from ChEBI. Used as equivalences, these put the polymer in its
monomer's clique, where it often led and named it: in 2026jul22 glyceraldehyde was "aldose" and
N-acetyl-beta-D-glucosamine "Chitin"
([#1394](https://github.com/NCATSTranslator/Babel/issues/1394)).

So `find_unit_structure_chebis()` in `src/createcompendia/chemicals.py` finds the polymers whose
repeat unit is a substance of its own: those whose InChIKey a non-polymer ChEBI record has too, not
counting the last letter, and a short reviewed list,
`CHEBI_POLYMERS_WITH_ANOTHER_SOURCES_STRUCTURE`, whose molecule only another source has.
`make_chebi_relations()` skips their PubChem Compound links, keeps their curated KEGG COMPOUND
links, and lists them in `chemicals/partials/chebi_unit_structures.tsv`, which
`write_unichem_concords()` reads to leave their rows out of `UNICHEM_CHEBI`. Finding no polymer, or
none that shares an InChIKey, fails the build, since either means the SDF is no longer being read
correctly.

The last letter of an InChIKey is its protonation. ChEBI often has a polymer as both acid and anion
but its unit only as the acid, and the ChemicalParent conflation groups cliques whose InChIKeys
differ only there, so an anion that kept its structure would be grouped with the molecule. For the
same reason, list a polymer's acid and anion together.

The other polymer records keep their structure, because it leads to the right records:

- **PubChem and others have the polymer as ChEBI draws it.** CHEBI:82570 "Styrene-butadiene
  copolymer" reaches MeSH's "styrene-butadiene rubber" through PubChem's CID for the copolymer.
- **Some are not polymers.** ChEBI also brackets the counter-ions or water of a drug salt when their
  number isn't specified: CHEBI:7935 "paromomycin sulfate" is `(H2O4S)n.C23H45N5O14`, and its
  InChIKey joins it to UNII's, ChEMBL's and PubChem's paromomycin sulfate.
- **Other sources can give the polymer the same structure.** PubChem's and DrugBank's own dermatan
  sulfate records (CID 32756, DB15880) have the InChIKey of one disaccharide. Leaving out the links
  of CHEBI:58465 "dermatan sulfate polyanion" would only cut it off from them, so it is in
  `CHEBI_POLYMERS_KEEPING_A_SHARED_STRUCTURE`, and dermatan sulfate's clique keeps the
  disaccharide's InChIKey ([#1604](https://github.com/NCATSTranslator/Babel/issues/1604)).

Losing its InChIKey also takes away a polymer's protection: `glom()` never puts two InChIKeys in one
clique, so a record without one goes wherever its remaining links lead. That is why CHEBI:16374
"menaquinone" is not on the list, and why a polymer's rows in `input_data/chemical_badxrefs.txt`
need another look when it gains or loses its structure: rows there keep dimethicone out of
simethicone's clique, and streptothricin, a class, out of one streptothricin's. The script below
lists the cliques that join, and the polymers whose clique still has an InChIKey.

[`scripts/polymer_inchikeys.py`](./scripts/polymer_inchikeys.py) measures all this in a build's
DuckDB export, by running the pipeline's clique-building functions over the affected concord edges
with and without the change. Its output for 2026jul22, from the ChEBI SDF downloaded 2026-12-24, is
[`polymer-inchikeys-2026jul22.md`](./polymer-inchikeys-2026jul22.md): all 123 ChEBI records that
shared a clique with one of these polymers separate from it. The polymers that keep their structure,
with what each was merged with, are in
[`polymer-structures-kept-2026jul22.tsv`](./polymer-structures-kept-2026jul22.tsv).

The script doesn't need running for each release. Every build works out the polymers that share a
non-polymer record's InChIKey afresh, and [DuckDB checks](../../DuckDBChecks.md) read the finished
cliques:

- `chebi_polymers_merged_with_chebi_compounds` fails the build if the merges come back.
- `chebi_polymers_merged_with_other_sources_molecules` reports the polymers the rule can't find by
  itself, which are the candidates for the reviewed list. Nothing fails on it, so compare it with
  the last release's.

Both recognise a polymer by its name, so they miss one named "aldose" or "chitin". Run the script
again when you change the rule or the list, when someone reports a polymer in the wrong clique, or
when the number of records in `chebi_unit_structures.tsv` (176 for the 2026-12-24 SDF) moves a long
way. Its comparison with and without the change needs a build made before the change, such as
2026jul22: a later build's concords already lack the edges it leaves out, so the two runs come out
the same. On a later build, read two things instead: "Monomers in a clique with a polymer", which
should be 0, and the `--kept-output` file, whose new rows are candidates for the list.

## SDF tag names

ChEBI renames the SDF's data-item tags between releases, and an unrecognized tag is silently
ignored rather than raising — which in `babel-1.18` emptied both the secondary-identifier and
PubChem ingests without failing the build. See
[`sdf_tags/README.md`](./sdf_tags/README.md) for what broke, the checks that now catch it, and how
to re-audit the tags against a fresh download.
