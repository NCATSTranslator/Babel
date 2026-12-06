"""Tests for config overlays (src/utils/config_overlay.py) and the checked-in config/level-0.yaml overlay."""

import pytest
import yaml

import src.util
from src.snakefiles.util import PYTHON_READ_DIRECTORY_KEYS, find_config_mismatches
from src.util import get_config, get_repo_root
from src.utils.config_overlay import CONFIG_OVERLAY_ENV, deep_merge, load_config_overlay

LEVEL_0_OVERLAY = get_repo_root() / "config" / "level-0.yaml"


@pytest.fixture
def uncached_config(monkeypatch):
    """Make get_config() read its files again inside the test, and again after it."""
    monkeypatch.setattr(src.util, "config_yaml", None)
    yield
    # monkeypatch restores the cached value from before the test, so later tests never see an overlaid config.


@pytest.mark.unit
def test_deep_merge_merges_mappings_and_replaces_everything_else():
    base = {"umls": {"subset": "full", "other": 1}, "ids": ["A", "B"], "kept": True}
    overlay = {"umls": {"subset": "level-0"}, "ids": ["C"], "added": "x"}

    assert deep_merge(base, overlay) == {
        "umls": {"subset": "level-0", "other": 1},
        "ids": ["C"],  # A list is replaced, never appended to.
        "kept": True,
        "added": "x",
    }
    # Neither argument is changed, including the nested mapping.
    assert base == {"umls": {"subset": "full", "other": 1}, "ids": ["A", "B"], "kept": True}
    assert overlay == {"umls": {"subset": "level-0"}, "ids": ["C"], "added": "x"}


@pytest.mark.unit
def test_load_config_overlay_is_empty_without_the_variable(monkeypatch):
    monkeypatch.delenv(CONFIG_OVERLAY_ENV, raising=False)
    assert load_config_overlay() == {}
    # An empty value is how a shell unsets a variable for one command.
    monkeypatch.setenv(CONFIG_OVERLAY_ENV, "")
    assert load_config_overlay() == {}


@pytest.mark.unit
def test_load_config_overlay_raises_for_a_missing_file(monkeypatch, tmp_path):
    # Falling back to the main configuration would send a variant build into the main build's directories.
    monkeypatch.setenv(CONFIG_OVERLAY_ENV, str(tmp_path / "missing.yaml"))
    with pytest.raises(FileNotFoundError, match="missing.yaml"):
        load_config_overlay()


@pytest.mark.unit
@pytest.mark.parametrize("content", ["", "- a\n- b\n", "just a string\n"])
def test_load_config_overlay_raises_unless_the_file_is_a_mapping(monkeypatch, tmp_path, content):
    overlay = tmp_path / "overlay.yaml"
    overlay.write_text(content)
    monkeypatch.setenv(CONFIG_OVERLAY_ENV, str(overlay))
    with pytest.raises(ValueError, match="must be a YAML mapping"):
        load_config_overlay()


@pytest.mark.unit
def test_get_config_merges_the_overlay(monkeypatch, tmp_path, uncached_config):
    overlay = tmp_path / "overlay.yaml"
    overlay.write_text("output_directory: elsewhere\numls:\n  subset: level-0\n")
    monkeypatch.setenv(CONFIG_OVERLAY_ENV, str(overlay))

    config = get_config()

    assert config["output_directory"] == "elsewhere"
    assert config["umls"]["subset"] == "level-0"
    # Keys the overlay doesn't name keep config.yaml's value.
    assert config["download_directory"] == "babel_downloads"


@pytest.mark.unit
def test_get_config_without_an_overlay_is_config_yaml(monkeypatch, uncached_config):
    monkeypatch.delenv(CONFIG_OVERLAY_ENV, raising=False)
    assert get_config() == yaml.safe_load((get_repo_root() / "config.yaml").read_text())


@pytest.mark.unit
def test_find_config_mismatches_names_each_directory_that_differs():
    python_config = {key: f"python/{key}" for key in PYTHON_READ_DIRECTORY_KEYS}
    assert find_config_mismatches(dict(python_config), python_config) == []

    snakemake_config = {**python_config, "output_directory": "moved"}
    assert find_config_mismatches(snakemake_config, python_config) == [
        ("output_directory", "moved", "python/output_directory")
    ]


@pytest.mark.unit
def test_level_0_overlay_selects_level_0_and_moves_every_directory_it_writes_to():
    base = yaml.safe_load((get_repo_root() / "config.yaml").read_text())
    overlay = yaml.safe_load(LEVEL_0_OVERLAY.read_text())

    assert overlay["umls"]["subset"] == "level-0"
    # A Level 0 build that shared any of these with the full build would read or overwrite the full build's
    # files. input_directory is the checked-in input_data/, which both builds read and neither writes.
    for key in set(PYTHON_READ_DIRECTORY_KEYS) - {"input_directory"}:
        assert overlay[key] != base[key], key
    assert "input_directory" not in overlay
    # The same nesting as config.yaml, which babel-seed-variant and the hard-coded "intermediate" in older
    # tooling both assume.
    assert overlay["intermediate_directory"] == overlay["output_directory"] + "/intermediate"
    assert overlay["tmp_directory"] == overlay["download_directory"] + "/tmp"


@pytest.mark.unit
def test_level_0_overlay_only_sets_keys_config_yaml_has():
    # A misspelt key would be merged in and then ignored, leaving the build on config.yaml's value.
    base = yaml.safe_load((get_repo_root() / "config.yaml").read_text())
    overlay = yaml.safe_load(LEVEL_0_OVERLAY.read_text())

    def unknown_keys(overlay_part, base_part, path=""):
        for key, value in overlay_part.items():
            if key not in base_part:
                yield path + key
            elif isinstance(value, dict):
                yield from unknown_keys(value, base_part[key], f"{path}{key}.")

    assert list(unknown_keys(overlay, base)) == []


@pytest.mark.unit
def test_only_the_top_level_snakefile_declares_a_configfile():
    # A `configfile:` in an included snakefile is merged after the overlay and lays config.yaml back over it.
    offenders = [
        path.name
        for path in (get_repo_root() / "src" / "snakefiles").glob("*.snakefile")
        if any(line.lstrip().startswith("configfile:") for line in path.read_text().splitlines())
    ]
    assert offenders == []
