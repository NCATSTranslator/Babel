"""Pipeline tests for the UBERON/UMLS joins, run against the built anatomy concords.

Skipped by default unless pytest is run with --pipeline. Run with:
    uv run pytest tests/pipeline/test_uberon_umls_joins.py --pipeline --no-cov -v
"""

import os

import pytest

from src.babel_utils import read_badxrefs
from src.createcompendia.anatomy import ANATOMY_BAD_XREFS, find_unreviewed_joins, review_uberon_umls_joins
from src.model.intermediates import read_concords
from src.prefixes import SNOMEDCT, UBERON, UMLS
from src.util import get_config, get_repo_root
from tests.pipeline.conftest import _intermediate_concord_path

REVIEWED_CSV = get_repo_root() / "docs/sources/UBERON/umls-joins/umls-join-review.csv"


@pytest.fixture
def anatomy_join_concords():
    """The built anatomy UBERON and UMLS concords, or skip if this checkout has no current anatomy build.

    A UBERON concord built before config.yaml: anatomy_xref_prefixes renamed SCTID to SNOMEDCT has no SNOMEDCT
    targets, so the check would miss every SNOMED join and the test would pass without checking them; skip that too.
    The check also compares names, so the UBERON and UMLS labels and synonyms the same build downloaded must be there.
    """
    paths = [_intermediate_concord_path("anatomy", vocab) for vocab in (UBERON, UMLS)]
    for path in paths:
        if not os.path.exists(path):
            pytest.skip(f"{path} not built; run `uv run snakemake -c all anatomy` first")
    target_prefixes = {target.split(":", 1)[0] for _, _, target in read_concords(paths[0])}
    if SNOMEDCT not in target_prefixes or "SCTID" in target_prefixes:
        pytest.skip(
            f"{paths[0]} predates the SCTID -> SNOMEDCT xref rename; rebuild it with "
            "`uv run snakemake -c all --forcerun get_anatomy_obo_relationships -- anatomy`"
        )
    for vocab in (UBERON, UMLS):
        for kind in ("labels", "synonyms"):
            path = os.path.join(get_config()["download_directory"], vocab, kind)
            if not os.path.exists(path):
                pytest.skip(f"{path} not downloaded; run `uv run snakemake -c all anatomy` first")
    return paths


@pytest.mark.pipeline
def test_every_flagged_uberon_umls_join_has_been_reviewed(anatomy_join_concords):
    """Every UBERON SNOMED or FMA xref that may join the wrong UMLS concept should have been reviewed.

    find_uberon_umls_joins_to_review() says which those are. Each must be dropped in input_data/anatomy_badxrefs.txt or
    listed as kept in umls-join-review.csv, for the UMLS concepts, reasons and competing UBERON terms it has now; a
    new UBERON or UMLS release
    that adds one, or moves a reviewed one to another concept, fails here instead of shipping the merge unseen. To fix
    a failure, run docs/sources/UBERON/umls-joins/scripts/umls_join_review.py, which lists the unreviewed xrefs with
    names; judge each one (docs/sources/UBERON/umls-joins/README.md says how), add the wrong ones to
    anatomy_badxrefs.txt, and copy the kept rows into umls-join-review.csv by hand. The script does not write the CSV,
    so that a row there always means the xref was judged.
    """
    bad_pairs = {frozenset(pair) for pair in read_badxrefs(ANATOMY_BAD_XREFS)}
    flagged = review_uberon_umls_joins(*anatomy_join_concords, bad_pairs, get_config()["download_directory"])
    assert flagged, "the check flagged nothing, not even the reviewed xrefs, so it is not reading the concords or names"
    unreviewed = find_unreviewed_joins(flagged, REVIEWED_CSV)
    assert not unreviewed, f"{len(unreviewed)} UBERON xrefs need review: {unreviewed[:20]}"
