"""Tests for the config.yaml maps that let a pipeline ship a prefix Biolink does not register for a clique's class.

Every pipeline that needs such an exemption names it in a ``<pipeline>_extra_prefixes_by_biolink_class`` map in
config.yaml, read through ``extra_prefixes_from_config()`` (src/utils/extra_prefixes.py); the rationale for the whole
family is the comment above ``disease_extra_prefixes_by_biolink_class``. write_compendium() takes the map's key rather
than a list (tests/babel_utils/test_extra_prefixes_config_key.py). These tests check the reader, pin the maps that have
no pipeline-specific test of their own, keep hard-coded lists from coming back, and -- the network test --
fail when Biolink starts registering a prefix a map still exempts (#1061). The disease and process maps' own pins and
wiring tests are in tests/createcompendia/test_diseasephenotype.py and test_processactivitypathway.py.
"""

import re

import pytest

from src.categories import DRUG, PROTEIN
from src.prefixes import DRUGBANK, RXCUI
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
def test_chemical_map_keeps_rxcui_for_every_output_but_drug():
    """Every chemical_outputs class except Drug should list RXCUI and nothing else: Biolink registers RXCUI for Drug
    only, and registers MESH and UNII for Drug already. Any other entry overrides Biolink without a reason on record."""
    output_classes = {f"biolink:{name.removesuffix('.txt')}" for name in get_config()["chemical_outputs"]}
    expected = {cls: [RXCUI] for cls in output_classes - {DRUG}}

    assert get_config()["chemical_extra_prefixes_by_biolink_class"] == expected, (
        "adding a prefix here overrides Biolink; say why in config.yaml first, with the issue that removes it"
    )


@pytest.mark.unit
def test_protein_map_keeps_drugbank_only():
    """The protein pipeline should exempt DRUGBANK for Protein and nothing else."""
    assert get_config()["protein_extra_prefixes_by_biolink_class"] == {PROTEIN: [DRUGBANK]}, (
        "adding a prefix here overrides Biolink; say why in config.yaml first, with the issue that removes it"
    )


# NO HARD-CODED LISTS

# write_compendium() and write_typed_compendia() take a config key and no list, so a temporary exemption can only be
# added in config.yaml. Two ways round that are left, and these tests close them: keep_prefix_in_every_class, which
# leftover UMLS needs and nothing else should use, and calling NodeFactory.create_node() with a list directly.
#
# Leftover UMLS is the one deliberate exception to both: that compendium is UMLS CUIs by definition, typed into classes
# some of which register no prefix at all, so UMLS is not a temporary exemption (see config.yaml, above
# disease_extra_prefixes_by_biolink_class). Its preflight calls create_node(extra_prefixes=[UMLS]) too.
LEFTOVER_UMLS = "src/createcompendia/leftover_umls.py"


def _code_lines(pattern, skip):
    """Yield "path:line" for each non-comment line under src/ that matches `pattern`, outside the files in `skip`."""
    root = get_repo_root()
    for path in sorted((root / "src").rglob("*.py")):
        relative = path.relative_to(root).as_posix()
        if relative in skip:
            continue
        for number, line in enumerate(path.read_text().splitlines(), start=1):
            if not line.lstrip().startswith("#") and pattern.search(line):
                yield f"{relative}:{number}"


@pytest.mark.unit
def test_only_leftover_umls_keeps_a_prefix_in_every_class():
    """keep_prefix_in_every_class keeps a prefix in every class with no config entry and no stale-entry test, so
    only leftover UMLS should pass it. src/babel_utils.py, which defines it, is skipped."""
    callers = list(_code_lines(re.compile(r"keep_prefix_in_every_class\s*="), skip={"src/babel_utils.py"}))
    assert callers, f"{LEFTOVER_UMLS} should pass keep_prefix_in_every_class=UMLS"
    assert all(caller.startswith(f"{LEFTOVER_UMLS}:") for caller in callers), (
        f"only leftover UMLS may keep a prefix in every class; a temporary exemption belongs in a "
        f"<pipeline>_extra_prefixes_by_biolink_class map in config.yaml: {callers}"
    )


@pytest.mark.unit
def test_no_code_passes_a_literal_extra_prefixes_list():
    """Nothing under src/ but leftover UMLS should pass a non-empty literal list as extra_prefixes (i.e. to
    NodeFactory.create_node(), the only function left that takes one), since a list in Python escapes both the
    config review and the stale-entry test below. Comment lines are skipped."""
    literal = re.compile(r"extra_prefixes\s*=\s*\[\s*[^\]\s]")
    offenders = list(_code_lines(literal, skip={LEFTOVER_UMLS}))
    assert offenders == [], "move these lists into a <pipeline>_extra_prefixes_by_biolink_class map in config.yaml"


# STALE ENTRIES


@pytest.mark.network
@pytest.mark.parametrize("config_key", _extra_prefix_keys())
def test_no_entry_is_already_registered_in_biolink(config_key):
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
