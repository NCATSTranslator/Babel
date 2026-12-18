"""Decide whether a pull request has recorded its effect on Babel's output.

``check_pull_request()`` is a pure function of the pull request, its changed files and a way to read
a file at the pull request's head; the CLI supplies all three. See ``docs/PullRequests.md`` for the rule this enforces and why.

Standard library and PyYAML only (through ``src.model.babel_test_files``), so the GitHub Actions job
can run it without installing the pipeline's dependencies.
"""

import re
from collections.abc import Callable
from dataclasses import dataclass, field

from src.model.babel_test_files import (
    BABEL_TESTS_DIR,
    is_babel_test_path,
    is_stray_babel_test_path,
    parse_babel_test_file,
)

# Where the rule is written down; every failure message ends by pointing here.
DOCS = "docs/PullRequests.md"

# Where a pull request leaves its release-note line and its next-build check: one file of its own,
# releases/unreleased/<pull request number>.md. Not one shared list, which GitHub can't merge when
# two pull requests append to it (see UNRELEASED_DIR in releases/scripts/draft_release_notes.py).
UNRELEASED_DIR = "releases/unreleased"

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

# Documentation kept beside the code it describes (src/datahandlers/AGENTS.md,
# input_data/manual_concords/README.md). No rule reads a Markdown file from these directories; the
# `.md` files the pipeline names are reports it writes into the build directory.
NOT_OUTPUT_SUFFIXES = (".md",)

# Bots whose pull requests are dependency upgrades. See the note on OUTPUT_PATHS.
EXEMPT_AUTHORS = frozenset({"dependabot[bot]"})

# The repository whose issues a BabelTest file is numbered for. A closing reference written in the
# `owner/repo#N` or URL form counts only if it names this one: `Closes TranslatorSRI/babel-validation#1206`
# closes nothing here, so it mustn't stand in for `Closes #1206`. GitHub ignores case in both names.
REPOSITORY = "NCATSTranslator/Babel"

