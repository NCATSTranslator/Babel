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
