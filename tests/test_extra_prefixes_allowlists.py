"""The ``*_extra_prefixes_by_biolink_class`` allowlists in ``config.yaml`` must not outlive their reason.

Each map lists, per Biolink class, prefixes a pipeline ships although the Biolink Model doesn't register
them for that class: ``write_compendium()`` would otherwise drop them after ``glom()`` had already merged on
them. Every entry is temporary. Once Biolink registers the prefix, the entry no longer does anything, and
it does harm: an extra prefix is appended after the registered ones, so it can never lead its clique.
These tests read the Biolink Model vendored in ``input_data/biolink_model/``, so they fail on the pull
request that moves ``biolink_version`` to a model registering one, which is when the entry should go.

Every map in ``config.yaml`` whose key ends ``_extra_prefixes_by_biolink_class`` is read, so a pipeline that
moves its list there is covered without changing this file. Lists still passed from Python (chemicals,
protein, macromolecular complex, publications, leftover UMLS, GTDB) are out of reach until they move.
"""

import pytest

from src.util import get_biolink_model_toolkit, get_config

ALLOWLIST_SUFFIX = "_extra_prefixes_by_biolink_class"
ALLOWLISTS = {key: value for key, value in get_config().items() if key.endswith(ALLOWLIST_SUFFIX)}
ENTRIES = [
    pytest.param(key, biolink_class, prefix, id=f"{key}:{biolink_class}:{prefix}")
    for key, by_class in ALLOWLISTS.items()
    for biolink_class, prefixes in by_class.items()
    for prefix in prefixes
]
CLASSES = [
    pytest.param(key, biolink_class, id=f"{key}:{biolink_class}")
    for key, by_class in ALLOWLISTS.items()
    for biolink_class in by_class
]


@pytest.fixture(scope="module")
def toolkit():
    return get_biolink_model_toolkit(get_config()["biolink_version"])


@pytest.mark.unit
def test_allowlists_are_found():
    """Both maps in config.yaml today should be found, so a renamed key can't leave these tests checking nothing."""
    assert {"disease_extra_prefixes_by_biolink_class", "process_extra_prefixes_by_biolink_class"} <= set(ALLOWLISTS)


@pytest.mark.unit
@pytest.mark.parametrize(("allowlist", "biolink_class", "prefix"), ENTRIES)
def test_allowlisted_prefix_is_still_unregistered(toolkit, allowlist, biolink_class, prefix):
    """An allowlisted prefix should still be missing from its class's id_prefixes in the configured model."""
    element = toolkit.get_element(biolink_class)
    if element is None:
        pytest.skip(f"{biolink_class} is not a Biolink class; test_allowlist_keys_are_biolink_classes reports it")
    registered = element.id_prefixes
    assert prefix not in registered, (
        f"Biolink Model {get_config()['biolink_version']} registers {prefix} for {biolink_class}, so delete it from "
        f"config.yaml: {allowlist}[{biolink_class}] -- left there, it only stops {prefix} leading a clique -- and "
        "close the issue its comment names."
    )


@pytest.mark.unit
@pytest.mark.parametrize(("allowlist", "biolink_class"), CLASSES)
def test_allowlist_keys_are_biolink_classes(toolkit, allowlist, biolink_class):
    """Each key should be a class the model knows, written as its mapped URI, so a typo can't allowlist nothing."""
    element = toolkit.get_element(biolink_class)
    assert element is not None, f"config.yaml: {allowlist} names {biolink_class}, which the Biolink Model doesn't have"
    assert element["class_uri"] == biolink_class, (
        f"config.yaml: {allowlist} should name {element['class_uri']}, not {biolink_class}"
    )