# GitHub's closing keywords (https://docs.github.com/en/issues/tracking-your-work-with-issues/
# using-issues/linking-a-pull-request-to-an-issue), followed by `#N`, `NCATSTranslator/Babel#N` or
# this repository's issue URL. Only a keyword makes GitHub close the issue at merge, which is the
# point: "see #N" doesn't.
_CLOSES = re.compile(
    r"\b(?:close[sd]?|fix(?:e[sd])?|resolve[sd]?)\b:?\s+"
    rf"(?:(?:{re.escape(REPOSITORY)})?#|https://github\.com/{re.escape(REPOSITORY)}/issues/)(\d+)\b",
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
    if path.startswith(NOT_OUTPUT_PATHS) or path.endswith(NOT_OUTPUT_SUFFIXES):
        return False
    # An entry ending in "/" is a directory and matches everything under it; any other entry is one
    # file and matches only itself, so `Snakefile` doesn't also claim a `Snakefile.md`.
    return any(path.startswith(entry) if entry.endswith("/") else path == entry for entry in OUTPUT_PATHS)


def unreleased_number(path: str) -> int | None:
    """The number a ``releases/unreleased/<number>.md`` path is named for, or None for any other path."""
    match = re.fullmatch(re.escape(UNRELEASED_DIR) + r"/(\d+)\.md", path)
    return int(match.group(1)) if match else None


def closed_issues(body: str) -> set[int]:
    """The issue numbers ``body`` closes with one of GitHub's closing keywords."""
    return {int(number) for number in _CLOSES.findall(body or "")}


def is_issue_file(text: str | None, number: int) -> bool:
    """True if an unreleased file's ``text`` is titled as issue ``number``'s, not a pull request's."""
    return text is not None and text.split("\n", 1)[0].rstrip() == f"# Issue {number}"


def mentions(text: str, number: int) -> bool:
    """True if ``text`` names ``#number`` (and not a longer number that starts with it)."""
    return re.search(rf"#{number}(?!\d)", text) is not None


def check_pull_request(
    pull_request: PullRequest, changed: list[ChangedFile], read_file: Callable[[str], str | None]
) -> list[str]:
    """Return what the pull request is missing, as messages; an empty list means it passes.

    ``read_file`` returns the text of a repository path at the same commit ``changed`` was diffed
    to, or None if it has no such file. It is how the BabelTest files the pull request adds and its
    file under ``releases/unreleased/`` are read, so the files judged are the ones the diff named.
    """
    if pull_request.author in EXEMPT_AUTHORS or NO_OUTPUT_CHANGE_LABEL in pull_request.labels:
        return []

    # Only a file the pull request adds or changes records anything. A deleted test file belongs to
    # an issue that was reopened, and a deleted unreleased file to a release that shipped: neither
    # says what this pull request does to the output.
    present = [file for file in changed if not file.status.startswith("D")]

    # Reported whatever else the pull request changes: a `.yml` or a file in a subdirectory is never
    # read, by this check or by the unit test over the directory, so it would pass asserting nothing.
    problems = [
        f"{file.path} isn't read as a BabelTest file: each one is {BABEL_TESTS_DIR}/<issue>.yaml, "
        f"directly in that directory."
        for file in present
        if is_stray_babel_test_path(file.path)
    ]

    output_paths = sorted(file.path for file in changed if can_change_output(file.path))
    if not output_paths:
        return problems + [f"See {DOCS}."] if problems else []

    test_files = [file for file in present if is_babel_test_path(file.path)]
    unreleased_files = [file for file in present if unreleased_number(file.path) is not None]
    own_unreleased = f"{UNRELEASED_DIR}/{pull_request.number}.md"

    # An unreleased file records this pull request's effect only if it is named for this pull
    # request, or is an issue's file (a check that no pull request owns) for an issue the description
    # mentions. Which of the two a number is comes from the file's title line, `# Issue N` or
    # `# Pull request N` (the drafter rejects any other): a description's `#N` can't say, since a
    # "Follow-up to #1110" mentions a pull request. So editing another pull request's file, to fix a
    # typo say, records nothing, however the description names it. A new file named for anything
    # else is either a mistyped number, which would credit the change to another pull request in the
    # release note, or an issue's check that the description doesn't mention.
    recording_unreleased = []
    for file in unreleased_files:
        number = unreleased_number(file.path)
        if number == pull_request.number or (
            is_issue_file(read_file(file.path), number) and mentions(pull_request.body, number)
        ):
            recording_unreleased.append(file)
        elif file.status.startswith("A"):
            problems.append(
                f"{file.path} is named for #{number}, which is neither this pull request (#{pull_request.number}) "
                f"nor an issue its description mentions, in a file titled '# Issue {number}'. "
                f"Name it {pull_request.number}.md."
            )

    if not test_files and not recording_unreleased:
        shown = ", ".join(output_paths[:5]) + (f" and {len(output_paths) - 5} more" if len(output_paths) > 5 else "")
        problems.insert(
            0,
            f"This pull request changes files that decide Babel's output ({shown}) but records no effect on it. "
            f"Add {BABEL_TESTS_DIR}/<issue>.yaml for the issue it closes and {own_unreleased}; "
            f"or, if BabelTests can't express the change, {own_unreleased} alone; "
            f"or, if the output doesn't change, ask for the `{NO_OUTPUT_CHANGE_LABEL}` label. See {DOCS}.",
        )
        return problems

    own_text = read_file(own_unreleased) or ""
    closes = closed_issues(pull_request.body)
    for file in test_files:
        text = read_file(file.path)
        if text is None:
            problems.append(f"{file.path} is listed as changed but can't be read at the pull request's head.")
            continue
        try:
            test_file = parse_babel_test_file(text, file.path)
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
        if test_file.issue == pull_request.number:
            # A pull request with no issue of its own numbers the file for itself, so there is no issue
            # to close. Nor does babel-validation run the assertions, since it reads them from issues:
            # the entry is all that gets them checked, so it has to name the file.
            if file.path not in own_text:
                problems.append(
                    f'{own_unreleased} doesn\'t name {file.path}. Add a "To check on the next build" item saying '
                    f"its BabelTests pass: they are on no issue, so babel-validation doesn't run them."
                )
            continue
        if not mentions(own_text, test_file.issue):
            problems.append(
                f"{own_unreleased} has no entry naming #{test_file.issue}. Add the change a consumer will notice, "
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
