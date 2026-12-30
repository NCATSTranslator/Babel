"""Tests for the config.yaml maps that let a pipeline ship a prefix Biolink does not register for a clique's class.

Every pipeline that needs such an exemption names it in a ``<pipeline>_extra_prefixes_by_biolink_class`` map in
config.yaml, read through ``extra_prefixes_from_config()`` (src/utils/extra_prefixes.py); the rationale for the whole
family is the comment above ``disease_extra_prefixes_by_biolink_class``. These tests check the reader, pin the maps
that have no pipeline-specific test of their own, keep hard-coded lists from coming back, and -- the network test --
fail when Biolink starts registering a prefix a map still exempts (#1061). The disease and process maps' own pins and
wiring tests are in tests/createcompendia/test_diseasephenotype.py and test_processactivitypathway.py.
"""

import re

import pytest

from src.categories import DRUG, POLYPEPTIDE, PROTEIN
from src.createcompendia.chemicals import CONCORDS_JOINING_ONE_PER_CLIQUE
from src.prefixes import DRUGBANK, RXCUI, UNII
from src.util import get_biolink_model_toolkit, get_config, get_repo_root
from src.utils import extra_prefixes
from src.utils.extra_prefixes import EXTRA_PREFIXES_CONFIG_SUFFIX, extra_prefixes_from_config


def _extra_prefix_keys():
    return sorted(key for key in get_config() if key.endswith(EXTRA_PREFIXES_CONFIG_SUFFIX))


# READING THE MAPS


@pytest.mark.unit
def test_every_map_in_config_reads_cleanly():
    """Each pipeline's map should pass the reader's checks: biolink: class keys and src/prefixes.py prefixes. The
    list of maps is pinned too, so a new one is noticed and given a pin of its own."""
    assert _extra_prefix_keys() == [
        "chemical_extra_prefixes_by_biolink_class",
        "disease_extra_prefixes_by_biolink_class",
        "process_extra_prefixes_by_biolink_class",
        "protein_extra_prefixes_by_biolink_class",
    ]
    for key in _extra_prefix_keys():
        extra_prefixes_from_config(key)


@pytest.mark.unit
def test_a_class_with_no_entry_gets_nothing(monkeypatch):
    """A class the map does not name should get an empty list, never another class's exemption, and each call
    should return a fresh list so a caller cannot edit the config through it."""
    monkeypatch.setattr(extra_prefixes, "get_config", lambda: {"x_extra_prefixes_by_biolink_class": {DRUG: [RXCUI]}})
    lookup = extra_prefixes_from_config("x_extra_prefixes_by_biolink_class")

    assert lookup(PROTEIN) == []
    lookup(DRUG).append(DRUGBANK)
    assert lookup(DRUG) == [RXCUI]


@pytest.mark.unit
@pytest.mark.parametrize(
    "key, value, message",
    [
        ("x_unique_prefixes", {}, "not an extra-prefixes key"),
        ("x_extra_prefixes_by_biolink_class", None, "must be a mapping"),
        ("x_extra_prefixes_by_biolink_class", [RXCUI], "must be a mapping"),
        ("x_extra_prefixes_by_biolink_class", {"Drug": [RXCUI]}, "not a biolink: class URI"),
        ("x_extra_prefixes_by_biolink_class", {DRUG: ["RXNORM_TYPO"]}, "not in src/prefixes.py"),
    ],
)
def test_a_malformed_map_is_refused(monkeypatch, key, value, message):
    """A misspelt key, class or prefix should raise rather than exempt nothing without a word."""
    monkeypatch.setattr(extra_prefixes, "get_config", lambda: {key: value})
    with pytest.raises(ValueError, match=message):
        extra_prefixes_from_config(key)


# PINNED MAPS


@pytest.mark.unit
def test_chemical_map_keeps_rxcui_for_every_output_but_drug_and_unii_for_polypeptide():
    """Every chemical_outputs class except Drug should list RXCUI, Polypeptide should list UNII as well, and nothing
    else should be listed: Biolink registers RXCUI for Drug only, and UNII for every class but Polypeptide. Any other
    entry overrides Biolink without a reason on record."""
    output_classes = {f"biolink:{name.removesuffix('.txt')}" for name in get_config()["chemical_outputs"]}
    expected = {cls: [RXCUI] for cls in output_classes - {DRUG}} | {POLYPEPTIDE: [RXCUI, UNII]}

    assert get_config()["chemical_extra_prefixes_by_biolink_class"] == expected, (
        "adding a prefix here overrides Biolink; say why in config.yaml first, with the issue that removes it"
    )


