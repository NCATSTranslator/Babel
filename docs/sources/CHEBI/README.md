# CHEBI

ChEBI is ingested from two files pulled by `src/datahandlers/chebi.py`:

- `ChEBI_complete.sdf` — the structure file, read by `make_chebi_relations()` for secondary
  identifiers and KEGG COMPOUND / PubChem Compound cross-references. (Labels come from the OBO
  ontology via UberGraph, not from here; the SDF's `ChEBI NAME` tag is read only as a canary — see
  `CHEBI_SDF_KEYS`.)
- `database_accession.tsv` — the flat cross-reference table, covering the ChEBI entries that have no
  structure and so never appear in the SDF.
- `source.tsv` and `status.tsv` — the lookup tables that turn `database_accession.tsv`'s numeric
  `source_id` and `status_id` into a database name and a curation state.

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
