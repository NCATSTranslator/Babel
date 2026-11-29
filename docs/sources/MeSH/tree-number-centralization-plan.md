# Plan: centralize MeSH tree-number partitioning

> **Temporary working doc.** This describes an in-progress refactor (issue
> [#735](https://github.com/NCATSTranslator/Babel/issues/735), MeSH half). Delete this file once
> the work is merged. The durable description belongs in `Ingestion.md` and
> `../CrossPipelineVocabularies.md`.

## Context

Babel ingests MeSH into five compendia, and each declares its own slice of the MeSH tree in a local
`write_mesh_ids(outfile, mesh_registry)`:

- `src/createcompendia/anatomy.py` — A01–A20 → `ANATOMICAL_ENTITY` (A11 → `CELL`, A11.284 →
  `CELLULAR_COMPONENT`). It relies on `mesh.write_ids()`'s default `order`, which happens to be
  anatomy's.
- `src/createcompendia/taxon.py` — B01–B05 → `ORGANISM_TAXON`, plus `SCR_Organism`.
- `src/createcompendia/diseasephenotype.py` — C01, C04–C22, C24–C26 → `DISEASE`; C23 →
  `PHENOTYPIC_FEATURE`. C02 and C03 are deliberately left out (see the comment there).
- `src/createcompendia/chemicals.py` — D01–D26 → `CHEMICAL_ENTITY` with overrides (D12.125 and
  D12.644 → `POLYPEPTIDE`, D20 → `COMPLEX_MOLECULAR_MIXTURE`), **plus six `"EXCLUDE"` entries**
  for the protein subtrees, plus `SCR_Chemical` filtered by `scr_exclude_trees`.
- `src/createcompendia/protein.py` — the **same six** D subtrees (D05.500, D05.875, D08.244,
  D08.622, D08.811, D12.776) → `PROTEIN`, plus `SCR_Chemical` filtered by `scr_include_trees`.

The problem is that the chemical/protein D-tree split is kept as **two hand-synced copies** of the
protein-subtree list. If they drift, a descriptor lands in both compendia or in neither. Both files
carry a TODO pointing at #735. `MeSH/Ingestion.md` ("Chemical and protein partition the same D-trees
independently") and `CrossPipelineVocabularies.md` (mechanism 1, "change them together") both
document the risk. MeSH also changes from year to year, so we want tests that fail loudly if a
branch we depend on is renamed or emptied.

What is **not** in scope, because it has been solved elsewhere since the plan was first written:

- **Records with an NCBI Taxon registry number** go to taxon whatever their tree (#1240). That is
  decided inside `mesh.write_ids()` from `mesh_registry` and `MESH_NCBITAXON_OWNER`, because it keys
  on registry numbers rather than trees. It stays there, and the registry doesn't model it.
- **UMLS CUIs** follow their MeSH descriptor through `rule umls_mesh_ownership`
  (`docs/sources/UMLS/CuiFollowsMesh.md`). That reads each pipeline's `ids/MESH` and is unaffected
  as long as those files don't change.
- **The UMLS half of #735**, the per-pipeline semantic-type lists, is a separate piece of work.

**Outcome:** one registry declaring the whole MeSH → pipeline partition. Chemical's `EXCLUDE`
entries and its `scr_exclude_trees` are *derived* from what protein owns, so the two can't drift. A
unit test checks the partition is disjoint, and a pipeline test confirms that every depended-on
branch still exists and is non-empty in the real MeSH download. **Every `ids/MESH` stays
byte-identical.**

Design decisions (confirmed with the user when the plan was first written, May 2026):

- **A full registry with derived excludes**: all five pipelines are declared centrally, not just the
  chemical/protein pair, and chemical's excludes are derived from protein's ownership.
- **Convert `mesh.py` into a package**: `src/datahandlers/mesh/__init__.py` (the current contents,
  unchanged) plus `src/datahandlers/mesh/tree_numbers.py` (the registry).
- **Both unit and pipeline stability tests.**

## Import audit (re-checked November 2026)

Every importer uses names that stay at the top level of `__init__.py`, so the package move is
transparent. `patch("src.datahandlers.mesh.X")` still resolves, since `X` is looked up on the
package.

- `src/createcompendia/{anatomy,chemicals,diseasephenotype,protein,taxon}.py` —
  `import src.datahandlers.mesh as mesh`
- `src/datahandlers/umls.py` — `from src.datahandlers import mesh`
- `src/snakefiles/datacollect.snakefile` — `import src.datahandlers.mesh as mesh`
- `src/snakefiles/reports.snakefile` — `from src.datahandlers.mesh import read_mesh_rdf_year`
- `tests/datahandlers/test_mesh.py` — named imports, plus `patch()` of `Mesh`,
  `urllib.request.urlopen` and `make_local_name` on `src.datahandlers.mesh`. These are fine as long
  as `__init__.py` keeps importing `urllib.request` and `make_local_name` at module level.
- `tests/createcompendia/test_taxon.py` — `patch("src.datahandlers.mesh.Mesh")`
- `tests/pipeline/conftest.py`, `tests/pipeline/test_mesh.py`,
  `tests/reports/test_umls_mesh_skew.py` — named imports

## Step 1 — Convert `src/datahandlers/mesh.py` to a package

Move the file *unchanged* into `__init__.py`. Git can't `mv` a file into a directory of the same
name in one step, so go through a temporary directory:

```bash
mkdir -p src/datahandlers/mesh_pkg_tmp
git mv src/datahandlers/mesh.py src/datahandlers/mesh_pkg_tmp/__init__.py
git mv src/datahandlers/mesh_pkg_tmp src/datahandlers/mesh
```

`write_ids` stays in `__init__.py`, since it queries `Mesh` and writes the file. Only the
*declarations* move to `tree_numbers.py`.

## Step 2 — Add `src/datahandlers/mesh/tree_numbers.py` (the registry)

This is the single source of truth, with a commented section per pipeline. Move the rationale
comments from `chemicals.py` and `protein.py` (the D-tree listing, Micelles/Polymers, Coenzymes,
D13) and from `diseasephenotype.py` (C02/C03) verbatim, so the reasoning sits next to the data. Use
the constants from `src/categories.py`, never `"biolink:..."` literals. Define
`EXCLUDE = "EXCLUDE"`, the literal `write_ids` already keys on.

**Pipeline keys are the `config.yaml: umls_mesh_owning_pipelines` names**: `anatomy`, `chemicals`,
`disease`, `protein`, `taxon`. `write_ids` already takes those as `pipeline=`, so the spec can
supply it, and a unit test can check the registry and config list the same five.

Data model:

- A per-tree assignment: `tree` (e.g. `"D05.500"`), the owning `pipeline`, `biolink_type`, a
  human-readable `rationale`, and `expect_terms: bool`, saying whether MeSH is assumed to hold at
  least one term there (Step 5). A frozen dataclass is fine.
- A per-pipeline config: its owned-tree assignments, including within-pipeline overrides (a more
  specific tree with a different type, such as A11.284 under A11 or D12.125 under D12), the `order`
  priority list, `extra_vocab` (`{SCR_class: biolink_type}`), and an SCR gating mode, one of
  `none`, `include_owned` or `exclude_ceded`.
- Generated ranges (A01–A20, B01–B05, D01–D26) come from a small helper that marks filler entries
  `expect_terms=False`. Today D07, D11, D14–D19, D21–D22 and D24 are empty in MeSH (per the
  `chemicals.py` comments). Explicitly named trees default to `expect_terms=True`.

`pipeline_spec(name)` derives `write_ids`'s arguments:

1. `meshmap` = the pipeline's owned trees and types, **plus** an `EXCLUDE` entry for every tree
   that a *different* pipeline owns and that is equal to or below a tree this pipeline owns broadly.
   The descendant test is `T == P or T.startswith(P + ".")`. This reproduces chemical's six
   `EXCLUDE` entries automatically from protein's ownership.
2. `order` = the declared list, with `EXCLUDE` prepended if the derived meshmap has any. Every
   pipeline gets an explicit `order`, so anatomy stops depending on `write_ids`'s default.
3. `scr_include_trees` / `scr_exclude_trees` from the gating mode:
   - `include_owned` → `scr_include_trees = sorted(owned trees)` (protein)
   - `exclude_ceded` → `scr_exclude_trees = sorted(derived EXCLUDE trees)` (chemicals)
   - `none` → neither (taxon's `SCR_Organism`; anatomy and disease take no SCRs)

Return a small spec with `meshmap`, `order`, `extra_vocab`, `scr_include_trees`,
`scr_exclude_trees` and `pipeline`.

Also add `validate_partition()`, which the unit test calls: no tree is owned by two pipelines, and
every overlap between pipelines is covered by a derived `EXCLUDE`. It raises `ValueError` on a
violation.

**The specs must reproduce today's exact values:**

- chemicals: meshmap = `{D01..D26: CHEMICAL_ENTITY}` +
  `{D05.500, D05.875, D08.811, D08.622, D08.244, D12.776: EXCLUDE}` +
  `{D12.125, D12.644: POLYPEPTIDE}` + `{D20: COMPLEX_MOLECULAR_MIXTURE}`; order =
  `["EXCLUDE", POLYPEPTIDE, COMPLEX_MOLECULAR_MIXTURE, CHEMICAL_ENTITY]`; extra_vocab =
  `{"SCR_Chemical": CHEMICAL_ENTITY}`; scr_exclude_trees = the six protein subtrees
- protein: meshmap = the six subtrees → `PROTEIN`; order = `[PROTEIN]`;
  extra_vocab = `{"SCR_Chemical": PROTEIN}`; scr_include_trees = the six subtrees
- anatomy: meshmap = `{A01..A20: ANATOMICAL_ENTITY}` + `{A11: CELL, A11.284: CELLULAR_COMPONENT}`;
  order = `[CELLULAR_COMPONENT, CELL, ANATOMICAL_ENTITY]`; no extra_vocab, no SCR gating
- taxon: meshmap = `{B01..B05: ORGANISM_TAXON}`; order = `[ORGANISM_TAXON]`;
  extra_vocab = `{"SCR_Organism": ORGANISM_TAXON}`; no SCR gating
- disease: meshmap = `{C01, C04..C22, C24..C26: DISEASE}` + `{C23: PHENOTYPIC_FEATURE}`;
  order = `[DISEASE, PHENOTYPIC_FEATURE]`; no extra_vocab, no SCR gating

## Step 3 — Thin out the five `write_mesh_ids()` functions

Each becomes the same behaviour-preserving call, with a docstring pointing at its section in
`tree_numbers.py` and keeping the existing #1240 sentence:

```python
def write_mesh_ids(outfile, mesh_registry):
    """Write the chemical ids/MESH. Which D-trees chemicals takes, and which it leaves to protein,
    is declared in src/datahandlers/mesh/tree_numbers.py (the chemicals section). Records with an
    NCBI Taxon registry number are left to taxon by mesh.write_ids() (#1240)."""
    spec = tree_numbers.pipeline_spec("chemicals")
    mesh.write_ids(
        spec.meshmap,
        outfile,
        order=spec.order,
        extra_vocab=spec.extra_vocab,
        scr_exclude_trees=spec.scr_exclude_trees,
        scr_include_trees=spec.scr_include_trees,
        pipeline=spec.pipeline,
        mesh_registry=mesh_registry,
    )
```

Delete the TODO blocks in `chemicals.py` and `protein.py`. Drop category imports that become
unused (`uv run ruff check --fix`). `mesh.write_ids` itself is **unchanged**, which keeps the blast
radius small and the existing handler tests valid.

## Step 4 — Unit tests (offline, `@pytest.mark.unit`)

Add `tests/datahandlers/test_mesh_tree_numbers.py`:

- **Disjointness**: `validate_partition()` passes for the real registry. A registry built with one
  tree owned by two pipelines, or with a descendant overlap missing its `EXCLUDE`, raises
  `ValueError`.
- **Same output as today**: every `pipeline_spec()` equals the literal values listed in Step 2.
- **Derived excludes**: chemicals' derived `EXCLUDE` set equals protein's owned trees, and
  chemicals' `scr_exclude_trees` equals that set.
- **Pipeline names**: the registry's pipelines equal `get_config()["umls_mesh_owning_pipelines"]`.

The existing `write_ids` and `get_scr_terms_mapped_to_trees` tests in `test_mesh.py` stay as they
are and must still pass.

## Step 5 — Pipeline stability test (`@pytest.mark.pipeline`, real `mesh.nt`)

Add to `tests/pipeline/test_mesh.py`, using the `mesh_nt` fixture in `tests/pipeline/conftest.py`.
Load `Mesh()` once, and for every registry tree with `expect_terms=True` assert that
`get_terms_in_tree(tree)` returns at least one term. That fails loudly if MeSH renames or empties a
branch we depend on, such as D12.776. Filler ranges aren't asserted. The existing
`test_chemicals_excludes_protein_and_macromolecule_descriptor_trees` should keep passing unchanged.

Also check that every `ids/MESH` is byte-identical before and after, by regenerating the five from
the same download (the `mesh_pipeline_outputs` fixture builds them all).

## Step 6 — Docs

- `docs/sources/MeSH/Ingestion.md`: replace "Chemical and protein partition the same D-trees
  independently" with a description of the registry and the derived excludes, and update the
  code-locations list to name `tree_numbers.py`.
- `docs/sources/CrossPipelineVocabularies.md`: mechanism 1 says `chemicals.write_mesh_ids()` and
  `protein.write_mesh_ids()` must be changed together. Point it at the registry instead, and add
  the registry to the "Adding a pipeline to a shared vocabulary" checklist for MeSH.
- `AGENTS.md` and `src/datahandlers/AGENTS.md`: update `mesh.py` path references (such as
  `mesh.py:get_mesh_id_from_iri()`) to the package, and add a one-line pointer that MeSH tree
  partitioning lives in `tree_numbers.py`. Update `tests/README.md`'s `test_mesh.py` line.
- **Delete this file**, and its entry in the description of #812.

## Verification

```bash
uv run ruff check && uv run ruff format --check
uv run rumdl check .
uv run pytest tests/datahandlers/test_mesh.py tests/datahandlers/test_mesh_tree_numbers.py -m unit
uv run pytest -m unit -q                   # the full offline suite catches broken mesh imports
uv run pytest tests/pipeline/test_mesh.py --pipeline   # real mesh.nt: branches exist, split holds
```

The full offline run is the main regression check for the package conversion, since a broken
`mesh` import fails at collection. The pipeline run checks the stability assumptions against the
real download, and the byte-identical `ids/MESH` comparison shows the refactor changed nothing.