@pytest.mark.unit
def test_every_chemical_output_keeps_the_prefixes_a_concord_is_guarded_by():
    """Every chemical_outputs class should write the prefixes in CONCORDS_JOINING_ONE_PER_CLIQUE.

    src/model/glom_edges.py reads from the finished cliques which of them hold such a prefix, to explain a pair
    glom_without_joining_two() refused. A class that dropped it on output would make babel-inchikey-audit raise on a
    correct build."""
    config = get_config()
    toolkit = get_biolink_model_toolkit(config["biolink_version"])
    extra = extra_prefixes_from_config("chemical_extra_prefixes_by_biolink_class")
    dropped = [
        (cls, prefix)
        for cls in (f"biolink:{name.removesuffix('.txt')}" for name in config["chemical_outputs"])
        for prefix in CONCORDS_JOINING_ONE_PER_CLIQUE.values()
        if prefix not in toolkit.get_element(cls).id_prefixes + extra(cls)
    ]
    assert dropped == []


@pytest.mark.unit
def test_protein_map_keeps_drugbank_only():
    """The protein pipeline should exempt DRUGBANK for Protein and nothing else."""
    assert get_config()["protein_extra_prefixes_by_biolink_class"] == {PROTEIN: [DRUGBANK]}, (
        "adding a prefix here overrides Biolink; say why in config.yaml first, with the issue that removes it"
    )


# NO HARD-CODED LISTS

# extra_prefixes=[UMLS] in leftover_umls.py is the one deliberate exception: that compendium is UMLS CUIs by definition,
# typed into classes some of which register no prefix at all, so it is not a temporary exemption (see config.yaml,
# above disease_extra_prefixes_by_biolink_class).
HARD_CODED_ALLOWED = {"leftover_umls.py"}


@pytest.mark.unit
def test_no_pipeline_hard_codes_an_extra_prefixes_list():
    """No compendium builder should pass a literal list as extra_prefixes or return one from extra_prefixes_for,
    since a list in Python escapes both the config review and the stale-entry test below. Comment lines are skipped:
    publications.py explains in one what a PMCID: spelling would need."""
    literal = re.compile(r"extra_prefixes(_for)?\s*=\s*(lambda[^\n]*)?\[")
    offenders = [
        f"{path.name}:{number}"
        for path in sorted((get_repo_root() / "src" / "createcompendia").rglob("*.py"))
        if path.name not in HARD_CODED_ALLOWED
        for number, line in enumerate(path.read_text().splitlines(), start=1)
        if not line.lstrip().startswith("#") and literal.search(line)
    ]
    assert offenders == [], "move these lists into a <pipeline>_extra_prefixes_by_biolink_class map in config.yaml"


# STALE ENTRIES


@pytest.mark.unit
@pytest.mark.parametrize("config_key", _extra_prefix_keys())
def test_no_entry_is_already_registered_in_biolink(config_key, no_network):
    """Every exempted prefix should still be unregistered for its class in the pinned biolink_version, and every class
    should be one Biolink knows. When a biolink_version bump registers one, this fails and names the entry to delete:
    a stale entry is not harmless, since an extra prefix is ordered after the registered ones and so can never lead
    its clique. The comparison ignores case, as NodeFactory.create_node() does (#1061)."""
    toolkit = get_biolink_model_toolkit(get_config()["biolink_version"])
    stale = []
    for biolink_class, prefixes in get_config()[config_key].items():
        element = toolkit.get_element(biolink_class)
        assert element is not None, f"{config_key}: {biolink_class} is not a class in the Biolink Model"
        registered = {p.upper() for p in element.id_prefixes or []}
        stale += [f"{biolink_class}: {p}" for p in prefixes if p.upper() in registered]
    assert stale == [], f"Biolink now registers these, so delete them from config.yaml: {config_key}"
