"""Tests for src/utils/curie_prefix.py."""

import pytest

from src.utils.curie_prefix import prefix_or_whole


@pytest.mark.unit
@pytest.mark.parametrize(
    ("curie", "expected"),
    [
        ("NCBIGene:1017", "NCBIGene"),
        ("ORDO:Orphanet_558", "ORDO"),
        ("ICD11FOUNDATION:http://id.who.int/icd/entity/1", "ICD11FOUNDATION"),
        ("t27502167", "t27502167"),  # an UberGraph blank node
        ("", ""),
    ],
)
def test_prefix_or_whole(curie, expected):
    """Should return the text before the first colon, case unchanged, or the whole string when there is none."""
    assert prefix_or_whole(curie) == expected
