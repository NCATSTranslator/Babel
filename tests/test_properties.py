import pytest

from src.predicates import OWL_DEPRECATED
from src.properties import Property, supported_predicates


def test_owl_deprecated_is_supported_predicate():
    assert OWL_DEPRECATED in supported_predicates


def test_property_accepts_owl_deprecated():
    prop = Property(
        curie="EFO:0000408",
        predicate=OWL_DEPRECATED,
        value="true",
        source="EFO",
    )
    assert prop.predicate == OWL_DEPRECATED
    assert prop.value == "true"
    assert prop.source == "EFO"


def test_property_rejects_unsupported_predicate():
    with pytest.raises(ValueError, match="is not supported"):
        Property(
            curie="X:1",
            predicate="http://example.org/notSupported",
            value="true",
        )
