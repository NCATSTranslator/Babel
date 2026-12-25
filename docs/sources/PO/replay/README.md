# PO in the anatomy cliques: replay

[`scripts/replay_po_cliques.py`](./scripts/replay_po_cliques.py) replays the anatomy clique
building (`compute_cliques_for_impact_report()`, then `create_typed_sets()`) over a build's
intermediate files. It reports what the anatomy build's PO handling does:

- **`PO` in `anatomy_unique_prefixes`.** No clique holds two PO terms without the restriction, so
  adding it changes no clique today ([`summary.tsv`](./summary.tsv); `multi_po_cliques.tsv` is
  empty). It guards against the name match merging two PO terms through a MeSH and an NCIt partner
  that already share a clique; `config.yaml` says why.
- **How many PO terms join a clique that already existed.** 62 of the 1,363 do; the other 1,301
  are cliques of their own.
- **PO CURIEs a clique's type would drop.** None (`po_curies_dropped.tsv` is empty), so
  `check_po_curies_are_kept()` passes. All 1,363 PO CURIEs are in `AnatomicalEntity`, `Cell` or
  `GrossAnatomicalStructure` cliques, which Biolink 4.6.0 registers PO for.

## Inputs

The committed output was made on 2026-12-21 from an intermediate directory assembled from two
sources:

- `anatomy/ids/MESH` and `umls/mesh_ownership.tsv` from a local build on 2026-12-02
  (MeSH 2026, UMLS 2026AA).
- Every other anatomy ids and concord file, written by the anatomy pipeline's own functions as of
  that date: `write_*_ids()`, `build_anatomy_obo_relationships()`,
  `build_anatomy_umls_relationships()` (UMLS 2026AA), `build_wikidata_cell_relationships()` and
  `build_po_label_relationships()` (MeSH 2026 `mesh.nt`), the UberGraph ones against UberGraph as it
  was that day.

A full build writes all of these, so the easiest way to rerun the replay is over a finished
build's `intermediate/`:

```bash
uv run snakemake --cores 1 anatomy
uv run python docs/sources/PO/replay/scripts/replay_po_cliques.py \
    babel_outputs/intermediate docs/sources/PO/replay
```
