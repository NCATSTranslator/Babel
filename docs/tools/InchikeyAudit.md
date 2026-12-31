# InChIKey audit

```bash
uv run babel-inchikey-audit --build <local build dir> [--lookup-build <dir or URL>] \
    [--structure-file babel_downloads/UNICHEM/structure.tsv.gz] [--mesh-ownership <file>] \
    [--badxrefs <build>/intermediate/chemicals/partials/applied_badxrefs.txt] \
    [--keep-duckdb data/inchikey_audit/<build>.duckdb] --out <dir>
```

Answers: **which records were attached by xref to a chemical structure they are not, and which
concord edge attached them?**

The InChIKey is the solid part of a chemical clique: the records that carry that structure define
what the clique is. The audit takes that core as given and asks whether everything else the xrefs
joined to it belongs there.

## Why it is needed

The chemical pipeline runs `glom()` with `unique_prefixes=[INCHIKEY]`, so an xref joining two
records that both carry an InChIKey is refused. A record with no structure (a biologic, a polymer,
a mixture) has no key to protect it. One bad xref attaches it to an unrelated keyed clique, and
because drug databases name the structure-less side well, the clique often takes its name from it.

The worked example is ofatumumab. DrugCentral's `identifier` table gives `DrugCentral:4951`
(ofatumumab) PubChem CID 8254, which is dimethyl ether. That single edge puts the antibody's ChEMBL,
DrugBank, GtoPdb, UNII and UMLS records into the dimethyl-ether clique, and in 2026jul22 that
clique, [`CHEBI:28887`](http://purl.obolibrary.org/obo/CHEBI_28887) "dimethyl ether", displays as
"Ofatumumab".

## How it works

It needs no rebuild and no `glom()` replay. `src/model/glom_edges.py` reconstructs the fate of every
chemical concord edge (applied, refused by the InChIKey guard, refused because a `UMLS_UNII` pair
would join two cliques that each hold a UNII, or removed by a pre-glom filter) from a finished
build's `Concord.parquet` and chemical `Edge.parquet` files. It raises if any edge crossing cliques
is left unexplained, which means the model has drifted from the pipeline. Three steps outside
`glom()` are modelled:

- **Pre-glom filters:** `remove_overused_xrefs`, plus the CUI-ownership skip and the
  `chemical_badxrefs` pairs, for builds that have them. A filtered edge is reported as filtered even
  when the filter left an endpoint in no output. A concord in
  `config.yaml: chemical_structure_concords` (GtoPdb's, since
  [#1206](https://github.com/NCATSTranslator/Babel/issues/1206), and PubChem's, since
  [#1207](https://github.com/NCATSTranslator/Babel/issues/1207)) is glommed with the UniChem files
  and skips the overused and bad-xref filters, unless the build still has its `UNICHEM_<name>` copy,
  which means it predates the move.
- **The post-glom [#83](https://github.com/NCATSTranslator/Babel/issues/83) split:**
  `create_typed_sets()` moves `MolecularMixture`-typed members into their own keyless clique. Each
  one is rejoined to the parent holding its members' keys (UniChem, PubChem or GtoPdb edges), or,
  when none has a key edge, to the one keyed SmallMolecule clique an xref joins it to. This rebuilds
  the **pre-split set**.
- **Keys dropped on output:** Drug and Food do not register the `INCHIKEY` prefix, so
  `write_compendium()` drops the key from those cliques (`KEY_DROPPING_TYPES` in
  `src/model/glom_edges.py`). A record's UniChem, PubChem or GtoPdb edge to a key that is in no
  output, from a Drug or Food clique, was applied by `glom()`, and is reported as applied. Outside
  those two types a missing key means `glom()` refused it or a filter removed it, so nothing is
  inferred there. The classifier raises if a Drug or Food output ever holds an InChIKey, which would
  mean the list is out of date.

`src/model/inchikey_audit.py` then does the following for each keyed pre-split set:

1. **Core:** the key, plus every member with an applied edge to an InChIKey.
2. **Components:** the connected groups of the remaining structure-less members, each attached to
   the core by **boundary edges**.
3. **Tier:** set by how many structure-bearing sources (UniChem's: ChEBI, ChEMBL, DrugBank,
   DrugCentral, HMDB, UNII; plus PubChem and GtoPdb, whose structures come from their own files
   since [#1207](https://github.com/NCATSTranslator/Babel/issues/1207) and
   [#1206](https://github.com/NCATSTranslator/Babel/issues/1206)) list a member of the
   component with no structure.
   - **A:** three or more.
   - **B:** one or two.
   - **T:** none, but a member is declared `Polypeptide`, `ComplexMolecularMixture` or
     `ChemicalMixture`.
4. **Triage (tier A only):** does the core's structure match that substance? This uses the core's
   heavy-atom count, from the UniChem standard InChI, and agreement between the names on either side
   of the boundary. The core is named by its PubChem CIDs' labels, because a core record can carry
   the biologic's name too: in 2026jul22,
   [`CHEBI:193860`](http://purl.obolibrary.org/obo/CHEBI_193860) "Chymopapain" and
   `HMDB:HMDB0029845` have Tiron's structure but are labelled "Chymopapain".
   - **`belongs`:** names agree on a non-trivial core.
   - **`likely misattached`:** names disagree on a small-molecule core.
   - **`review`:** everything else.

The verdicts are about the attached substance, not the core's InChIKey. `likely misattached`
covers two cases:

- **Attached to an unrelated structure,** e.g. ofatumumab → dimethyl ether.
- **Attached to the structure of one of its parts,** e.g. an ADC → its payload, or PEG → ethylene
  glycol.

Both are fixed by blocking the boundary edge, but they go to different upstream reports.

Below tier A the signal is mostly noise. UniChem lags ChEBI, and the overused filter drops some
DrugCentral record→key links, so those records only look structure-less.

## Inputs

- **`--build`:** a local mirror of `duckdb/Concord.parquet` and
  `duckdb/parquet/filename=<Type>/Edge.parquet` for each `chemical_outputs` type. These are scanned
  in full.
- **`--lookup-build`:** supplies `Node.parquet` labels and `Identifier.parquet` types. These are
  only filtered, so the build's URL on stars works. It defaults to `--build`.
- **`--structure-file`:** UniChem's `structure.tsv.gz`, the pipeline's own download. Any release
  works, since an InChIKey always names the same InChI. A key missing from it triages as `review`
  and is logged.
- **`--mesh-ownership`:** `intermediate/umls/mesh_ownership.tsv`, for builds after the
  CUI-follows-MeSH rule. Leave it out for 2026jul22 and earlier.
- **`--badxrefs`:** the build's `intermediate/chemicals/partials/applied_badxrefs.txt`, which
  `build_untyped_compendia()` writes with the pairs it applied, for builds made after
  `input_data/chemical_badxrefs.txt` existed. A pair listed under a retired ChEBI ID is in it a
  second time with the replacement, which is what the build's concords name. Leave it out for
  2026jul22 and earlier. It refuses the repo's `input_data` file: pairs added after the build would
  relabel edges the build applied and hide their components. Leaving out a filter the build did
  apply fails loudly, as unexplained edges.

## Output

All files are under `--out`, tab-separated.

- **`components.tsv`:** one row per flagged component, giving the clique, key, tier, verdict,
  structure-source count, core heavy atoms, name score, boundary sources, members, and the labels
  on both sides.
- **`boundary_edges.tsv`:** the concord edges attaching each flagged component to its key, labelled.
  The `likely misattached` rows are the candidate pairs to block.
- **`refused_edges.tsv`:** xrefs the InChIKey guard refused. They are harmless in the build but are
  source errors worth reporting.
- **`summary.tsv`:** counts of edge verdicts, and of components by tier and verdict.

Nothing else is written there. The DuckDB database, its spill files and the intermediate TSVs go
in a temporary directory under `$TMPDIR`, which is deleted when the run ends, including when it
fails. On 2026jul22 that needs about 40 GB free: a ~22 GB database plus spill. Point `TMPDIR` at a
larger disk if the default is short.

### Keeping the database for follow-up queries

The database holds the per-edge verdicts (`glom_edge`, one row per chemical concord edge), the
cliques (`glom_clique`) and the audit tables. It answers questions the TSVs don't, such as how many
edges of one source fall under a verdict, without rerunning the audit. To keep it, pass
`--keep-duckdb` a path in a scratch directory you control, such as
`data/inchikey_audit/<build>.duckdb` (coding agents: see "Scratch space" in `AGENTS.md`). It
refuses a path that already exists. The file is ~22 GB for 2026jul22, so delete it when you are
done.

## Limits

- **Pre-conflation only.** Errors made by DrugChemical conflation are invisible to it. For example,
  `UMLS:C0063328` "idose" holds `RXCUI:2672089` "iDose", which merges D-idose with travoprost.
- **No PubChem-internal errors.** It cannot see an error inside PubChem when no concord edge is
  involved, such as a depositor's wrong structure.
- **ChEBI class entries.** A ChEBI class entry that carries one member's structure joins the core,
  not a component.
- **Thresholds.** `TIER_A_MIN_SOURCES`, `NAME_AGREEMENT_MIN` and the heavy-atom cut-offs were set by
  reading every tier A component of 2026jul22. They are documented at their definitions.

## Acting on the results

Components reviewed as wrong go to `input_data/chemical_badxrefs.txt`, which
`build_untyped_compendia()` drops before `glom()`. List every boundary edge of the component, so
it separates cleanly, and state the category and reason in a comment. Before adding an entry,
check the component's guard-refused edges (`refused_edges.tsv`): once the component has no key,
those xrefs are accepted, and they decide which clique it joins next.

Each build records `bad_xref_pairs` and `bad_xref_pairs_unmatched` in the untyped compendium's
metadata, which is nested into every chemical compendium's `metadata/*.yaml`. An unmatched pair is
usually one a source has fixed upstream and can be removed. If a source renamed an identifier
instead, the bad xref is back under the new one, and the next audit shows its component again.
`bad_xref_pairs_redirected` lists the pairs that name a ChEBI ID since retired, with what each
became. They still work, so they can stay as they are or be rewritten with the new ID.

The first 55 components were reviewed from 2026jul22's tier A, as 62 pairs. 56 more were kept,
mostly polymers and mixtures whose core is PubChem's own representation of that substance (heparin,
sevelamer, polysorbate 80). Some errors start upstream and cannot be blocked from here:
[`CHEBI:193860`](http://purl.obolibrary.org/obo/CHEBI_193860) "Chymopapain" and `HMDB:HMDB0029845`
carry Tiron's structure under the name "Chymopapain", and ChEBI's own PEG record sits with ethylene
glycol.
