"""Finished-compendia duplicate checks: identifiers shared between Protein and the chemical compendia.

The ids-file partition tests (test_vocabulary_partitioning.py, test_umls.py) compare what each
pipeline *claims*; they pass while the finished compendia still overlap, because cross-references
re-join identifiers the ids files kept apart (Babel issues #308, #513 --
docs/sources/UMLS/ProteinChemicalDuplicates.md). These tests read the two duplicate reports a
finished build writes and count the rows that span Protein and a chemical compendium.

They pin known-imperfect behaviour, per tests/AGENTS.md: while the duplicates exist the tests
xfail with the count, and they FAIL if the count is over its limit, so a change that makes the
overlap worse is noticed. The limits are what should be left now that a UMLS CUI follows its MeSH
descriptor (docs/sources/UMLS/CuiFollowsMesh.md), so 2026jul22 and earlier builds, made without that
rule, fail with the counts it was written to remove.

They are pipeline tests, skipped by default. They need a build directory holding
`reports/umls/duplicate-curies.csv` and `reports/duckdb/duplicate_curies.tsv` -- a local
`babel_outputs/` (the default) or any build directory passed as `--build-dir`, e.g. a copy of a
release's. Write the option with an `=` (conftest.py says why). Run with:
    uv run pytest tests/pipeline/test_compendia_duplicates.py --pipeline --no-cov -v --build-dir=data/<build>
"""

import os

import pytest

from src.reports.duplicate_curie_routes import (
    DUCKDB_DUPLICATES_REPORT,
    UMLS_DUPLICATES_REPORT,
    chemical_compendia,
    load_duckdb_duplicates,
    load_umls_duplicates,
    spans_pair,
)

# How many identifiers may still be shared. Both are predictions: what 2026jul22 (542 and 17,631) would keep with
# MeSH ownership, from docs/sources/UMLS/protein-chemical-duplicates/2026jul22-with-mesh-ownership.md. 2026jul22's own
# counts would be no use as limits, since the rule could stop working for most descriptors without passing them.
# Replace these with the counts of the first build made with the rule (#1158), lower them when a change reduces the
# overlap, and delete them once the count reaches zero.
MAX_UMLS_CUIS = 76
MAX_MESH_DESCRIPTORS = 1061

TRACKING_ISSUE = "https://github.com/NCATSTranslator/Babel/issues/308"


def _report_or_skip(build_dir, relative_path):
    path = os.path.join(build_dir, relative_path)
    if not os.path.exists(path):
        pytest.skip(f"{path} not found; pass --build-dir pointing at a finished build")
    return path


@pytest.mark.pipeline
def test_no_umls_cuis_shared_between_protein_and_chemicals(build_dir):
    """No UMLS CUI should be in both Protein and a chemical compendium (#308); limited to the count known to remain."""
    rows = load_umls_duplicates(_report_or_skip(build_dir, UMLS_DUPLICATES_REPORT))
    shared = [row["umls_curie"] for row in rows if spans_pair(row["compendia"], "Protein", chemical_compendia())]
    assert len(shared) <= MAX_UMLS_CUIS, (
        f"{len(shared)} UMLS CUIs are in both Protein and a chemical compendium, over the limit of {MAX_UMLS_CUIS}: "
        f"{sorted(shared)[:10]} (see {TRACKING_ISSUE})"
    )
    if shared:
        pytest.xfail(f"{len(shared)} UMLS CUIs still shared between Protein and chemicals (see {TRACKING_ISSUE})")


@pytest.mark.pipeline
def test_no_mesh_descriptors_shared_between_protein_and_chemicals(build_dir):
    """No MeSH descriptor should be in both Protein and a chemical compendium (#308); limited to the count known to remain."""
    rows = load_duckdb_duplicates(_report_or_skip(build_dir, DUCKDB_DUPLICATES_REPORT))
    shared = [
        row["curie"]
        for row in rows
        if row["curie"].startswith("MESH:") and spans_pair(row["compendia"], "Protein", chemical_compendia())
    ]
    assert len(shared) <= MAX_MESH_DESCRIPTORS, (
        f"{len(shared)} MeSH descriptors are in both Protein and a chemical compendium, over the limit of "
        f"{MAX_MESH_DESCRIPTORS}: {sorted(shared)[:10]} (see {TRACKING_ISSUE})"
    )
    if shared:
        pytest.xfail(
            f"{len(shared)} MeSH descriptors still shared between Protein and chemicals (see {TRACKING_ISSUE})"
        )
