"""Tests for src/utils/prefix_config.py: the xref-rename check, and the params that declare each source's renames."""

import re

import pytest

from src.util import get_repo_root
from src.utils.prefix_config import validate_xref_prefix_map


@pytest.mark.unit
class TestValidateXrefPrefixMap:
    """validate_xref_prefix_map() checks both sides of a config.yaml xref rename map."""

    def test_valid_map_is_returned_as_a_dict(self):
        assert validate_xref_prefix_map({"SCTID": "SNOMEDCT"}, "x") == {"SCTID": "SNOMEDCT"}

    def test_unregistered_target_raises(self):
        with pytest.raises(ValueError, match="NOT_A_REAL_PREFIX"):
            validate_xref_prefix_map({"SCTID": "NOT_A_REAL_PREFIX"}, "x")

    @pytest.mark.parametrize("key", ["Sctid", "sctid", "SNOMEDCT_us"])
    def test_key_that_is_not_upper_case_raises(self, key):
        """norm() looks keys up by the upper-cased source prefix, so this rename could never fire."""
        with pytest.raises(ValueError, match=key):
            validate_xref_prefix_map({key: "SNOMEDCT"}, "anatomy_xref_prefixes[UBERON]")


@pytest.mark.unit
def test_every_disease_xref_source_read_is_declared():
    """Should declare a disease_xref_prefixes[source] param for each source whose renames diseasephenotype reads.

    tests/test_config_rerun_params.py checks that a rule declares each config.yaml entry it reads, but only as a whole,
    and these rules each declare the part for their own sources.
    """

    def matches(path, pattern):
        return set(re.findall(pattern, (get_repo_root() / "src" / path).read_text()))

    reads = matches("createcompendia/diseasephenotype.py", r"(?<!def )get_xref_prefix_map\((\w+)\)")
    params = matches("snakefiles/diseasephenotype.snakefile", r'config\["disease_xref_prefixes"\]\["(\w+)"\]')
    assert reads
    assert reads == params
