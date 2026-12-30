# MeSH ingestion and tree partitioning

This document describes how Babel ingests Medical Subject Headings (MeSH) data: how MeSH's
hierarchy is split across Babel's compendia, how Supplementary Concept Records are typed, and
which parts of MeSH we deliberately do not incorporate.

The MeSH data handler is the `src/datahandlers/mesh/` package. Which MeSH trees each compendium
takes is declared once, in `src/datahandlers/mesh/tree_numbers.py`, and each compendium's
`write_mesh_ids()` (in `src/createcompendia/`) just calls `mesh.write_pipeline_ids()` with its
pipeline name, which looks up that section's arguments and passes them to `mesh.write_ids()`.

## Source data

The MeSH release is pinned by `mesh_year` in `config.yaml`, next to `umls_version`. Keep the two in
step: UMLS 20XXAA carries MeSH 20XX codes, so an older MeSH dump leaves UMLS MSH codes (mostly new
Supplementary Concept Records) with no MeSH record. Each build writes
`babel_outputs/reports/umls_mesh_skew.json`, which counts the MSH codes in UMLS's `MRCONSO.RRF`
(column 14 of the `SAB=MSH` rows that `check_mrconso_line()` keeps, as the rest of the build does)
that have no `rdfs:label` in `mesh.nt`, read from `babel_downloads/MESH/labels`. The MeSH year it
reports comes from `rdf_source.json`, the record of the dump actually downloaded, not from
`config.yaml`, so a `mesh.nt` kept from another year is reported as that year. With UMLS 2026AA and
MeSH 2026 the only missing codes are the 22 `U` "(MeSH Category)" headings that UMLS adds itself;
MeSH 2025 misses 829 more and MeSH 2024 1,856 ([`umls-mesh-skew/`](umls-mesh-skew/README.md) has
the table and the script that measures it).

That count, leaving out the `U` headings, **fails the build** when it exceeds
`umls_mesh_skew_max_missing_codes` in `config.yaml` (100). `rule check_umls_mesh_skew` does it,
and `rule umls_mesh_ownership` waits for it, so the five MeSH-owning pipelines stop before they
build compendia on a MeSH dump that is behind UMLS; only their cheap `ids/MESH` rules run first.
The JSON report survives the failure, to say what is missing. The fix is almost always to move
`mesh_year` to the MeSH year the UMLS release was built from. Raise the limit only for a build
that has to run on a skewed MeSH, and record why under `build.workarounds`. The report is also
archived with each release, and `releases/scripts/draft_release_notes.py` prints its count beside
the version bumps.

