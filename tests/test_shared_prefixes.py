"""Checks that every prefix more than one pipeline writes is documented and has a partitioning test.

A prefix in two `*_ids` lists in config.yaml is split between pipelines, and "two compendia must never share an
identifier" then holds only while the two subsets stay apart (docs/sources/CrossPipelineVocabularies.md). These tests
fail when a prefix becomes shared without anyone writing down how it is split, or without the pipeline test that checks
the split (tests/pipeline/test_vocabulary_partitioning.py). They live here rather than under tests/pipeline/ because
nothing in that directory runs in CI (tests/AGENTS.md).
"""

import re
from collections import defaultdict

import pytest

from src.snakefiles.util import ID_PREFIX_LISTS
from src.util import get_config
from tests.conftest import REPO_ROOT
from tests.pipeline.conftest import VOCABULARY_REGISTRY

pytestmark = pytest.mark.unit

SHARED_PREFIXES_DOC = REPO_ROOT / "docs" / "sources" / "CrossPipelineVocabularies.md"
SHARED_PREFIXES_HEADING = "## Which vocabularies, and how each is split"

# Shared prefixes that test_vocabulary_partitioning.py does not cover yet, each with the issue that adds it. An
# entry here is a gap, not an exemption: remove it when the prefix is registered in VOCABULARY_REGISTRY.
SHARED_PREFIXES_WITHOUT_A_PARTITIONING_TEST = {
    # Gene and protein both write ids/ENSEMBL from the same BioMart downloads; a fixture needs those downloads.
    "ENSEMBL": "https://github.com/NCATSTranslator/Babel/issues/1248",
}


def shared_prefixes():
    """Map each prefix in more than one config.yaml `*_ids` list to the pipelines that write it.

    A pipeline is named by its `*_ids` key less the suffix ("chemical", where its directory is "chemicals"), as the
    page's own snippet for regenerating the table prints it.
    """
    config = get_config()
    pipelines = defaultdict(list)
    for config_key in ID_PREFIX_LISTS:
        for prefix in config[config_key]:
            pipelines[prefix].append(config_key.removesuffix("_ids"))
    return {prefix: sorted(dirs) for prefix, dirs in pipelines.items() if len(dirs) > 1}


def documented_shared_prefixes():
    """Map each prefix in CrossPipelineVocabularies.md's table of shared prefixes to the pipelines its row names."""
    text = SHARED_PREFIXES_DOC.read_text(encoding="utf-8")
    start = text.index(SHARED_PREFIXES_HEADING) + len(SHARED_PREFIXES_HEADING)
    end = text.find("\n## ", start)
    rows = re.findall(r"^\|\s*`([^`]+)`\s*\|([^|]+)\|", text[start:end], flags=re.MULTILINE)
    return {prefix: sorted(name.strip() for name in pipelines.split(",")) for prefix, pipelines in rows}


def test_some_prefixes_are_shared():
    """config.yaml should have shared prefixes at all, or the tests below pass on an empty set. UMLS and MESH are
    the two that the build's ownership rule exists for."""
    assert {"UMLS", "MESH"} <= shared_prefixes().keys()


def test_every_shared_prefix_is_documented_with_its_pipelines():
    """CrossPipelineVocabularies.md's table should list exactly the shared prefixes, each with the pipelines that write
    it, so adding a prefix to a second `*_ids` list means saying how the two subsets are kept apart."""
    assert documented_shared_prefixes() == shared_prefixes()


def test_every_shared_prefix_has_a_partitioning_test():
    """Every shared prefix should be in VOCABULARY_REGISTRY, which is what puts it under
    test_no_id_in_multiple_compendia, or be listed above with the issue that will add it."""
    untested = shared_prefixes().keys() - VOCABULARY_REGISTRY.keys()
    assert untested == SHARED_PREFIXES_WITHOUT_A_PARTITIONING_TEST.keys()


def test_gaps_in_the_partitioning_test_name_an_issue_and_are_still_gaps():
    """A listed gap should name a Babel issue, and should not also be registered: once a prefix is in
    VOCABULARY_REGISTRY its entry here is stale."""
    for prefix, issue in SHARED_PREFIXES_WITHOUT_A_PARTITIONING_TEST.items():
        assert re.fullmatch(r"https://github\.com/NCATSTranslator/Babel/issues/\d+", issue), prefix
        assert prefix not in VOCABULARY_REGISTRY, f"{prefix} is registered now; remove it from the gap list"
