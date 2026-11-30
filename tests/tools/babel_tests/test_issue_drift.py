"""Network test: each BabelTest file still holds every assertion on the issue it was copied from.

The assertions are written twice (docs/PullRequests.md, "Why the assertions are written twice"), so
the two copies can drift: someone tightens the block on an issue after the pull request merged, and
the build goes on checking the old one. The file may hold more than the issue, since guards are
added there, but never less.

Reads each file's issue from GitHub, so it needs a token in GITHUB_TOKEN. The weekly network job
passes one; locally, `GITHUB_TOKEN=$(gh auth token) uv run pytest --network <this file>`.
"""

import os

import pytest

from src.model.babel_test_files import load_babel_test_files
from src.tools.babel_tests import cli
from tests.conftest import REPO_ROOT

pytestmark = pytest.mark.network


def _normalized(assertions):
    """Assertion names lowercased and parameters stripped, as babel-validation compares them."""
    return {
        (name.lower(), tuple(param.strip() for param in params))
        for name, lists in assertions.items()
        for params in lists
    }


def test_each_file_holds_every_assertion_on_its_issue():
    """Should find every params list on an issue in that issue's file, for every committed file."""
    if not os.environ.get("GITHUB_TOKEN"):
        # In CI a missing token is a misconfigured job, and skipping there would look like passing.
        if os.environ.get("GITHUB_ACTIONS"):
            pytest.fail("GITHUB_TOKEN is not set, so no BabelTest file was compared with its issue")
        pytest.skip("needs a GitHub token in GITHUB_TOKEN (GITHUB_TOKEN=$(gh auth token))")

    source = cli._github_issues()
    repository = source.github.get_repo(cli.REPOSITORY)
    missing = {}
    for test_file in load_babel_test_files(REPO_ROOT):
        on_issue = _normalized(cli._assertions_on(source, repository.get_issue(test_file.issue)))
        not_in_file = sorted(on_issue - _normalized(test_file.assertions))
        if not_in_file:
            missing[test_file.path.name] = not_in_file
    assert missing == {}, f"assertions on an issue that its file lacks: {missing}"