Two downloads come from <https://nlmpubs.nlm.nih.gov/projects/mesh/>, the HTTPS site NLM's
[MeSH download page](https://www.nlm.nih.gov/databases/download/mesh.html) links to, both for the
configured year. To see whether NLM has published a newer year, open
<https://nlmpubs.nlm.nih.gov/projects/mesh/rdf/> in a browser. Babel used
`ftp://ftp.nlm.nih.gov/online/mesh/` until 2026; it serves the same files under the same paths (the
SHA-1s match), but HTTPS is the route NLM documents and has been the more reliable of the two. NLM
answers a missing file with a redirect to an HTML error page that returns 200, not a 404, so
`_open_mesh_url()` raises `MeshFileMissing` for any response not served from the URL asked for,
including an HTTP error from the error page itself. It checks the request that downloads the file,
so an error page is never saved in its place. A check that a file exists without downloading it
(choosing the XML directory, telling a missing dump from a missing `.sha1`) is a HEAD request, which
NLM redirects the same way. Every request times out after `HTTP_TIMEOUT_SECS`
(`src/utils/download.py`) seconds, so a stalled one fails and Snakemake retries it.

- **RDF**: `rdf/{mesh_year}/mesh{mesh_year}.nt.gz`, checked against NLM's `.sha1` and
  decompressed to `babel_downloads/MESH/mesh.nt` (a few GB) by `fetch_mesh_nt()`, which hashes the
  file as it downloads. `mesh.nt` is written under a `.part` name and renamed only once it is
  complete, so an interrupted run never leaves a truncated dump for the next one to reuse.
  `babel_downloads/MESH/rdf_source.json` records the dump's URL, SHA-1 and year.
  `umls-mesh-skew/scripts/measure_skew.py` downloads through `fetch_mesh_nt()` too. The
  per-year directory also has `mesh{mesh_year}-dups.nt`, which is the same data before
  deduplication, so we don't download it. Do not use the top-level `rdf/mesh.nt.gz`: NLM stopped
  updating it after MeSH 2024. NLM sends the `.gz` with `Content-Encoding: x-gzip`, so a client
  that honours that header saves it decompressed and the SHA-1 check fails; urllib leaves the body
  alone. Every download is also checked against the `Content-Length` NLM sends.
- **XML**: `desc{mesh_year}.gz` and `supp{mesh_year}.gz`, saved as
  `babel_downloads/MESH/desc.xml.gz` and `supp.xml.gz`. These are used only for registry numbers
  (see below). The current year is in `MESH_FILES/xmlmesh/`; once a year is superseded its final
  files are archived in `{mesh_year}/xmlmesh/`. `fetch_mesh_xml_dir()`
  prefers the archive whenever it exists, because archived files no longer change. NLM publishes
  no checksums for the XML, so `babel_downloads/MESH/xml_sources.json` records each file's URL,
  SHA-1, size and NLM timestamp for the registry concords' metadata: that is how to tell whether
  two builds of the current year used the same XML. At NLM's year rollover the current directory
  can move on to the next year before the old one is archived. A year in neither place fails
  `get_mesh_xml` with an error saying so; retry once the archive appears.

If NLM has not published the configured year, both downloads fail. Neither falls back to another
year. `tests/datahandlers/test_mesh.py::test_configured_mesh_year_is_published` (a `network`
test) checks this ahead of a build.

`get_mesh` takes `mesh_year` as a param, so changing the year reruns it, but only for a `mesh.nt`
Snakemake recorded with that param. A `babel_downloads/MESH/mesh.nt` downloaded before `mesh_year`
existed (the stale top-level dump) has no such record. It is still replaced, because it has no
`rdf_source.json` beside it, and Snakemake reruns a rule when any of its outputs is missing. Never
create that file by hand to skip the download. To replace a dump that does have one, use
`--forcerun=get_mesh`, which also rebuilds every pipeline's `ids/MESH`.

### Per-year RDF IRIs are normalized

The per-year dumps name records with the year in the IRI
(`<http://id.nlm.nih.gov/mesh/2026/D002839>`), while the old top-level dump and everything in
`src/datahandlers/mesh/` use the unversioned form (`<http://id.nlm.nih.gov/mesh/D002839>`).
`normalize_mesh_nt()` rewrites `<http://id.nlm.nih.gov/mesh/{mesh_year}/` to
`<http://id.nlm.nih.gov/mesh/` during decompression (the `vocab#` namespace is unversioned and left
alone). It raises if the dump has no IRIs with that prefix, which would mean the dump is for some
other year or NLM changed its IRI scheme.

### Registry numbers come from the XML

Registry numbers (CAS numbers, UNIIs, EC numbers and NCBI Taxon IDs written as `txid...`) feed
the chemical `mesh_cas` / `mesh_unii` concords and the taxon `NCBI_MESH` concord. NLM's per-year
RDF dumps dropped `meshv:registryNumber` starting with MeSH 2025: `mesh2024.nt` has about 384,000
of these triples, while `mesh2025.nt` and `mesh2026.nt` have none. So `pull_mesh_registry()` reads
the `RegistryNumber`s of each record's preferred concept (`PreferredConceptYN="Y"`) from the XML,
skipping MeSH's `0` placeholder and ignoring `RelatedRegistryNumber`. This gives the same pairs the
old RDF query gave. Against MeSH 2024 RDF, MeSH 2026 XML shares 158,927 pairs. Of the 2,327
pairs that only the 2024 RDF has, all but 11 are on records NLM has since deleted.
`pull_mesh_registry()` raises if it finds no registry numbers at all.

The current year's XML can be updated after the RDF dump is published, so it can carry records the
dump does not: on 2026-10-21, 100 new SCRs (`C000731751` onward) had registry numbers but no record
in `mesh2026.nt`. `pull_mesh_registry()` keeps registry numbers only for records with a label in
`babel_downloads/MESH/labels`, and logs how many it skipped. Otherwise a MeSH ID with no label
anywhere in the build could become a taxon identifier, since taxon claims every record with an NCBI
Taxon registry number (below). Registry numbers of records
already in the dump can still change from one day's XML to the next, so two downloads of the same
`mesh_year` are not guaranteed to give identical concords until the year is archived. Compare the
SHA-1s in each build's `xml_sources.json` (also in the concords' `metadata-*.yaml`) to tell.

