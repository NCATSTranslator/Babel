"""Tests for src/model/babel_test_files.py, and the check on the committed tests/babel_tests/ files.

The reader is tested on files written to tmp_path; the last section then runs it over the real
directory, which is what keeps a malformed BabelTest file from reaching a build.
"""

import pytest

from src.model.babel_test_files import (
    BABEL_TESTS_DIR,
    find_babel_test_files,
    is_babel_test_path,
    is_stray_babel_test_path,
    load_babel_test_file,
    load_babel_test_files,
)
from tests.conftest import REPO_ROOT, tracked_files

pytestmark = pytest.mark.unit

VALID = """\
issue: 1109
pull_request: 1110
purpose: post-build
justification: Check the next build before it is deployed.
babel_tests:
  DoesNotResolve:
    - "UniProtKB:P0DP24|P0DP23|P0DP25"
  DoesNotResolveWith:
    - ["NCIT:C16375", "UniProtKB:P0DP24"]
  HasLabel: ["MONDO:0005578", "arthritic joint disease"]
"""


def _write(tmp_path, text, name="1109.yaml"):
    path = tmp_path / name
    path.write_text(text)
    return path


# READING A FILE


def test_valid_file_is_normalized_into_params_lists(tmp_path):
    """Should turn a bare string and a list entry alike into one params list each."""
    test_file = load_babel_test_file(_write(tmp_path, VALID))
    assert test_file.issue == 1109
    assert test_file.pull_requests == (1110,)
    assert test_file.assertions["DoesNotResolve"] == [["UniProtKB:P0DP24|P0DP23|P0DP25"]]
    assert test_file.assertions["DoesNotResolveWith"] == [["NCIT:C16375", "UniProtKB:P0DP24"]]
    assert (test_file.purpose, test_file.justification) == ("post-build", "Check the next build before it is deployed.")


def test_a_flat_list_of_strings_is_one_params_list_per_string(tmp_path):
    """Should read `HasLabel: [curie, label]` as two single-parameter lists, as an issue block is read.

    This pins babel-validation's reading, which is easy to get wrong by hand: a params list of two
    needs a nested list. The structural check can't know HasLabel takes two parameters; the arity
    check that rejects this file belongs to babel-validation's handlers.
    """
    test_file = load_babel_test_file(_write(tmp_path, VALID))
    assert test_file.assertions["HasLabel"] == [["MONDO:0005578"], ["arthritic joint disease"]]


def test_pull_request_may_be_a_list(tmp_path):
    """Should accept a list of pull requests, for a file a later pull request amended."""
    text = VALID.replace("pull_request: 1110", "pull_request: [1110, 1300]")
    assert load_babel_test_file(_write(tmp_path, text)).pull_requests == (1110, 1300)


def test_pull_request_may_be_left_out_for_an_issue_closed_by_hand(tmp_path):
    """Should read a file with no `pull_request` as having none, not reject it."""
    text = VALID.replace("pull_request: 1110\n", "")
    assert load_babel_test_file(_write(tmp_path, text)).pull_requests == ()


def test_curies_and_params_lists_every_parameter_in_order(tmp_path):
    """Should flatten every assertion's parameters, which is what a runner resolves in one query."""
    assert load_babel_test_file(_write(tmp_path, VALID)).curies_and_params()[:3] == [
        "UniProtKB:P0DP24|P0DP23|P0DP25",
        "NCIT:C16375",
        "UniProtKB:P0DP24",
    ]


# REJECTING A FILE


@pytest.mark.parametrize(
    "change, expected",
    [
        (lambda t: t.replace("issue: 1109", "issue: 906"), "must be named 906.yaml"),
        (lambda t: t.replace("issue: 1109", "issue: yes"), "`issue` must be an issue number"),
        (lambda t: t.replace("pull_request: 1110", "pull_request: '1110'"), "`pull_request` must be"),
        (lambda t: t.replace("pull_request: 1110", "pull_request: []"), "`pull_request` must be"),
        (lambda t: t.replace("babel_tests:", "babel_test:"), "unknown keys ['babel_test']"),
        (lambda t: t.replace("purpose: post-build\n", ""), "`purpose` must be one of"),
        (lambda t: t.replace("purpose: post-build", "purpose: temporary"), "`purpose` must be one of"),
        (
            lambda t: t.replace("justification: Check the next build before it is deployed.\n", ""),
            "`justification` must",
        ),
        (lambda t: t.replace("Check the next build before it is deployed.", "' '"), "`justification` must"),
        (lambda t: t + "  Needed: []\n", "`Needed` is a placeholder"),
        (lambda t: t + "  Not-A-Name:\n    - CHEBI:1\n", "is not an assertion name"),
        (lambda t: t + "  Resolves:\n    - no\n", "not strings (quote them)"),
        (lambda t: t + "  Resolves:\n    - 1.5\n", "not strings (quote them)"),
        (lambda t: t + "  Resolves: []\n", "`Resolves` has no entries"),
        (lambda t: t + "  Resolves:\n    - ''\n", "empty parameter"),
        (lambda t: t + "  DoesNotResolve:\n    - CHEBI:1\n", "appears twice"),
        (lambda t: t + "  ? [CHEBI:1, CHEBI:2]\n  : x\n", "is not a string or a number"),
        (lambda t: "- just\n- a list\n", "must be a mapping"),
        (lambda t: "issue: [unclosed\n", "not valid YAML"),
    ],
)
def test_malformed_file_is_rejected(tmp_path, change, expected):
    """Should raise ValueError naming the problem for each way a file can be wrong."""
    with pytest.raises(ValueError, match="1109.yaml") as excinfo:
        load_babel_test_file(_write(tmp_path, change(VALID)))
    assert expected in str(excinfo.value)


