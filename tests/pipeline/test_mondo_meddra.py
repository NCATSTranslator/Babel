"""Pipeline tests for the MONDO_MEDDRA concord, run against a real built concord.

Skipped by default unless pytest is run with --pipeline.  Run with:
    uv run pytest tests/pipeline/test_mondo_meddra.py --pipeline --no-cov -v

MONDO_MEDDRA is MONDO's MedDRA hasDbXrefs (#1045). The build drops a code two MONDO terms claim
(OVERUSE_FILTERED_CONCORDS) and a code that isn't eight digits (MEDDRA_CODE_PATTERN); these
assertions say whether the *source* is still close enough to 1:1 for that to cost little, so a MONDO
release that changes how it maps MedDRA is noticed rather than silently filtered. See
docs/sources/MONDO/meddra/README.md.
"""

import collections
import os

import pytest

from src.createcompendia.diseasephenotype import MEDDRA_CODE_PATTERN
from src.model.intermediates import read_concord_pairs
from src.prefixes import MEDDRA, MONDO
from src.util import Text
from tests.pipeline.conftest import _intermediate_concord_path

# How much of the concord the overuse filter may drop before the mapping needs looking at again. On
# 2026-12-21, 26 of MONDO's 1,441 MedDRA codes (1.8%) were claimed by more than one MONDO term, and
# none by more than three. Well past either bound, MONDO is mapping MedDRA codes as groupings rather
# than as its terms' equivalents, and the concord should be reviewed rather than filtered.
MAX_SHARED_TARGET_FRACTION = 0.05
MAX_FAN_OUT = 5


@pytest.fixture
def mondo_meddra_pairs():
    """The built disease/concords/MONDO_MEDDRA file's pairs, or skip if this checkout has no disease build."""
    path = _intermediate_concord_path("diseasephenotype", f"{MONDO}_{MEDDRA}")
    if not os.path.exists(path):
        pytest.skip(f"{path} not built; run `uv run snakemake -c all get_disease_obo_relationships` first")
    pairs = list(read_concord_pairs(path))
    assert pairs, "MONDO_MEDDRA is empty; the UberGraph query returned nothing"
    return pairs


@pytest.mark.pipeline
def test_mondo_meddra_maps_mondo_to_well_formed_meddra_codes(mondo_meddra_pairs):
    """Subjects are MONDO, targets are eight-digit MEDDRA codes, spelled as Babel spells the prefix.

    A target from another namespace means `allowed_prefixes` was widened without review; a
    lower-case `MedDRA:` would join nothing UMLS supplies; a malformed code means
    MEDDRA_CODE_PATTERN stopped being applied.
    """
    subject_prefixes = {Text.get_prefix(s) for s, _ in mondo_meddra_pairs}
    target_prefixes = {o.split(":", 1)[0] for _, o in mondo_meddra_pairs}
    malformed = [o for _, o in mondo_meddra_pairs if not MEDDRA_CODE_PATTERN.fullmatch(Text.curie_suffix(o))]
    assert subject_prefixes == {MONDO}, f"unexpected subject prefixes: {sorted(subject_prefixes)}"
    assert target_prefixes == {MEDDRA}, f"unexpected target prefixes: {sorted(target_prefixes)}"
    assert not malformed, f"{len(malformed)} malformed MedDRA codes: {malformed[:5]}"


@pytest.mark.pipeline
def test_mondo_meddra_is_mostly_one_to_one(mondo_meddra_pairs):
    """Few MedDRA codes are claimed by more than one MONDO term, and none by many.

    The overuse filter drops every such row, so this bounds what the filter costs. Failing it means
    rerunning docs/sources/MONDO/meddra/scripts/analyze_meddra_xrefs.py and reading the collisions.
    """
    by_target = collections.defaultdict(set)
    for subject, target in mondo_meddra_pairs:
        by_target[target].add(subject)
    shared = {t: sorted(s) for t, s in by_target.items() if len(s) > 1}
    worst = max(len(s) for s in by_target.values())
    assert len(shared) <= MAX_SHARED_TARGET_FRACTION * len(by_target), (
        f"{len(shared)} of {len(by_target)} MedDRA codes are claimed by 2+ MONDO terms, "
        f"e.g. {dict(list(shared.items())[:5])}"
    )
    assert worst <= MAX_FAN_OUT, f"a MedDRA code is claimed by {worst} MONDO terms"
