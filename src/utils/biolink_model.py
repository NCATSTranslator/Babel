"""The copy of the Biolink Model that Babel keeps in ``input_data/biolink_model/``.

Babel reads three files from the Biolink Model: ``biolink-model.yaml`` (for a bmt Toolkit), bmt's
``predicate_mapping.yaml`` (which the Toolkit loads too), and the Biolink prefix map (to turn IRIs into
CURIEs). Copies of all three, for ``config.yaml: biolink_version``, are committed in
``input_data/biolink_model/`` with the model's licence and a ``manifest.yaml`` recording where each came
from and its SHA-256. ``get_biolink_model_toolkit()`` and ``get_biolink_prefix_map()`` in ``src/util.py``
read those copies whenever the version asked for is the one vendored, so neither a build nor the unit
tests need raw.githubusercontent.com to be reachable. Any other version is still fetched from GitHub.

The files are vendored rather than read from the ``biolink-model`` PyPI package, although that package
ships the schema and the prefix maps. The package's version is whatever ``uv.lock`` resolves, and bmt
sets a floor on it (bmt 1.5.0 needs ``biolink-model>=4.4.4``), so it can't always be pinned to
``biolink_version``. A Git commit SHA, which ``biolink_version`` may be, is never on PyPI at all.

``fetch_biolink_model_files()`` refreshes the copy; ``uv run babel-refresh-biolink-model <version>`` is
its command line (``docs/tools/RefreshBiolinkModel.md``).
"""

import hashlib
import json
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

import requests
import yaml
from packaging.version import InvalidVersion, Version

from src.util import GIT_SHA_RE, check_biolink_version, get_logger, get_repo_root

logger = get_logger(__name__)

# Where the vendored files live, relative to the repository root.
VENDORED_DIRECTORY = Path("input_data") / "biolink_model"
MANIFEST_FILENAME = "manifest.yaml"

# The vendored files: the name each is saved under in VENDORED_DIRECTORY, mapped to its path in the
# biolink-model repository. These are the paths from Biolink Model 4.0.0 on. The 3.x releases kept the
# prefix map at prefix-map/biolink-model-prefix-map.json; fetch_biolink_model_files() refuses them rather
# than vendoring a layout nothing tests.
VENDORED_FILES = {
    "biolink-model.yaml": "biolink-model.yaml",
    # Imported by biolink-model.yaml (``imports: [linkml:types, attributes]``), and resolved by linkml
    # relative to it. fetch_biolink_model_files() fails if a schema imports a file missing from this list.
    "attributes.yaml": "attributes.yaml",
    "predicate_mapping.yaml": "predicate_mapping.yaml",
    # The hyphenated map, which get_biolink_prefix_map() reads with strict=False (see there). v4.5.0 deleted the
    # underscored biolink_model_prefix_map.json, a stale copy that earlier v4 releases ship beside it.
    "biolink-model-prefix-map.json": "project/prefixmap/biolink-model-prefix-map.json",
    # The model's licence file (Apache-2.0): the full text from 4.6.0 on, only the short notice before. LICENSE-2.0.txt
    # beside it holds the full text either way, never changes, and so isn't refreshed.
    "LICENSE": "LICENSE",
}

GITHUB_REPOSITORY = "biolink/biolink-model"
RAW_BASE_URL = f"https://raw.githubusercontent.com/{GITHUB_REPOSITORY}"

# Where fetch_latest_release() lists releases: the first page, at GitHub's largest page size. That is years of
# biolink-model releases, newest first, so the latest one is on it.
RELEASES_PATH = "releases?per_page=100"

# Seconds before a stalled request to GitHub gives up. The largest file is ~520 KB.
HTTP_TIMEOUT_SECONDS = 60


def vendored_directory() -> Path:
    """The absolute path of the vendored Biolink Model directory."""
    return get_repo_root() / VENDORED_DIRECTORY


def read_manifest(directory: Path | None = None) -> dict | None:
    """The vendored manifest as a dict, or ``None`` if there is no manifest."""
    path = (directory or vendored_directory()) / MANIFEST_FILENAME
    if not path.exists():
        return None
    with open(path) as f:
        return yaml.safe_load(f)


