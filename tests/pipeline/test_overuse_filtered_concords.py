"""Pipeline test that no concord's rows are repeated where an overuse filter would count them.

Skipped by default unless pytest is run with --pipeline.  Run with:
    uv run pytest tests/pipeline/test_overuse_filtered_concords.py --pipeline --no-cov -v
"""

import collections
import os

import pytest

from src.createcompendia.diseasephenotype import OVERUSE_FILTERED_CONCORDS
from src.model.intermediates import read_concord_pairs
from src.util import Text, get_config
from tests.pipeline.conftest import _intermediate_concord_path, _snakemake_dir

# (pipeline, concord, target prefixes the filter is scoped to, or None for every target). The disease pipeline filters
# the concords in OVERUSE_FILTERED_CONCORDS; the process pipeline's compute_cliques_for_impact_report() filters every
# concord it reads.
OVERUSE_FILTERED = [
    ("diseasephenotype", concord, OVERUSE_FILTERED_CONCORDS[concord]) for concord in sorted(OVERUSE_FILTERED_CONCORDS)
] + [("processactivitypathway", concord, None) for concord in get_config()["process_concords"]]


@pytest.mark.pipeline
@pytest.mark.parametrize(("pipeline", "concord", "scope"), OVERUSE_FILTERED)
def test_overuse_filtered_concord_has_no_repeated_pair(pipeline, concord, scope):
    """A pair written twice must not reach remove_overused_xrefs(), which counts rows.

    It would read the repeat as a second subject claiming the target and drop both rows, with no error: 261 MONDO
    terms lost every mapping they had that way (#1054), and 101 GO terms under two roots in 2026jul22. A repeat
    outside the filter's scope does no harm.
    """
    path = _intermediate_concord_path(pipeline, concord)
    if not os.path.exists(path):
        pytest.skip(f"{path} not built; run `uv run snakemake -c all {_snakemake_dir(pipeline)}` first")
    prefixes = None if scope is None else {prefix.upper() for prefix in scope}
    counts = collections.Counter(
        pair
        for pair in read_concord_pairs(path)
        if prefixes is None or (Text.get_prefix_or_none(pair[1]) or "") in prefixes
    )
    repeated = [pair for pair, count in counts.items() if count > 1]
    assert not repeated, f"{len(repeated)} pairs are written more than once, e.g. {repeated[:5]}"
