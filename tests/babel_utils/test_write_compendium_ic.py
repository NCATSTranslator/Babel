"""Unit tests for the information content write_compendium() gives a clique."""

from types import SimpleNamespace

import jsonlines
import pytest

import src.babel_utils as babel_utils
from src.babel_utils import write_compendium
from src.categories import SMALL_MOLECULE

# ChEBI's secondary_ids.tsv lists both CHEBI:18484 and CHEBI:60497 as retired. The replacement and the values are made
# up: no published replacement lacks an information content today.
_REPLACEMENT = "CHEBI:999999"


def _written_ic(tmp_path, monkeypatch, information_content):
    """Write one clique, whose ChEBI ID replaced CHEBI:18484 and CHEBI:60497, and return its information content."""

    class Properties:
        def get_all(self, curie, predicate=None):
            if curie != _REPLACEMENT:
                return []
            return [SimpleNamespace(value=retired, source="test") for retired in ("CHEBI:18484", "CHEBI:60497")]

    def get_ic(node):
        # As InformationContentFactory.get_ic(): the lowest value of any identifier that has one.
        curies = [identifier["identifier"] for identifier in node["identifiers"]]
        return min((information_content[curie] for curie in curies if curie in information_content), default=None)

    monkeypatch.setattr(babel_utils, "PropertyList", Properties)
    monkeypatch.setattr(babel_utils, "InformationContentFactory", lambda ic_file: SimpleNamespace(get_ic=get_ic))
    write_compendium([], [[_REPLACEMENT, "UNII:1"]], "Out.txt", SMALL_MOLECULE, {}, icrdf_filename="icRDF.tsv")
    with jsonlines.open(tmp_path / "compendia" / "Out.txt") as inf:
        (clique,) = inf
    return clique["ic"]


@pytest.mark.unit
@pytest.mark.parametrize(
    "information_content, expected",
    [
        # Only a retired ID has a value: UberGraph's ChEBI predates the merge. The lowest wins, since UberGraph gives
        # every ID it knows to be retired 100.
        ({"CHEBI:18484": 100.0, "CHEBI:60497": 79.5}, 79.5),
        # A value from the clique's own members is never overridden, even by a lower one.
        ({"UNII:1": 90.0, "CHEBI:60497": 79.5}, 90.0),
        ({}, None),
    ],
)
def test_information_content_falls_back_to_the_additional_ids(
    fake_write_compendium_env, monkeypatch, information_content, expected
):
    """A clique whose own members have no information content should get its retired IDs' value, if they have one."""
    assert _written_ic(fake_write_compendium_env, monkeypatch, information_content) == expected
