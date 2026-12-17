"""Tests that a rule declares, as ``params:``, the config.yaml values that the Python it runs reads for itself.

Snakemake reruns a rule when its params change, but not when a value that Python looks up with get_config() does, so
without the param a local build that reuses its outputs silently keeps the old result (#1299). The rules come from the
real Snakefile, loaded through Snakemake, so these check the params Snakemake will compare rather than the text of the
snakefiles. ``<pipeline>_unique_prefixes`` has its own test, in tests/babel_utils/test_unique_prefixes_from_config.py.
"""

import json
import re

import pytest
from snakemake.api import SnakemakeApi
from snakemake.settings.types import ConfigSettings, OutputSettings, ResourceSettings

import src.util
from src.babel_utils import write_compendium
from src.categories import CHEMICAL_ENTITY
from src.snakefiles.util import WRITE_COMPENDIUM_CONFIG_KEYS, get_write_compendium_config
from src.util import get_config, get_repo_root

pytestmark = pytest.mark.unit

REPO_ROOT = get_repo_root()

# Where files are read and written. These reach a rule through its input and output paths, so they need no param.
PATH_KEYS = {"download_directory", "input_directory", "intermediate_directory", "output_directory"}

DUMP_RULES_SNAKEFILE = f"""
import json

include: "{REPO_ROOT / "Snakefile"}"

with open("rules.json", "w") as f:
    json.dump(
        {{
            r.name: {{"output": [str(path) for path in r.output], "params": dict(r.params.items())}}
            for r in workflow.rules
        }},
        f,
        default=str,
    )
"""


@pytest.fixture(scope="module")
def rules(tmp_path_factory):
    """Every rule in the real Snakefile, as {name: {"output": [path], "params": {name: value}}}."""
    workdir = tmp_path_factory.mktemp("rules")
    # The Snakefile's `configfile:` is read relative to the directory Snakemake runs in.
    (workdir / "config.yaml").symlink_to(REPO_ROOT / "config.yaml")
    snakefile = workdir / "Snakefile"
    snakefile.write_text(DUMP_RULES_SNAKEFILE)
    with pytest.MonkeyPatch.context() as monkeypatch:
        monkeypatch.chdir(workdir)
        with SnakemakeApi(OutputSettings(quiet={"all"})) as api:
            api.workflow(
                resource_settings=ResourceSettings(),
                config_settings=ConfigSettings(),
                snakefile=snakefile,
                workdir=workdir,
            ).list_rules()
    return json.loads((workdir / "rules.json").read_text())


# CHEMICALS


def test_chemical_compendia_declares_every_config_value_chemicals_py_reads(rules):
    """Should find each value that src/createcompendia/chemicals.py reads among the params of chemical_compendia.

    build_compendia() and create_typed_sets() both read chemical_type_order. A new read in chemicals.py fails here
    until chemical_compendia declares it; if another rule is the one that runs it, check that rule instead.
    """
    source = (REPO_ROOT / "src" / "createcompendia" / "chemicals.py").read_text()
    keys = set(re.findall(r'get_config\(\)\["(\w+)"\]', source)) - PATH_KEYS
    assert "chemical_type_order" in keys
    declared = list(rules["chemical_compendia"]["params"].values())
    assert [key for key in sorted(keys) if get_config()[key] not in declared] == []


# SETTINGS write_compendium() READS


def test_every_rule_that_writes_a_compendium_declares_what_write_compendium_reads(rules):
    """Should find write_compendium()'s settings among the params of every rule that writes to compendia/."""
    compendia_dir = get_config()["output_directory"] + "/compendia/"
    writers = {name for name, rule in rules.items() if any(path.startswith(compendia_dir) for path in rule["output"])}
    assert {"chemical_compendia", "disease_compendia", "leftover_umls", "generate_pubmed_compendia"} <= writers
    expected = get_write_compendium_config(get_config())
    undeclared = {
        name: missing
        for name in writers
        if (missing := [key for key, value in expected.items() if rules[name]["params"].get(key) != value])
    }
    assert undeclared == {}


class _RecordingConfig(dict):
    """A config that remembers which of its top-level keys were read."""

    def __init__(self, config):
        super().__init__(config)
        self.read = set()

    def __getitem__(self, key):
        self.read.add(key)
        return super().__getitem__(key)

    def get(self, key, default=None):
        self.read.add(key)
        return super().get(key, default)


def test_write_compendium_config_keys_are_the_ones_write_compendium_reads(tmp_path, monkeypatch):
    """Should list exactly the config.yaml keys, other than directories, that writing a compendium reads.

    Runs the real write_compendium() and the factories it builds over one clique. A key it starts to read has to be
    added to WRITE_COMPENDIUM_CONFIG_KEYS, which adds it to every rule's param, and one it stops reading removed.
    """
    downloads = tmp_path / "downloads"
    config = _RecordingConfig(
        {**get_config(), "download_directory": str(downloads), "output_directory": str(tmp_path / "outputs")}
    )
    for common_files in get_config()["common"].values():
        for common_file in common_files:
            path = downloads / "common" / common_file
            path.parent.mkdir(parents=True, exist_ok=True)
            path.touch()
    icrdf = tmp_path / "icRDF.tsv"
    icrdf.write_text("http://purl.obolibrary.org/obo/CHEBI_15377\t50.0\n")
    monkeypatch.setattr(src.util, "config_yaml", config)

    write_compendium([], [["CHEBI:15377"]], "Test.txt", CHEMICAL_ENTITY, {}, icrdf_filename=str(icrdf))

    assert (tmp_path / "outputs" / "compendia" / "Test.txt").read_text().count("\n") == 1
    assert config.read - PATH_KEYS == set(WRITE_COMPENDIUM_CONFIG_KEYS)
