"""Network test: the Biolink ancestors ParquetNodeNorm reports as a CURIE's types.

Every other test of src/reports/babel_tests.py passes its own ancestors function, because the real
one fetches the Biolink Model. This one runs the real one, since ResolvesWithType passes or fails
on exactly this list.
"""

import pytest

from src.reports.babel_tests import _config_biolink_ancestors

pytestmark = pytest.mark.network


def test_ancestors_are_mapped_class_uris_with_the_class_itself_first():
    """Should list a class first, then its ancestors and mixins as `biolink:` URIs, as NodeNorm's `type` does."""
    ancestors = _config_biolink_ancestors("biolink:SmallMolecule")
    assert ancestors[0] == "biolink:SmallMolecule"
    assert {"biolink:ChemicalEntity", "biolink:NamedThing", "biolink:ChemicalOrDrugOrTreatment"} <= set(ancestors)
    assert all(ancestor.startswith("biolink:") for ancestor in ancestors)