def vendored_biolink_file(filename: str, biolink_version: str) -> Path | None:
    """The vendored copy of ``filename`` if the vendored model is ``biolink_version``, else ``None``.

    ``filename`` is a key of ``VENDORED_FILES``. ``None`` means the caller should fetch the file from GitHub.
    A ``config.yaml: biolink_version`` that no longer matches the manifest is caught by a unit test
    (``tests/test_biolink_model_vendoring.py``), so in a build this always returns the vendored copy.
    """
    if filename not in VENDORED_FILES:
        raise ValueError(f"{filename} is not a vendored Biolink Model file (expected one of {list(VENDORED_FILES)})")
    manifest = read_manifest()
    if manifest is None or manifest["biolink_version"] != biolink_version:
        return None
    return vendored_directory() / filename


def raw_github_url(ref: str, repository_path: str) -> str:
    """The raw.githubusercontent.com URL of ``repository_path`` in biolink-model at ``ref``."""
    return f"{RAW_BASE_URL}/{ref}/{repository_path}"


def sha256_of(path: Path) -> str:
    """The SHA-256 hex digest of a file."""
    return hashlib.sha256(path.read_bytes()).hexdigest()


def fetch_github_api(path: str) -> dict | list | None:
    """``gh api <path>`` for the biolink-model repository, parsed; ``None`` if GitHub answers 404.

    Goes through the ``gh`` CLI so the request is authenticated: GitHub's REST API allows 60 unauthenticated
    requests an hour per address, which a shared address (a cluster, a CI runner) uses up quickly, and an
    authenticated user 5,000. CI's network-tests job passes ``GH_TOKEN`` for the same reason.

    :raises RuntimeError: if ``gh`` is not installed, or the request fails other than with a 404.
    """
    try:
        result = subprocess.run(
            ["gh", "api", f"repos/{GITHUB_REPOSITORY}/{path}"],
            capture_output=True,
            text=True,
            check=True,
            timeout=HTTP_TIMEOUT_SECONDS,
        )
    except FileNotFoundError as error:
        raise RuntimeError(
            "The `gh` CLI is required to look up Biolink Model releases; install it from https://cli.github.com/ "
            "and run `gh auth login`."
        ) from error
    except subprocess.CalledProcessError as error:
        if "HTTP 404" in (error.stderr or ""):
            return None
        # capture_output hides gh's diagnosis (an expired token, a rate limit), which is the whole answer.
        raise RuntimeError(f"`gh api {path}` failed: {(error.stderr or '').strip()}") from error
    return json.loads(result.stdout)


def fetch_commit_for_ref(ref: str) -> tuple[str, str]:
    """The commit that ``ref`` (a tag such as ``v4.4.3``, or a commit SHA) names, and its commit date.

    :raises RuntimeError: if biolink-model has no such tag or commit.
    """
    commit = fetch_github_api(f"commits/{ref}")
    if commit is None:
        raise RuntimeError(f"{GITHUB_REPOSITORY} has no tag or commit {ref}")
    return commit["sha"], commit["commit"]["committer"]["date"]


def fetch_release_date(ref: str) -> str | None:
    """When the GitHub release for tag ``ref`` was published, or ``None`` for a commit or an unreleased tag."""
    if GIT_SHA_RE.fullmatch(ref):
        return None
    release = fetch_github_api(f"releases/tags/{ref}")
    return release["published_at"] if release else None


def fetch_latest_release() -> tuple[str, str]:
    """The newest final Biolink Model release, as its tag (``v4.6.0``) and its publication date.

    The tag decides what is a pre-release, as well as GitHub's flag, because biolink-model publishes most of its
    release candidates (``v4.4.0-rc1``) without the flag. GitHub's ``releases/latest`` goes by the flag alone, so
    it can answer with a release candidate, which Babel shouldn't be told to move to. A few old releases have tags
    that aren't version numbers (``deprecated-predicates``); they can't be ordered, so they are skipped.

    :raises RuntimeError: if biolink-model has no final release.
    """
    final_releases = {}
    for release in fetch_github_api(RELEASES_PATH) or []:
        try:
            version = Version(release["tag_name"])
        except InvalidVersion:
            continue
        if not (release["draft"] or release["prerelease"] or version.is_prerelease):
            final_releases[version] = release
    if not final_releases:
        raise RuntimeError(f"{GITHUB_REPOSITORY} has no published release")
    latest = final_releases[max(final_releases)]
    return latest["tag_name"], latest["published_at"]


