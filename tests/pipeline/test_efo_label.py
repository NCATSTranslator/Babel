"""Pipeline tests for the EFO_label concord, run against a real built concord.

Skipped by default unless pytest is run with --pipeline.  Run with:
    uv run pytest tests/pipeline/test_efo_label.py --pipeline --no-cov -v

EFO_label is derived from labels, like GARD_label, and safe for the same reason: each subject is in no other concord
and gets one row, so a row can only join a single-identifier clique to an existing one. The unit tests pin those guards
against synthetic inputs; these check the real concord. See docs/sources/EFO/label-matches/README.md.
"""

import collections
import os

import pytest

from src.babel_utils import read_identifier_file
from src.categories import DISEASE
from src.model.intermediates import read_concords
from src.util import Text, get_config
from tests.pipeline.conftest import _intermediate_concord_path


def _concord_or_skip(name):
    path = _intermediate_concord_path("diseasephenotype", name)
    if not os.path.exists(path):
        pytest.skip(f"{path} not built; run `uv run snakemake -c all {path}` first")
    return path


@pytest.fixture
def efo_label_rows():
    """The rows of the built disease/concords/EFO_label, or skip if this checkout has no disease build."""
    rows = list(read_concords(_concord_or_skip("EFO_label")))
    assert rows, "EFO_label is empty; either other concords now place every EFO disease class or the match broke"
    return rows


@pytest.mark.pipeline
def test_efo_label_links_disease_classes_to_the_match_pool(efo_label_rows):
    """Every subject should be an EFO class typed biolink:Disease, and every target in the configured match pool.

    A measurement or phenotype class here would be joined to a disease that merely shares its name.
    """
    types = read_identifier_file(os.path.join(get_config()["intermediate_directory"], "disease", "ids", "EFO"))[1]
    pool = {prefix.upper() for prefix in get_config()["disease_efo_label_match_prefixes"]}
    not_diseases = [subject for subject, _, _ in efo_label_rows if types.get(subject) != DISEASE]
    assert not not_diseases, f"subjects that aren't EFO disease classes: {not_diseases[:5]}"
    outside_pool = [target for _, _, target in efo_label_rows if Text.get_prefix_or_none(target) not in pool]
    assert not outside_pool, f"targets outside the match pool: {outside_pool[:5]}"
    assert {predicate for _, predicate, _ in efo_label_rows} == {"xref"}


@pytest.mark.pipeline
def test_efo_label_emits_at_most_one_row_per_class(efo_label_rows):
    """A second row for one class would connect its two targets through it, fusing two existing cliques."""
    counts = collections.Counter(subject for subject, _, _ in efo_label_rows)
    repeated = {subject: n for subject, n in counts.items() if n > 1}
    assert not repeated, f"EFO classes with more than one label-match row: {dict(list(repeated.items())[:5])}"


@pytest.mark.pipeline
def test_efo_label_subjects_appear_in_no_earlier_disease_concord(efo_label_rows):
    """Every subject should be a class that no concord EFO_label reads places.

    GARD_label is left out: it runs after EFO_label and may match a GARD term to an EFO class.
    """
    subjects = {subject for subject, _, _ in efo_label_rows}
    for name in get_config()["disease_concords"]:
        if name in ("EFO_label", "GARD_label"):
            continue
        claimed = {curie for row in read_concords(_concord_or_skip(name)) for curie in row if curie in subjects}
        assert not claimed, f"{name} already places EFO classes EFO_label matched: {sorted(claimed)[:5]}"
