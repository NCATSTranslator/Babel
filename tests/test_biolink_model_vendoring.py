"""Tests for the Biolink Model copy vendored in ``input_data/biolink_model/`` (``src/utils/biolink_model.py``).

The unit tests keep the copy consistent with ``config.yaml`` and readable by the installed bmt, offline.
The network tests check it against GitHub, and fail when Biolink or bmt has published a newer release
than the one Babel uses. Those two are reminders to upgrade between builds, not faults, and the failure
message says how (``docs/tools/RefreshBiolinkModel.md``).
"""

import hashlib
import importlib.metadata
import json
import subprocess

import pytest
import requests
from packaging.version import Version

import src.util
import src.utils.biolink_model as biolink_model
from src.categories import PUBLICATION
from src.util import GIT_SHA_RE, get_biolink_model_toolkit, get_biolink_prefix_map, get_config
from src.utils.biolink_model import (
    HTTP_TIMEOUT_SECONDS,
    VENDORED_FILES,
    fetch_biolink_model_files,
    fetch_commit_for_ref,
    fetch_github_api,
    fetch_latest_release,
    fetch_release_date,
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
    config.write_text('# Versions\nbiolink_version: "v4.4.3" # note\numls_version: "2026AA"\n')
    set_config_biolink_version(config, "v4.4.6")
    assert config.read_text() == '# Versions\nbiolink_version: "v4.4.6" # note\numls_version: "2026AA"\n'


@pytest.mark.unit
def test_set_config_biolink_version_fails_without_the_line(tmp_path):
    config = tmp_path / "config.yaml"
    config.write_text('umls_version: "2026AA"\n')
    with pytest.raises(RuntimeError, match="no biolink_version line"):
        set_config_biolink_version(config, "v4.4.6")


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
        fetch_biolink_model_files("v3.6.0", tmp_path)


# GITHUB LOOKUPS AND THE DOWNLOAD, WITH GH AND REQUESTS STUBBED

FAKE_COMMIT = "a" * 40


@pytest.fixture
def fake_gh(monkeypatch):
    """Answer ``gh api repos/biolink/biolink-model/<path>`` from a dict; a missing path is gh's 404."""
    answers = {}
    calls = []

    def run(args, **kwargs):
        assert args[:2] == ["gh", "api"]
        path = args[2].removeprefix(f"repos/{biolink_model.GITHUB_REPOSITORY}/")
        calls.append(path)
        if path not in answers:
            raise subprocess.CalledProcessError(1, args, stderr="gh: Not Found (HTTP 404)\n")
        return subprocess.CompletedProcess(args, 0, stdout=json.dumps(answers[path]), stderr="")

    monkeypatch.setattr(biolink_model.subprocess, "run", run)
    return answers, calls


@pytest.mark.unit
def test_fetch_github_api_reads_404_as_none(fake_gh):
    answers, _ = fake_gh
    answers["releases/latest"] = {"tag_name": "v9.9.9"}
    assert fetch_github_api("releases/latest") == {"tag_name": "v9.9.9"}
    assert fetch_github_api("releases/tags/v0.0.0") is None


@pytest.mark.unit
def test_fetch_github_api_surfaces_other_failures(monkeypatch):
    def rate_limited(args, **kwargs):
        raise subprocess.CalledProcessError(1, args, stderr="gh: API rate limit exceeded (HTTP 403)\n")

    monkeypatch.setattr(biolink_model.subprocess, "run", rate_limited)
    with pytest.raises(RuntimeError, match="rate limit exceeded"):
        fetch_github_api("releases/latest")

    def not_installed(args, **kwargs):
        raise FileNotFoundError("gh")

    monkeypatch.setattr(biolink_model.subprocess, "run", not_installed)
    with pytest.raises(RuntimeError, match="gh auth login"):
        fetch_github_api("releases/latest")


@pytest.mark.unit
def test_release_lookups(fake_gh):
    answers, calls = fake_gh
    answers["releases/tags/v9.9.9"] = {"published_at": "2030-01-02T03:04:05Z"}
    assert fetch_release_date("v9.9.9") == "2030-01-02T03:04:05Z"
    assert fetch_release_date("v9.9.8") is None  # a tag with no release
    calls.clear()
    assert fetch_release_date(FAKE_COMMIT) is None  # a commit has no release, so GitHub isn't asked
    assert calls == []
    with pytest.raises(RuntimeError, match="no tag or commit v0.0.0"):
        fetch_commit_for_ref("v0.0.0")


def _release(tag, published_at="2030-01-02T03:04:05Z", prerelease=False, draft=False):
    """The fields of a GitHub release that fetch_latest_release() reads."""
    return {"tag_name": tag, "published_at": published_at, "prerelease": prerelease, "draft": draft}


@pytest.mark.unit
@pytest.mark.parametrize(
    "not_a_release",
    [
        _release("v4.4.0-rc1"),  # as biolink-model published it: a release candidate not flagged as a pre-release
        _release("v4.2.0-rc.2"),  # the other way biolink-model has written one, also unflagged
        _release("v9.9.9", prerelease=True),
        _release("v9.9.9", published_at=None, draft=True),
        _release("deprecated-predicates"),  # a biolink-model release whose tag is not a version
    ],
    ids=["unflagged-rc1", "unflagged-rc.2", "flagged-prerelease", "draft", "tag-not-a-version"],
)
def test_latest_release_skips_what_is_not_a_final_release(fake_gh, not_a_release):
    answers, _ = fake_gh
    answers[biolink_model.RELEASES_PATH] = [not_a_release, _release("v4.1.6", "2024-03-05T23:21:52Z")]
    assert fetch_latest_release() == ("v4.1.6", "2024-03-05T23:21:52Z")


@pytest.mark.unit
def test_latest_release_is_the_highest_version(fake_gh):
    """Neither GitHub's order nor the order of the tags as strings decides which release is newest."""
    answers, _ = fake_gh
    answers[biolink_model.RELEASES_PATH] = [_release("v4.9.1"), _release("v4.10.0"), _release("v4.9.0")]
    assert fetch_latest_release()[0] == "v4.10.0"


@pytest.mark.unit
def test_latest_release_raises_if_there_is_none(fake_gh):
    answers, _ = fake_gh
    answers[biolink_model.RELEASES_PATH] = [_release("v4.4.0-rc1")]
    with pytest.raises(RuntimeError, match="no published release"):
        fetch_latest_release()


@pytest.fixture
def fake_downloads(monkeypatch, fake_gh):
    """Serve each vendored file from a dict keyed by its biolink-model path, recording the URLs asked for."""
    answers, _ = fake_gh
    answers["commits/v9.9.9"] = {"sha": FAKE_COMMIT, "commit": {"committer": {"date": "2030-01-01T00:00:00Z"}}}
    answers["releases/tags/v9.9.9"] = {"published_at": "2030-01-02T03:04:05Z"}
    contents = {path: f"{path}\n".encode() for path in VENDORED_FILES.values()}
    contents["biolink-model.yaml"] = b"imports:\n  - linkml:types\n  - attributes\n"
    contents["attributes.yaml"] = b"imports:\n  - linkml:types\n"
    urls = []

    class Response:
        def __init__(self, content):
            self.content = content

        def raise_for_status(self):
            pass

    def get(url, timeout):
        urls.append(url)
        return Response(contents[url.removeprefix(f"{biolink_model.RAW_BASE_URL}/{FAKE_COMMIT}/")])

    monkeypatch.setattr(biolink_model.requests, "get", get)
    return contents, urls


@pytest.mark.unit
def test_refresh_downloads_from_the_tags_commit_and_writes_the_manifest(fake_downloads, tmp_path):
    contents, urls = fake_downloads
    manifest = fetch_biolink_model_files("v9.9.9", tmp_path)

    assert all(url.startswith(f"{biolink_model.RAW_BASE_URL}/{FAKE_COMMIT}/") for url in urls)
    for filename, repository_path in VENDORED_FILES.items():
        assert (tmp_path / filename).read_bytes() == contents[repository_path]
    assert manifest == read_manifest(tmp_path)
    assert manifest["biolink_version"] == "v9.9.9"
    assert manifest["released_at"] == "2030-01-02T03:04:05Z"
    assert manifest["commit"] == FAKE_COMMIT
    assert manifest["committed_at"] == "2030-01-01T00:00:00Z"
    assert manifest["files"]["attributes.yaml"] == {
        "path": "attributes.yaml",
        "sha256": hashlib.sha256(contents["attributes.yaml"]).hexdigest(),
    }


@pytest.mark.unit
@pytest.mark.parametrize("failure", ["unvendored import", "failed download"])
def test_failed_refresh_leaves_the_existing_copy_alone(fake_downloads, tmp_path, failure):
    """New files beside the old manifest would be read as the old version, so a failure must change nothing."""
    contents, _ = fake_downloads
    fetch_biolink_model_files("v9.9.9", tmp_path)
    before = {path.name: path.read_bytes() for path in tmp_path.iterdir()}

    contents["biolink-model.yaml"] = b"imports:\n  - linkml:types\n  - attributes\n"
    if failure == "unvendored import":
        contents["biolink-model.yaml"] += b"  - extras\n"
        expected = pytest.raises(RuntimeError, match=r"imports \['extras'\]")
    else:
        contents["biolink-model.yaml"] += b"# changed\n"
        del contents[list(VENDORED_FILES.values())[-1]]  # the last file downloaded
        expected = pytest.raises(KeyError)
    with expected:
        fetch_biolink_model_files("v9.9.9", tmp_path)
    assert {path.name: path.read_bytes() for path in tmp_path.iterdir()} == before


@pytest.mark.unit
def test_unvendored_version_fetches_schema_and_predicate_map_at_its_own_tag(monkeypatch):
    """A version other than the vendored one comes from GitHub, its predicate map included: otherwise bmt
    would fetch that from its own LATEST_BIOLINK_RELEASE, whatever model the Toolkit is built from."""
    built = []
    monkeypatch.setattr(src.util, "Toolkit", lambda schema, predicate_map: built.append((schema, predicate_map)))
    get_biolink_model_toolkit.__wrapped__("v0.0.1")
    assert built == [
        (raw_github_url("v0.0.1", "biolink-model.yaml"), raw_github_url("v0.0.1", "predicate_mapping.yaml"))
    ]


@pytest.mark.unit
def test_vendored_version_builds_toolkit_from_the_vendored_files(monkeypatch):
    built = []
    monkeypatch.setattr(src.util, "Toolkit", lambda schema, predicate_map: built.append((schema, predicate_map)))
    get_biolink_model_toolkit.__wrapped__(MANIFEST["biolink_version"])
    assert built == [
        (str(vendored_directory() / "biolink-model.yaml"), str(vendored_directory() / "predicate_mapping.yaml"))
    ]


# AGAINST GITHUB AND PYPI


@pytest.mark.network
def test_vendored_files_match_github():
    """The vendored files are what the release's tag serves, and the tag still names the recorded commit."""
    ref = MANIFEST["biolink_version"]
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
    latest release's own commit. The release's publication date won't do: it is always later than its commit,
    so the release's own commit would count as out of date.
    """
    latest, latest_released_at = fetch_latest_release()
    vendored = MANIFEST["biolink_version"]
    if GIT_SHA_RE.fullmatch(vendored):
        _, latest_committed_at = fetch_commit_for_ref(latest)
        current = MANIFEST["committed_at"] >= latest_committed_at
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
