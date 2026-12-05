"""Tests for the run-wide hooks in the top-level conftest.py: which tests --network and --pipeline gate.

Each test copies that conftest.py into a pytester sandbox, writes a small suite there, and runs pytest
on it. The sandbox's directories are named `pipeline/` and `network/` on purpose: pytest puts
directory and module names in an item's keywords, so a hook that tested `"pipeline" in item.keywords`
would skip a `unit` test just for where it lives.
"""

import re
from pathlib import Path

import pytest

pytest_plugins = ["pytester"]

REPO_ROOT = Path(__file__).resolve().parent.parent

# The markers the sandbox suite uses; the real ones are registered in pyproject.toml, which the
# sandbox doesn't see. --strict-markers below makes a typo here fail rather than pass silently.
SANDBOX_INI = """
[pytest]
markers =
    unit: offline test
    network: needs the internet
    pipeline: needs babel_downloads/
"""

SANDBOX_TESTS = """
import pytest

@pytest.mark.unit
def test_unit():
    pass

@pytest.mark.network
def test_network():
    pass

@pytest.mark.pipeline
def test_pipeline():
    pass
"""


@pytest.fixture
def sandbox(pytester):
    """A pytester directory with the repository's top-level conftest.py and the same three tests
    (one each marked unit, network and pipeline) in `pipeline/` and in `network/`."""
    pytester.makeconftest((REPO_ROOT / "conftest.py").read_text())
    pytester.makeini(SANDBOX_INI)
    for directory in ("pipeline", "network"):
        pytester.mkpydir(directory)
        (pytester.path / directory / "test_marks.py").write_text(SANDBOX_TESTS)
    return pytester


def _outcomes(sandbox, *args) -> dict[str, str]:
    """Run pytest on the sandbox and map each test's node ID to its outcome ("passed", "skipped", …).

    It runs in a subprocess, not inline: the outer run has already imported this repository's
    tests/pipeline/ as the top-level package `pipeline`, so an inline run can't import the sandbox's
    `pipeline.test_marks`.
    """
    result = sandbox.runpytest_subprocess("--strict-markers", "-p", "no:cacheprovider", "-v", *args)
    return {
        match["nodeid"]: match["outcome"].lower()
        for match in re.finditer(r"^(?P<nodeid>\S+::\S+) (?P<outcome>[A-Z]+)", result.stdout.str(), re.M)
    }


@pytest.mark.unit
def test_by_default_only_unit_tests_run_even_in_pipeline_and_network_directories(sandbox):
    assert _outcomes(sandbox) == {
        "pipeline/test_marks.py::test_unit": "passed",
        "pipeline/test_marks.py::test_network": "skipped",
        "pipeline/test_marks.py::test_pipeline": "skipped",
        "network/test_marks.py::test_unit": "passed",
        "network/test_marks.py::test_network": "skipped",
        "network/test_marks.py::test_pipeline": "skipped",
    }


@pytest.mark.unit
@pytest.mark.parametrize(
    ("option", "runs"),
    [
        ("--network", {"test_unit", "test_network"}),
        ("--pipeline", {"test_unit", "test_pipeline"}),
        ("--all", {"test_unit", "test_network", "test_pipeline"}),
    ],
)
def test_each_option_runs_the_tests_with_its_mark(sandbox, option, runs):
    outcomes = _outcomes(sandbox, option)
    assert len(outcomes) == 6
    for nodeid, outcome in outcomes.items():
        expected = "passed" if nodeid.rsplit("::", 1)[1] in runs else "skipped"
        assert outcome == expected, f"{nodeid} with {option}"