def test_merge_keys_are_read_and_may_be_overridden(tmp_path):
    """Should resolve `<<: *anchor` as YAML does, with a key written beside it overriding the merged one."""
    text = """\
common: &common
  issue: 1109
  pull_request: 1000
<<: *common
pull_request: 1110
purpose: long-term
justification: A guard.
babel_tests:
  Resolves:
    - "NCIT:C16375"
"""
    with pytest.raises(ValueError) as excinfo:
        load_babel_test_file(_write(tmp_path, text))
    # `common` is not one of the allowed keys; the merged and overridden keys are read without error.
    assert "unknown keys ['common']" in str(excinfo.value)
    assert "appears twice" not in str(excinfo.value)
    assert "could not determine a constructor" not in str(excinfo.value)

    text = text.replace("common: &common\n  issue: 1109\n  pull_request: 1000\n<<: *common\n", "issue: 1109\n")
    text = text.replace("babel_tests:\n", "babel_tests:\n  <<: {Resolves: ['CHEBI:1']}\n")
    test_file = load_babel_test_file(_write(tmp_path, text))
    assert test_file.pull_requests == (1110,)
    assert test_file.assertions == {"Resolves": [["NCIT:C16375"]]}


def test_every_problem_in_a_file_is_reported_at_once(tmp_path):
    """Should list a bad issue and a bad pull request together, not stop at the first."""
    text = VALID.replace("issue: 1109", "issue: 0").replace("pull_request: 1110", "pull_request: []")
    with pytest.raises(ValueError) as excinfo:
        load_babel_test_file(_write(tmp_path, text))
    assert "`issue` must be" in str(excinfo.value)
    assert "`pull_request` must be" in str(excinfo.value)


# READING A DIRECTORY


def test_files_are_found_in_issue_order_and_all_errors_reported(tmp_path):
    """Should sort 906 before 1109, and raise once for every bad file in the directory."""
    directory = tmp_path / BABEL_TESTS_DIR
    directory.mkdir(parents=True)
    _write(directory, VALID)
    _write(directory, VALID.replace("issue: 1109", "issue: 906"), name="906.yaml")
    assert [path.name for path in find_babel_test_files(tmp_path)] == ["906.yaml", "1109.yaml"]
    assert [test_file.issue for test_file in load_babel_test_files(tmp_path)] == [906, 1109]

    _write(directory, VALID, name="12.yaml")
    _write(directory, VALID, name="notes.yaml")
    with pytest.raises(ValueError) as excinfo:
        load_babel_test_files(tmp_path)
    assert "must be named 1109.yaml" in str(excinfo.value)
    assert str(excinfo.value).count("\n") == 1


# THE COMMITTED FILES


def test_committed_babel_test_files_are_valid():
    """Should load every tracked tests/babel_tests/*.yaml, and find at least one."""
    files = load_babel_test_files(REPO_ROOT)
    assert files, f"no BabelTest files in {BABEL_TESTS_DIR}"


@pytest.mark.parametrize(
    "path, read, stray",
    [
        ("tests/babel_tests/1109.yaml", True, False),
        ("tests/babel_tests/notes.yaml", True, False),  # read, and then rejected for its name
        ("tests/babel_tests/1109.yml", False, True),
        ("tests/babel_tests/old/1109.yaml", False, True),
        ("tests/babel_tests/README.md", False, True),
        ("tests/test_babel_tests.yaml", False, False),
    ],
)
def test_which_paths_are_read_and_which_are_stray(path, read, stray):
    """Should read only a `*.yaml` directly in the directory, and call anything else under it stray."""
    assert is_babel_test_path(path) is read
    assert is_stray_babel_test_path(path) is stray


def test_babel_tests_directory_holds_only_files_that_are_read():
    """Should find nothing but `<issue>.yaml` files directly in it, so a `.yml`, a subdirectory or a note isn't silently skipped."""
    stray = [
        relative
        for relative in (path.relative_to(REPO_ROOT).as_posix() for path in tracked_files(BABEL_TESTS_DIR))
        if is_stray_babel_test_path(relative)
    ]
    assert stray == []
