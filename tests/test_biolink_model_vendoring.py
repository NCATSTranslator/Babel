"""Tests for the Biolink Model copy vendored in ``input_data/biolink_model/`` (``src/utils/biolink_model.py``).

The unit tests keep the copy consistent with ``config.yaml`` and readable by the installed bmt, offline.
The network tests check it against GitHub, and fail when Biolink or bmt has published a newer release
than the one Babel uses. Those two are reminders to upgrade between builds, not faults, and the failure
message says how (``docs/tools/BiolinkModel.md``).
"""

import hashlib
import importlib.metadata
import re

import pytest
import requests
from packaging.version import Version

from src.categories import PUBLICATION
from src.util import get_biolink_model_toolkit, get_biolink_prefix_map, get_config
from src.utils.biolink_model import (
    HTTP_TIMEOUT_SECONDS,
    VENDORED_FILES,
    fetch_biolink_model_files,
    fetch_commit_for_ref,
    fetch_latest_release,
    raw_github_url,
    read_manifest,
    set_config_biolink_version,
    sha256_of,
    unvendored_imports,
    vendored_biolink_file,
    vendored_directory,
)

MANIFEST = read_manifest()
REFRESH_HINT = "uv run babel-refresh-biolink-model <version>"


# THE VENDORED COPY


@pytest.mark.unit
def test_config_biolink_version_is_vendored():
    """config.yaml's biolink_version is the vendored version, so a build never fetches the model."""
    assert MANIFEST is not None, f"No manifest in {vendored_directory()}; run `{REFRESH_HINT}`."
    assert MANIFEST["biolink_version"] == get_config()["biolink_version"], (
        f"config.yaml asks for Biolink Model {get_config()['biolink_version']} but {vendored_directory()} holds "
        f"{MANIFEST['biolink_version']}. Change the version with `{REFRESH_HINT}`, which updates both."
    )


@pytest.mark.unit
@pytest.mark.parametrize("filename", sorted(VENDORED_FILES))
def test_vendored_file_matches_manifest(filename):
    """Each vendored file is the one the refresh wrote: the files aren't edited by hand."""
    assert MANIFEST["files"][filename]["path"] == VENDORED_FILES[filename]
    assert sha256_of(vendored_directory() / filename) == MANIFEST["files"][filename]["sha256"], (
        f"{filename} no longer matches manifest.yaml; restore it with `{REFRESH_HINT}`."
    )


@pytest.mark.unit
def test_vendored_schema_imports_are_all_vendored():
    """linkml resolves a schema's imports beside it, so every one must be vendored to load offline."""
    assert unvendored_imports() == []


@pytest.mark.unit
def test_installed_bmt_reads_vendored_model_offline(no_network):
    """The installed bmt builds a Toolkit from the vendored files without the network.

    This is the check that bmt and the Biolink Model are still in step: a bmt upgrade that can't read the
    vendored model, or a model the locked bmt can't read, fails here on the pull request that makes it.
    ``__wrapped__`` skips get_biolink_model_toolkit()'s cache, which an earlier test may have filled.
    """
    toolkit = get_biolink_model_toolkit.__wrapped__(get_config()["biolink_version"])
    assert toolkit.get_element(PUBLICATION).id_prefixes[0] == "PMID"


@pytest.mark.unit
def test_prefix_map_reads_vendored_copy_offline(no_network):
    assert get_biolink_prefix_map().expand("PMID:1") == "http://www.ncbi.nlm.nih.gov/pubmed/1"


@pytest.mark.unit
def test_other_versions_are_not_served_from_the_vendored_copy():
    assert vendored_biolink_file("biolink-model.yaml", MANIFEST["biolink_version"]) is not None
    assert vendored_biolink_file("biolink-model.yaml", "0.0.0") is None
    with pytest.raises(ValueError, match="not a vendored Biolink Model file"):
        vendored_biolink_file("class_prefixes.yaml", MANIFEST["biolink_version"])


# THE REFRESH TOOL'S PIECES


