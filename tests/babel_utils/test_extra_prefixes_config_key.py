"""Tests for how write_compendium() turns its extra-prefixes keywords into the list each create_node() call gets.

write_compendium() takes the config.yaml key of a ``<pipeline>_extra_prefixes_by_biolink_class`` map rather than a
list, so every temporary exemption is in config.yaml where tests/test_extra_prefixes.py reviews it; leftover UMLS's
permanent exemption has its own keyword, keep_prefix_in_every_class. These tests check that the map is looked up per
clique, from the clique's own type, and that a bad key or prefix fails before anything is written.
"""

import pytest

import src.babel_utils as babel_utils
from src.babel_utils import TypedClique
from src.categories import DISEASE, PHENOTYPIC_FEATURE, PROTEIN
from src.prefixes import GARD, ICD10CM, UMLS
from src.utils import extra_prefixes

KEY = "test_extra_prefixes_by_biolink_class"
MAP = {DISEASE: [ICD10CM, GARD], PHENOTYPIC_FEATURE: [GARD]}


@pytest.fixture
def recorded_calls(fake_write_compendium_env, monkeypatch):
    """Give the fake environment a test map, and record (node_type, extra_prefixes) for every create_node() call
    that has identifiers (the empty-identifier type check write_compendium() makes first is left out)."""
    monkeypatch.setattr(extra_prefixes, "get_config", lambda: {KEY: MAP})
    calls = []
    fake_factory = babel_utils.NodeFactory

    class RecordingNodeFactory(fake_factory):
        def create_node(self, input_identifiers, node_type, labels, extra_prefixes):
            if input_identifiers:
                calls.append((node_type, list(extra_prefixes)))
            return super().create_node(input_identifiers, node_type, labels, extra_prefixes)

    monkeypatch.setattr(babel_utils, "NodeFactory", RecordingNodeFactory)
    return calls


@pytest.mark.unit
def test_each_typed_clique_gets_its_own_class_entry(recorded_calls):
    """A stream of TypedCliques of several classes should give each clique its own class's entry, and a class the
    map does not name nothing. This is what the per-class keying is for: one list for every clique would grant each
    class the exemptions argued for the others."""
    cliques = [
        TypedClique(DISEASE, ["MONDO:1"]),
        TypedClique(PHENOTYPIC_FEATURE, ["HP:1"]),
        TypedClique(PROTEIN, ["UniProtKB:P1"]),
    ]
    babel_utils.write_compendium([], cliques, "Mixed.txt", None, extra_prefixes_config_key=KEY, icrdf_filename="ic")

    assert sorted(recorded_calls) == sorted([(DISEASE, [ICD10CM, GARD]), (PHENOTYPIC_FEATURE, [GARD]), (PROTEIN, [])])


@pytest.mark.unit
def test_a_single_class_compendium_gets_that_class_entry(recorded_calls):
    """A plain list of cliques with node_type set should get node_type's entry for every clique."""
    babel_utils.write_compendium(
        [],
        [["HP:1"], ["HP:2"]],
        "PhenotypicFeature.txt",
        PHENOTYPIC_FEATURE,
        extra_prefixes_config_key=KEY,
        icrdf_filename="ic",
    )

    assert recorded_calls == [(PHENOTYPIC_FEATURE, [GARD]), (PHENOTYPIC_FEATURE, [GARD])]


@pytest.mark.unit
def test_no_keyword_keeps_no_extra_prefix(recorded_calls):
    """With neither keyword, every clique should get an empty list: only Biolink-registered prefixes survive."""
    babel_utils.write_compendium([], [["MONDO:1"]], "Disease.txt", DISEASE, icrdf_filename="ic")

    assert recorded_calls == [(DISEASE, [])]


@pytest.mark.unit
def test_keep_prefix_in_every_class_reaches_every_class(recorded_calls):
    """Leftover UMLS's keyword should give its one prefix to every clique, whatever its class."""
    cliques = [TypedClique(DISEASE, ["UMLS:C1"]), TypedClique(PROTEIN, ["UMLS:C2"])]
    babel_utils.write_compendium([], cliques, "umls.txt", None, keep_prefix_in_every_class=UMLS, icrdf_filename="ic")

    assert sorted(recorded_calls) == [(DISEASE, [UMLS]), (PROTEIN, [UMLS])]


@pytest.mark.unit
@pytest.mark.parametrize(
    "kwargs, message",
    [
        ({"extra_prefixes_config_key": KEY, "keep_prefix_in_every_class": UMLS}, "not both"),
        ({"extra_prefixes_config_key": "test_unique_prefixes"}, "not an extra-prefixes key"),
        ({"extra_prefixes_config_key": "missing_extra_prefixes_by_biolink_class"}, "must be a mapping"),
        ({"keep_prefix_in_every_class": "UMSL"}, "not in src/prefixes.py"),
    ],
)
def test_a_bad_keyword_fails_before_anything_is_written(recorded_calls, fake_write_compendium_env, kwargs, message):
    """A misspelt key or prefix, or both keywords at once, should raise before any compendium file is opened."""
    with pytest.raises(ValueError, match=message):
        babel_utils.write_compendium([], [["MONDO:1"]], "Disease.txt", DISEASE, icrdf_filename="ic", **kwargs)

    assert recorded_calls == []
    assert not (fake_write_compendium_env / "compendia" / "Disease.txt").exists()
