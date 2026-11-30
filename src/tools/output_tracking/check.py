"""Decide whether a pull request has recorded its effect on Babel's output.

``check_pull_request()`` is a pure function of the pull request and its changed files; the CLI
supplies both. See ``docs/PullRequests.md`` for the rule this enforces and why.

Standard library and PyYAML only (through ``src.model.babel_test_files``), so the GitHub Actions job
can run it without installing the pipeline's dependencies.
"""

import re
from dataclasses import dataclass, field
from pathlib import Path

from src.model.babel_test_files import BABEL_TESTS_DIR, load_babel_test_file

# Where the rule is written down; every failure message ends by pointing here.
DOCS = "docs/PullRequests.md"

# The file a pull request adds its release-note line and its next-build check to.
UNRELEASED = "releases/Unreleased.md"

# The label that says "this pull request does not change Babel's output". A label and not a line in
# the description, because only someone with triage rights can set one: the exemption is a claim a
# maintainer has accepted, not one the author made alone.
NO_OUTPUT_CHANGE_LABEL = "no-output-change"

# Paths whose contents decide what a build produces. A pull request that touches none of them
# cannot change the output, so it passes without a label: that covers the docs, tests, CI and
# release-note pull requests, which are most of them.
#
# `pyproject.toml` and `uv.lock` are deliberately absent. A dependency upgrade can change the
# output, but nobody can say how from the diff, and listing them would put a failing check on
# every Dependabot-style upgrade for a statement nobody can write.
OUTPUT_PATHS = ("src/", "config.yaml", "input_data/", "Snakefile")

# Under `src/` but not part of the pipeline: developer tools read a build, they don't make one.
NOT_OUTPUT_PATHS = ("src/tools/",)

# Bots whose pull requests are dependency upgrades. See the note on OUTPUT_PATHS.
EXEMPT_AUTHORS = frozenset({"dependabot[bot]"})

# GitHub's closing keywords (https://docs.github.com/en/issues/tracking-your-work-with-issues/
# using-issues/linking-a-pull-request-to-an-issue), followed by `#N`, `owner/repo#N` or an issue
# URL. Only a keyword makes GitHub close the issue at merge, which is the point: "see #N" doesn't.
_CLOSES = re.compile(
    r"\b(?:close[sd]?|fix(?:e[sd])?|resolve[sd]?)\b:?\s+"
    r"(?:(?:[\w.-]+/[\w.-]+)?#|https://github\.com/[\w.-]+/[\w.-]+/issues/)(\d+)\b",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class PullRequest:
    """The parts of a pull request the check reads. ``body`` is untrusted text: only ever matched."""

    number: int
    body: str = ""
    labels: frozenset[str] = field(default_factory=frozenset)
    author: str = ""


@dataclass(frozen=True)
class ChangedFile:
    """One line of ``git diff --name-status``: ``status`` is its first letter (A, M, D, ...)."""

    status: str
    path: str


def can_change_output(path: str) -> bool:
    """True if a change to ``path`` could change what a build produces."""
    if path.startswith(NOT_OUTPUT_PATHS):
        return False
    # An entry ending in "/" is a directory and matches everything under it; any other entry is one
    # file and matches only itself, so `Snakefile` doesn't also claim a `Snakefile.md`.
    return any(path.startswith(entry) if entry.endswith("/") else path == entry for entry in OUTPUT_PATHS)


def is_babel_test_file(path: str) -> bool:
    """True for a ``tests/babel_tests/*.yaml`` path."""
    return path.startswith(BABEL_TESTS_DIR + "/") and path.endswith(".yaml")


def closed_issues(body: str) -> set[int]:
    """The issue numbers ``body`` closes with one of GitHub's closing keywords."""
    return {int(number) for number in _CLOSES.findall(body or "")}


def mentions(text: str, number: int) -> bool:
    """True if ``text`` names ``#number`` (and not a longer number that starts with it)."""
    return re.search(rf"#{number}(?!\d)", text) is not None


def check_pull_request(pull_request: PullRequest, changed: list[ChangedFile], repo_root: Path) -> list[str]:
    """Return what the pull request is missing, as messages; an empty list means it passes.

    ``repo_root`` is a checkout of the pull request's head, where the BabelTest files it adds and
    ``releases/Unreleased.md`` are read from.
    """
    if pull_request.author in EXEMPT_AUTHORS or NO_OUTPUT_CHANGE_LABEL in pull_request.labels:
        return []

    output_paths = sorted(file.path for file in changed if can_change_output(file.path))
    if not output_paths:
        return []

    # A deleted test file belongs to an issue that was reopened; it has nothing left to check, but
    # it is still this pull request saying something about the output.
    test_files = [file for file in changed if is_babel_test_file(file.path)]
    touches_unreleased = any(file.path == UNRELEASED for file in changed)
    if not test_files and not touches_unreleased:
        shown = ", ".join(output_paths[:5]) + (f" and {len(output_paths) - 5} more" if len(output_paths) > 5 else "")
        return [
            f"This pull request changes files that decide Babel's output ({shown}) but records no effect on it. "
            f"Add {BABEL_TESTS_DIR}/<issue>.yaml for the issue it closes and an entry in {UNRELEASED}; "
            f"or, if BabelTests can't express the change, the {UNRELEASED} entry alone; "
            f"or, if the output doesn't change, ask for the `{NO_OUTPUT_CHANGE_LABEL}` label. See {DOCS}."
        ]

    problems = []
    unreleased_path = Path(repo_root) / UNRELEASED
    unreleased = unreleased_path.read_text(encoding="utf-8") if unreleased_path.is_file() else ""
    closes = closed_issues(pull_request.body)
    for file in test_files:
        if file.status.startswith("D"):
            continue
        try:
            test_file = load_babel_test_file(Path(repo_root) / file.path)
        except ValueError as err:
            problems.append(str(err))
            continue
        if pull_request.number not in test_file.pull_requests:
            # Nothing else is asked of this file: if it really belongs to another pull request,
            # that one's issue is closed and its entry may already be in a release note.
            problems.append(
                f"{file.path}: `pull_request` is {list(test_file.pull_requests)}, "
                f"which doesn't include this pull request (#{pull_request.number}). If this pull request is "
                f"copying in the BabelTests of one that already merged, it changes no output itself: "
                f"ask for the `{NO_OUTPUT_CHANGE_LABEL}` label."
            )
            continue
        if not mentions(unreleased, test_file.issue):
            problems.append(
                f"{UNRELEASED} has no entry naming #{test_file.issue}. Add the change a consumer will notice, "
                f'and a "To check on the next build" item saying the BabelTests on #{test_file.issue} pass.'
            )
        # Only a new file has to close its issue: a later pull request that adds a guard to an
        # existing file is amending the record of an issue that has usually closed already.
        if file.status.startswith("A") and test_file.issue not in closes:
            problems.append(
                f"The description doesn't close #{test_file.issue} (write `Closes #{test_file.issue}`), "
                f"so merging won't close the issue {file.path} belongs to."
            )
    if problems:
        problems.append(f"See {DOCS}.")
    return problems