@pytest.mark.unit
def test_set_config_biolink_version_keeps_the_rest_of_the_file(tmp_path):
    config = tmp_path / "config.yaml"
    config.write_text('# Versions\nbiolink_version: "4.4.3" # note\numls_version: "2026AA"\n')
    set_config_biolink_version(config, "4.4.6")
    assert config.read_text() == '# Versions\nbiolink_version: "4.4.6" # note\numls_version: "2026AA"\n'


@pytest.mark.unit
def test_set_config_biolink_version_fails_without_the_line(tmp_path):
    config = tmp_path / "config.yaml"
    config.write_text('umls_version: "2026AA"\n')
    with pytest.raises(RuntimeError, match="no biolink_version line"):
        set_config_biolink_version(config, "4.4.6")


@pytest.mark.unit
def test_unvendored_imports_finds_a_missing_import(tmp_path):
    for filename in VENDORED_FILES:
        (tmp_path / filename).write_text("")
    (tmp_path / "biolink-model.yaml").write_text("imports:\n  - linkml:types\n  - attributes\n  - extras\n")
    (tmp_path / "attributes.yaml").write_text("imports:\n  - linkml:types\n")
    assert unvendored_imports(tmp_path) == ["extras"]


@pytest.mark.unit
def test_refresh_refuses_pre_4_releases(tmp_path):
    with pytest.raises(ValueError, match="predates 4.0.0"):
        fetch_biolink_model_files("3.6.0", tmp_path)


# AGAINST GITHUB AND PYPI


@pytest.mark.network
def test_vendored_files_match_github():
    """The vendored files are what the release's tag serves, and the tag still names the recorded commit."""
    ref = MANIFEST["ref"]
    commit, _ = fetch_commit_for_ref(ref)
    assert commit == MANIFEST["commit"], f"Biolink Model's {ref} tag has moved; `{REFRESH_HINT}`."
    for filename, entry in MANIFEST["files"].items():
        response = requests.get(raw_github_url(ref, entry["path"]), timeout=HTTP_TIMEOUT_SECONDS)
        response.raise_for_status()
        assert sha256_of(vendored_directory() / filename) == hashlib.sha256(response.content).hexdigest()


def _day(timestamp: str | None) -> str:
    """The date part of a GitHub or PyPI ISO-8601 timestamp, for a failure message."""
    return timestamp[:10] if timestamp else "unknown"


@pytest.mark.network
def test_vendored_biolink_model_is_latest_release():
    """Fails as soon as Biolink publishes a release newer than the vendored one, so Babel keeps up.

    A vendored commit has no release number, so it counts as current if it was committed no earlier than the
    latest release was published.
    """
    latest, latest_released_at = fetch_latest_release()
    vendored = MANIFEST["biolink_version"]
    if re.fullmatch(r"[0-9a-f]{40}", vendored):
        current = MANIFEST["committed_at"] >= latest_released_at
        vendored_description = f"commit {vendored[:7]} (committed {_day(MANIFEST['committed_at'])})"
    else:
        current = Version(vendored) >= Version(latest)
        vendored_description = f"{vendored} (released {_day(MANIFEST.get('released_at'))})"
    assert current, (
        f"Biolink Model {latest} was released on {_day(latest_released_at)}, and Babel vendors {vendored_description}. "
        f"Move to it with `uv run babel-refresh-biolink-model {latest}`, then fix what the unit tests report."
    )


@pytest.mark.network
def test_bmt_is_latest_release():
    """Fails as soon as bmt publishes a release newer than the locked one; bmt follows the Biolink Model."""
    response = requests.get("https://pypi.org/pypi/bmt/json", timeout=HTTP_TIMEOUT_SECONDS)
    response.raise_for_status()
    info = response.json()
    latest = Version(info["info"]["version"])
    installed = Version(importlib.metadata.version("bmt"))

    def uploaded(version):
        files = info["releases"].get(str(version)) or [{}]
        return _day(files[0].get("upload_time_iso_8601"))

    assert installed >= latest, (
        f"bmt {latest} was released on {uploaded(latest)}, and uv.lock has {installed} (released "
        f"{uploaded(installed)}). Upgrade with `uv lock --upgrade-package bmt`, then run "
        "the unit tests (test_installed_bmt_reads_vendored_model_offline checks it reads the vendored model)."
    )
