"""Tests for src/utils/prefix_config.py: the xref-rename check, and the rule params that rerun on prefix settings."""

import re

import pytest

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
class TestPrefixConfigRerunParams:
    """Every rule that reads an extra-prefixes or xref-rename entry declares it as a ``params:`` value.

    The builders read these entries from config.yaml themselves, through extra_prefixes_from_config() and the
    per-pipeline xref map readers, so Snakemake sees an edit only through the rule's params; without one, a
    local build keeps stale outputs. Mirrors the unique_prefixes check in
    tests/babel_utils/test_unique_prefixes_from_config.py.
    """

    @staticmethod
    def _matches(subdir, glob, pattern):
        from src.util import get_repo_root

        return {
            match
            for path in (get_repo_root() / "src" / subdir).glob(glob)
            for match in re.findall(pattern, path.read_text())
        }

    def test_every_extra_prefixes_entry_is_read_and_declared(self):
        """Each *_extra_prefixes_by_biolink_class entry is read with extra_prefixes_from_config() and declared."""
        from src.util import get_config

        entries = {key for key in get_config() if key.endswith("_extra_prefixes_by_biolink_class")}
        reads = self._matches("createcompendia", "*.py", r'extra_prefixes_from_config\(\s*"(\w+)"')
        params = self._matches("snakefiles", "*.snakefile", r'\bextra_prefixes=config\["(\w+)"\]')
        assert reads == entries
        assert params == entries

    def test_every_disease_xref_source_read_is_declared(self):
        """Each source whose renames diseasephenotype reads has a disease_xref_prefixes[source] param."""
        reads = self._matches("createcompendia", "diseasephenotype.py", r"(?<!def )get_xref_prefix_map\((\w+)\)")
        params = self._matches(
            "snakefiles", "diseasephenotype.snakefile", r'config\["disease_xref_prefixes"\]\["(\w+)"\]'
        )
        assert reads == params

    def test_anatomy_xref_prefixes_is_declared(self):
        """anatomy_xref_prefixes is read through get_anatomy_xref_prefix_map() and declared whole."""
        assert self._matches("createcompendia", "anatomy.py", r"get_anatomy_xref_prefix_map\((\w+)\)")
        assert self._matches("snakefiles", "anatomy.snakefile", r'\bxref_prefixes=config\["(anatomy_xref_prefixes)"\]')