Rule `get_mesh_registry` parses the XML once and writes `babel_downloads/MESH/registry.tsv`
(`MESH:ID<tab>registry number`), which every MeSH-owning pipeline's `ids/MESH` rule, rule
`umls_mesh_ownership` and the chemical and taxon concord rules read. It first checks that
`rdf_source.json` and `xml_sources.json` are for the same MeSH year and fails if they are not
(`read_mesh_downloads()`), since the XML is filtered against the dump's labels; a `mesh.nt` kept
from another year, or `--rerun-triggers mtime`, would otherwise give `ids/MESH` files built from a
mixed-year registry that Snakemake then takes for up to date.

### A record with an NCBI Taxon registry number is taxon's

NLM gives a record a `txid...` registry number only when it names an organism, and a handful of
virus SCRs carry one while being classed `SCR_Chemical`: 8 in MeSH 2026, e.g.
[`MESH:C000626778`](https://meshb.nlm.nih.gov/record/ui?ui=C000626778) "maize chlorotic mottle
virus" (`NCBITaxon:12138`). The registry number is the more specific statement, so taxon owns
every record that has one, whatever its record class or tree, and each virus is one OrganismTaxon
clique of its MeSH ID, CUI and NCBITaxon
([#1240](https://github.com/NCATSTranslator/Babel/issues/1240)). That is decided in two places,
both through `mesh.read_mesh_ids_with_ncbitaxon()`:

- `mesh.write_ids()`, which all five MeSH-owning pipelines' `write_mesh_ids()` go through, adds
  these records to taxon's `ids/MESH` and leaves them out of the other four, whichever tree or
  record class selected them. A MeSH release that gives a `txid` to a record in, say, a protein
  tree moves it to taxon without anyone editing that pipeline.
- Rule `umls_mesh_ownership` gives their CUIs to taxon (they follow their MeSH record as any CUI
  does), and also writes a row for each MeSH record itself, owned by taxon
  (`umls.mesh_records_owned_by_taxon()`). Leaving a record out of an `ids/MESH` does not keep it out
  of that pipeline's compendium, because a concord alone can put a CURIE there: chemicals'
  `PUBCHEM_MESH` matches MeSH labels without reading `chemicals/ids/MESH`. With the row, every
  other pipeline's compendium build skips a concord pair that names the record, as it does for a
  CUI another pipeline owns. The rule also fails if any `ids/MESH` disagrees, before any compendium
  is built.

The taxon `NCBI_MESH` concord is therefore not filtered by `taxon/ids/MESH`: the two agree.
`tests/pipeline/test_mesh.py` asserts the `ids/MESH` split over a real MeSH download.

Compared with the 2024 dump, `mesh2026.nt` also lacks `meshv:active`, `dateEstablished`,
`dateRevised`, `lastActiveYear` and `sortVersion`, and adds `dateIntroduced` and `lastUpdated`
(MeSH 2026 changed its record-level dates; see `readme.txt` in the year directory). Babel uses
none of these.

### RDF vocabulary

`mesh.nt` uses the MeSH RDF vocabulary (`meshv:`, `<http://id.nlm.nih.gov/mesh/vocab#>`), and
these predicates matter most for ingestion:

- `meshv:treeNumber` — a descriptor's position(s) in the MeSH tree (e.g. `D02.455...`). A
  descriptor can sit in multiple trees.
- `meshv:mappedTo` / `meshv:preferredMappedTo` — link a Supplementary Concept Record (SCR) to the
  main-heading descriptor(s) it is filed under. SCRs do **not** have tree numbers of their own.
- `rdf:type` — for SCRs, this is the SCR class (see below).
- `rdfs:label` — the human-readable name.

If `babel_downloads/MESH/mesh.nt` is present locally, it is directly greppable for ad hoc lookups
(a CURIE's `rdf:type`, `treeNumber`, `mappedTo`, `#label`) without running the pipeline — much
faster than re-deriving from the handler for one-off questions. For example, to inspect a single
record:

```bash
grep -E "mesh/C038967>" babel_downloads/MESH/mesh.nt \
  | grep -E "#type|mappedTo|#label|treeNumber"
```

## How MeSH is split across compendia

MeSH is one of several vocabularies more than one pipeline claims; the patterns they share are in
[`CrossPipelineVocabularies.md`](../CrossPipelineVocabularies.md).

MeSH is partitioned by tree number. `src/datahandlers/mesh/tree_numbers.py` has one section per
pipeline listing the trees it owns, the Biolink type each gets and why; `pipeline_spec()` turns a
section into the `meshmap` (tree → Biolink type) that `mesh.write_ids()` expands to every
descriptor under each tree. The current routing:

- **A01–A20 Anatomy** → anatomy (`ANATOMICAL_ENTITY`; `A11` Cells → `CELL`,
  `A11.284` → `CELLULAR_COMPONENT`).
- **B01–B05 Organisms** → taxon (`ORGANISM_TAXON`), plus every record with an NCBI Taxon registry
  number (see above).
- **C Diseases** (C01, C04–C12, C14–C22, C24–C26) → disease (`DISEASE`); **C23** →
  `PHENOTYPIC_FEATURE`. Note C02 (Virus Diseases) and C03 (Parasitic Diseases) are intentionally
  absent pending verification of MONDO/HPO cross-references. C13 isn't claimed either: no descriptor
  in MeSH 2026 has a C13 tree number, and its former descriptors (such as "Pregnancy Complications")
  now sit in trees disease does claim. C13 is listed in `UNCLAIMED_EMPTY_TREES`, so the pipeline
  test fails if NLM files descriptors under it again, rather than letting them drop out of every
  compendium.
- **D01–D26 Chemicals & Drugs** → chemical (`CHEMICAL_ENTITY`, with mixture and polypeptide
  overrides); protein subtrees (`D05.500`, `D05.875`, `D08.244`, `D08.622`, `D08.811`, `D12.776`)
  are split off to protein (`PROTEIN`).

When the same descriptor appears in multiple trees with conflicting types, `mesh.write_ids()`
resolves the conflict using the `order` argument (an explicit type priority list) and an
`EXCLUDE` sentinel.

### A tree inside another pipeline's tree is ceded automatically

Chemicals owns the whole D01–D26 range, and protein owns six subtrees inside it. Only protein's
section lists those subtrees. `tree_numbers.ceded_trees()` finds every tree one pipeline owns inside
another's, and `pipeline_spec()` marks each one `EXCLUDE` for the outer pipeline and, for chemicals,
also leaves out the SCRs mapped to it (`scr_exclude_trees`). Protein takes only the SCRs mapped to
its own trees (`scr_include_trees`). So moving a D subtree between chemicals and protein is a
one-line change to protein's section, and the two can't drift
([#735](https://github.com/NCATSTranslator/Babel/issues/735)). `validate_partition()` rejects the
two layouts this can't resolve: the same tree in two sections, and a pipeline owning a tree inside a
tree it cedes (three levels of nesting, such as chemicals claiming `D12.776.100` inside protein's
`D12.776`), whose terms would be excluded from both.

To change the split:

- Edit the pipeline's section in `tree_numbers.py`, with a comment saying why. A tree listed again
  after a range overrides the range's type for that subtree but keeps its position: `write_ids()`
  writes terms in the order the trees first reach them, and ids-file order matters to `glom()`.
- Set `expect_terms=False` on a tree that is empty in MeSH today. Every other tree must hold at
  least one term, which `tests/pipeline/test_mesh.py` checks over the real download, so a branch NLM
  renames or empties fails the test rather than shrinking an `ids/MESH`.
- A tree you leave unclaimed because it is empty goes in `UNCLAIMED_EMPTY_TREES`, which the same
  test checks is still empty. A tree left out for a reason that holds whatever it contains (C02,
  C03, D27) doesn't.
- Update the literal expectations in `tests/datahandlers/test_mesh_tree_numbers.py`.

### UMLS CUIs follow the descriptor's pipeline

Where a pipeline's MeSH ids and its UMLS semantic-type selection disagree about a concept, the MeSH
placement wins: a CUI is claimed by the pipeline whose `ids/MESH` lists the CUI's descriptor, and
dropped from any other. So a change to a D-tree assignment here also moves the CUIs of the
descriptors it moves. See [`UMLS/CuiFollowsMesh.md`](../UMLS/CuiFollowsMesh.md).

## Supplementary Concept Records (SCRs)

SCRs are the `MESH:C…` records (as opposed to `MESH:D…` main-heading descriptors). They have **no
tree numbers of their own**. Instead they are:

1. Typed by their RDF class — one of `meshv:SCR_Chemical`, `meshv:SCR_Organism`,
   `meshv:SCR_Disease`, `meshv:SCR_Protocol`, `meshv:SCR_Population`, `meshv:SCR_Anatomy`.
2. Filed under one or more main-heading descriptors via `meshv:mappedTo` /
   `meshv:preferredMappedTo`.

`mesh.write_ids()` ingests SCRs through its `extra_vocab` argument (`{SCR_class: biolink_type}`)
and routes them by gating their mapped descriptors against a tree list:

- `scr_include_trees` — keep only SCRs whose mapped descriptors fall under these trees.
- `scr_exclude_trees` — drop SCRs whose mapped descriptors fall under these trees.

The two options are mutually exclusive. `get_scr_terms_mapped_to_trees()` does the
descriptor → tree lookup.

One mapped descriptor in protein's trees is enough to send a record to protein, which is wrong for
an RNA or DNA that MeSH also maps to a protein:
[`MESH:C115990`](https://meshb.nlm.nih.gov/record/ui?ui=C115990) "7SL RNA" is mapped to both "Signal
Recognition Particle" and "RNA, Small Cytoplasmic"
([#567](https://github.com/NCATSTranslator/Babel/issues/567)). In MeSH 2026, 61 `SCR_Chemical`
records are mapped to both a protein tree and D13.444 Nucleic Acids. The 41 that are nucleic
acids, mostly ribozymes and DNAzymes, are listed in `tree_numbers.NUCLEIC_ACID_SCRS`, which sends
them to chemicals. The other 20 are proteins, peptides, complexes or mixtures and stay with protein.
`tests/pipeline/test_mesh.py` fails when a new MeSH release adds a record nobody has judged. The
list goes away with [#1497](https://github.com/NCATSTranslator/Babel/issues/1497).

Because SCRs are typed by class and not by tree, **a "MeSH X is missing" bug is frequently an
unconsumed SCR class rather than a typing error** — the record is dropped before any type is
assigned.

### SCR class coverage (as of 2026 dump)

The approximate record counts and current handling. "Not in `ids/MESH`" does not always mean a
record is missing from Babel: a concord can still bring it into a compendium, as it does for
almost all `SCR_Disease` records (measured in
[#1249](https://github.com/NCATSTranslator/Babel/issues/1249)).

- **`SCR_Chemical`** (~250,000) — consumed by chemical and protein (split via
  `scr_include_trees` / `scr_exclude_trees` on the protein D subtrees).
- **`SCR_Organism`** (~66,000) — consumed by taxon.
- **`SCR_Disease`** (~6,500) — **not in `ids/MESH`.** Specific/rare diseases (OMIM-style),
  preferred-mapped to C-tree descriptors. Nearly all reach the disease compendium through UMLS and
  other concords anyway; claiming them would type them from MeSH and give their CUIs an owner
  ([#1249](https://github.com/NCATSTranslator/Babel/issues/1249)).
- **`SCR_Population`** (~1,800) — **not consumed.** Ethnic/national/tribal groups; tied to the
  Population and Community Ontology (PCO) work, not chemicals/diseases
  ([#189](https://github.com/NCATSTranslator/Babel/issues/189)).
- **`SCR_Protocol`** (~1,200) — **not consumed.** ~98% chemotherapy drug-combination regimens
  (preferred-mapped to `D000971` Antineoplastic Combined Chemotherapy Protocols); the rest are
  questionnaires/diagnostic/vaccination protocols
  ([#520](https://github.com/NCATSTranslator/Babel/issues/520)).
- **`SCR_Anatomy`** (~23) — **not in `ids/MESH`.** Tiny anatomy tail, most of it reaching the
  anatomy compendium through concords
  ([#1249](https://github.com/NCATSTranslator/Babel/issues/1249)).

## Coverage audit

Babel does not ingest every MeSH branch. Whole top-level categories (E procedures/equipment, F
psychiatry/psychology except disease-like F03, G phenomena/processes, H–N, V, Z) and the D27
Chemical Actions and Uses tree are currently out of scope, along with the four unconsumed SCR
classes above. The standing audit of what we do and don't incorporate — with a per-branch
keep/skip recommendation — is tracked in
[issue #807](https://github.com/NCATSTranslator/Babel/issues/807). Consult it before adding or
removing a MeSH branch.

Out of scope means no `ids/MESH` row, not absent from the output: a concord can still bring a
descriptor into a clique, and for D27 it often does. [`d27-coverage/`](d27-coverage/README.md)
measures this for build 2026jul22 and MeSH 2024, the year that build read: of the 573 descriptors
that are only in D27, concords bring 238 (42%) into some compendium. (Another 116 are also in other
trees, and most of those have an `ids/MESH` row because a pipeline claims the other tree.) Most of
the 238 are typed `biolink:ChemicalEntity` in a clique with a ChEBI role term, such as
[`MESH:D000928`](http://id.nlm.nih.gov/mesh/D000928) "Antidepressive Agents" with
[`CHEBI:35469`](http://purl.obolibrary.org/obo/CHEBI_35469) "antidepressant". The other 335 are
dropped, such as [`MESH:D065095`](http://id.nlm.nih.gov/mesh/D065095) "Calcineurin Inhibitors",
whose UMLS concept resolves on its own
([#538](https://github.com/NCATSTranslator/Babel/issues/538)). Eight D27 descriptors, six of them
only in D27, are in two compendia, which no CURIE should be. Four of them, such as
[`MESH:D047428`](http://id.nlm.nih.gov/mesh/D047428) "Protein Kinase Inhibitors", are in a ChEBI-led
chemical clique and also in a protein clique that their UMLS concept leads
([#1534](https://github.com/NCATSTranslator/Babel/issues/1534)). So whether a descriptor only in D27
is in Babel, and where, depends on which cross-references it happens to have. Making that consistent
either way is the decision in [#101](https://github.com/NCATSTranslator/Babel/issues/101) about
whether roles become `biolink:ChemicalRole` cliques;
[#390](https://github.com/NCATSTranslator/Babel/issues/390) is the same question from the UMLS side.

## Related code and issues

Code:

- `src/datahandlers/mesh/__init__.py` — handler: `pull_mesh()` / `fetch_mesh_nt()`,
  `normalize_mesh_nt()`, `pull_mesh_xml()` / `fetch_mesh_xml_dir()`, `pull_mesh_registry()` /
  `write_mesh_registry()` / `read_mesh_registry()`, `read_mesh_downloads()` /
  `mesh_registry_sources()`, `Mesh` class, `write_ids()` / `write_pipeline_ids()` (and
  `read_mesh_ids_with_ncbitaxon()`), `get_scr_terms_mapped_to_trees()`, `get_mesh_id_from_iri()`,
  `_mesh_id()`.
- `src/utils/download.py` — `atomic_hashed_write()`, which every MeSH download is written through:
  the body goes to a `.part` file that is renamed into place only once the download completes, and
  its SHA-1 is computed during the transfer (checked against NLM's `.sha1` for the RDF dump,
  recorded in `xml_sources.json` for the XML).
- `src/reports/umls_mesh_skew.py` — the UMLS/MeSH version skew report and the check that fails the
  build on it.
- `src/datahandlers/mesh/tree_numbers.py` — the tree-number registry: `MESH_PARTITION`,
  `pipeline_spec()`, `ceded_trees()`, `validate_partition()`.
- `src/createcompendia/{anatomy,taxon,diseasephenotype,chemicals,protein}.py` — `write_mesh_ids()`,
  one `mesh.write_pipeline_ids()` call each.

Issues:

- [#807](https://github.com/NCATSTranslator/Babel/issues/807) — MeSH branch/SCR coverage audit.
- [#520](https://github.com/NCATSTranslator/Babel/issues/520) — add chemotherapy protocols
  (`SCR_Protocol`).
- [#189](https://github.com/NCATSTranslator/Babel/issues/189) — add PCO (relevant to
  `SCR_Population`).
- [#735](https://github.com/NCATSTranslator/Babel/issues/735) — centralize per-vocabulary
  tree-partition registries.
- [#583](https://github.com/NCATSTranslator/Babel/issues/583) — add MeSH concept codes (`M#`)
  alongside descriptor codes.