def fetch_biolink_model_files(biolink_version: str, directory: Path | None = None) -> dict:
    """Download the vendored files for ``biolink_version`` into ``directory`` and write its manifest.

    ``biolink_version`` is written as ``config.yaml: biolink_version`` takes it: a release tag
    (``"v4.6.0"``) or a 40-character commit SHA. The tag is resolved to a commit first and every
    file is downloaded from that commit, so the files are consistent even if the tag is moved meanwhile. Each
    file is written byte for byte as GitHub serves it. Returns the manifest.

    Everything is downloaded and checked in a temporary directory first, so a refresh that fails leaves the
    existing copy as it was. ``vendored_biolink_file()`` trusts the manifest's version without hashing the
    files, so new files must never sit beside an old manifest: the old one is deleted before any file is
    replaced, and the new one written last. Interrupted between the two, there is no manifest, and the model
    is fetched from GitHub.
    """
    check_biolink_version(biolink_version)
    if re.match(r"v[0-3]\.", biolink_version):
        raise ValueError(f"Biolink Model {biolink_version} predates 4.0.0, whose file layout VENDORED_FILES assumes.")
    directory = directory or vendored_directory()
    commit, committed_at = fetch_commit_for_ref(biolink_version)
    released_at = fetch_release_date(biolink_version)
    logger.info(
        "Biolink Model %s is commit %s (committed %s, released %s)", biolink_version, commit, committed_at, released_at
    )

    files = {}
    with tempfile.TemporaryDirectory() as temporary_directory:
        downloaded = Path(temporary_directory)
        for filename, repository_path in VENDORED_FILES.items():
            url = raw_github_url(commit, repository_path)
            response = requests.get(url, timeout=HTTP_TIMEOUT_SECONDS)
            response.raise_for_status()
            (downloaded / filename).write_bytes(response.content)
            files[filename] = {"path": repository_path, "sha256": sha256_of(downloaded / filename)}
            logger.info("Downloaded %s (%d bytes) from %s", filename, len(response.content), url)

        missing = unvendored_imports(downloaded)
        if missing:
            raise RuntimeError(
                f"Biolink Model {biolink_version} imports {missing}, which VENDORED_FILES in {__name__} doesn't "
                "list. Add them there, so that a Toolkit built from the vendored copy can resolve them without the network."
            )

        directory.mkdir(parents=True, exist_ok=True)
        (directory / MANIFEST_FILENAME).unlink(missing_ok=True)
        for filename in VENDORED_FILES:
            shutil.copyfile(downloaded / filename, directory / filename)

    manifest = {
        "biolink_version": biolink_version,
        # When the GitHub release was published; null for a commit, or for a tag with no release.
        "released_at": released_at,
        "commit": commit,
        "committed_at": committed_at,
        "files": files,
    }
    with open(directory / MANIFEST_FILENAME, "w") as f:
        f.write(
            "# The Biolink Model files in this directory, written by `uv run babel-refresh-biolink-model`.\n"
            "# Don't edit this or the files by hand: tests/test_biolink_model_vendoring.py checks each file's\n"
            "# SHA-256 against this manifest, and biolink_version against config.yaml's.\n"
        )
        yaml.safe_dump(manifest, f, sort_keys=False)
    return manifest


def unvendored_imports(directory: Path | None = None) -> list[str]:
    """The imports of the vendored LinkML schemas that are neither vendored nor part of linkml itself.

    linkml resolves ``linkml:`` imports (``linkml:types``) from the linkml-runtime package, and any other
    import ``foo`` as ``foo.yaml`` beside the schema that imports it.
    """
    directory = directory or vendored_directory()
    missing = set()
    for filename in VENDORED_FILES:
        if not filename.endswith(".yaml") or filename == "predicate_mapping.yaml":
            continue
        with open(directory / filename) as f:
            schema = yaml.safe_load(f)
        for imported in schema.get("imports", []):
            if not imported.startswith("linkml:") and f"{imported}.yaml" not in VENDORED_FILES:
                missing.add(imported)
    return sorted(missing)


# config.yaml's biolink_version line: the key at the start of a line, then a quoted or bare value.
_CONFIG_BIOLINK_VERSION_LINE = re.compile(r'^(biolink_version:\s*)"?[^"\s#]*"?', re.MULTILINE)


def set_config_biolink_version(config_path: Path, biolink_version: str) -> None:
    """Rewrite the ``biolink_version`` line of ``config_path`` in place, keeping everything else as it is.

    Edits the one line rather than round-tripping the YAML, which would drop config.yaml's comments.
    """
    text = config_path.read_text()
    new_text, count = _CONFIG_BIOLINK_VERSION_LINE.subn(rf'\g<1>"{biolink_version}"', text, count=1)
    if count != 1:
        raise RuntimeError(f"Found no biolink_version line in {config_path}")
    config_path.write_text(new_text)
