"""Unit tests for babel-check-pr: the decision in check.py, then the CLI around it.

check_pull_request() is pure, so most cases build a pull request and a list of changed files by
hand over a tmp_path checkout. The CLI tests run it against a real (tiny) git repository and a
GitHub Actions event file, which is how the workflow calls it.
"""

import ast
import json
import subprocess
import sys

import pytest

from src.tools.output_tracking import check, cli
from src.tools.output_tracking.check import (
    NO_OUTPUT_CHANGE_LABEL,
    ChangedFile,
    PullRequest,
    can_change_output,
    check_pull_request,
    closed_issues,
    mentions,
)

pytestmark = pytest.mark.unit

TEST_FILE = "tests/babel_tests/1285.yaml"
TEST_FILE_TEXT = """\
issue: 1285
pull_request: 1131
babel_tests:
  ResolvesWith:
    - [UMLS:C0600431, GO:0019722]
"""
UNRELEASED_FILE = "releases/unreleased/1131.md"
UNRELEASED_TEXT = "# Pull request 1131\n\n## To check on the next build\n\n- [ ] The BabelTests on #1285 pass.\n"

SOURCE_CHANGE = ChangedFile("M", "src/createcompendia/processactivitypathway.py")


def _files(root):
    """A ``read_file`` for check_pull_request() that reads paths under ``root``, None if absent."""

    def read_file(path):
        file = root / path
        return file.read_text() if file.is_file() else None

    return read_file


def _checkout(tmp_path, test_file=TEST_FILE_TEXT, unreleased=UNRELEASED_TEXT):
    """Write the two files the check reads from the pull request's head into tmp_path."""
    if test_file is not None:
        (tmp_path / "tests" / "babel_tests").mkdir(parents=True, exist_ok=True)
        (tmp_path / TEST_FILE).write_text(test_file)
    if unreleased is not None:
        (tmp_path / "releases" / "unreleased").mkdir(parents=True, exist_ok=True)
        (tmp_path / UNRELEASED_FILE).write_text(unreleased)
    return tmp_path


def _pull_request(body="Closes #1285.", labels=(), author="gaurav", number=1131):
    return PullRequest(number=number, body=body, labels=frozenset(labels), author=author)


# WHAT THE CHECK MAY IMPORT


def test_check_imports_only_what_the_ci_job_installs():
    """Should import nothing beyond the standard library, PyYAML and each other.

    The workflow runs the check with `uv run --no-project --with pyyaml`, so that it doesn't wait
    for the pipeline's dependencies. This test environment has all of them, so an import of
    `src.util` or `duckdb` would pass every other test here and fail on every pull request.
    """
    from src.model import babel_test_files

    allowed = {"yaml", "src.model.babel_test_files", "src.tools.output_tracking.check"}
    for module in (check, cli, babel_test_files):
        tree = ast.parse(open(module.__file__, encoding="utf-8").read())
        imported = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                imported.update(alias.name for alias in node.names)
            elif isinstance(node, ast.ImportFrom):
                imported.add(node.module)
        unexpected = {
            name for name in imported if name not in allowed and name.split(".")[0] not in sys.stdlib_module_names
        }
        assert unexpected == set(), f"{module.__name__} imports {unexpected}"


# WHICH PATHS CAN CHANGE THE OUTPUT


@pytest.mark.parametrize(
    "path, expected",
    [
        ("src/createcompendia/protein.py", True),
        ("src/snakefiles/duckdb.snakefile", True),
        ("config.yaml", True),
        ("input_data/manual_concords/drugchemical.tsv", True),
        ("Snakefile", True),
        ("src/tools/clique_diff/cli.py", False),
        ("src/datahandlers/AGENTS.md", False),
        ("input_data/manual_concords/README.md", False),
        ("docs/sources/UMLS/GO.md", False),
        ("tests/createcompendia/test_protein.py", False),
        ("releases/unreleased/1131.md", False),
        ("config.yaml.example", False),
        ("uv.lock", False),
    ],
)
def test_can_change_output(path, expected):
    """Should count pipeline code, config and input data, but not the docs kept beside them, as able to change a build."""
    assert can_change_output(path) is expected


# READING THE DESCRIPTION


@pytest.mark.parametrize(
    "body, expected",
    [
        ("Closes #1285.", {1285}),
        ("fixes: #12 and Resolved NCATSTranslator/Babel#34", {12, 34}),
        ("Fixes https://github.com/NCATSTranslator/Babel/issues/1109", {1109}),
        ("closes ncatstranslator/babel#5", {5}),
        ("Closes TranslatorSRI/babel-validation#1206", set()),
        ("Fixes https://github.com/TranslatorSRI/babel-validation/issues/1206", set()),
        ("Closes NCATSTranslator/Babel-old#1206", set()),
        ("See #1285, which this doesn't close.", set()),
        ("Encloses #7", set()),
        ("", set()),
    ],
)
def test_closed_issues(body, expected):
    """Should find only this repository's issues named after one of GitHub's closing keywords."""
    assert closed_issues(body) == expected


def test_mentions_does_not_match_a_longer_number():
    """Should not take `#12850` as a mention of #1285."""
    assert mentions("the BabelTests on #1285 pass", 1285)
    assert not mentions("see #12850", 1285)


# PULL REQUESTS THAT PASS


def test_pull_request_with_test_file_entry_and_closing_keyword_passes(tmp_path):
    """Should pass a pull request that adds its test file, names the issue in its unreleased file and closes it."""
    changed = [SOURCE_CHANGE, ChangedFile("A", TEST_FILE), ChangedFile("A", UNRELEASED_FILE)]
    assert check_pull_request(_pull_request(), changed, _files(_checkout(tmp_path))) == []


def test_pull_request_touching_nothing_that_builds_output_passes(tmp_path):
    """Should pass a docs-and-tests pull request without a label, a test file or an entry."""
    changed = [ChangedFile("M", "docs/Triage.md"), ChangedFile("A", "tests/test_x.py")]
    assert check_pull_request(_pull_request(body=""), changed, _files(tmp_path)) == []


def test_unreleased_file_alone_is_enough(tmp_path):
    """Should pass a change BabelTests can't express (a benchmark, a format) on its unreleased file alone."""
    changed = [SOURCE_CHANGE, ChangedFile("A", UNRELEASED_FILE)]
    assert check_pull_request(_pull_request(body=""), changed, _files(_checkout(tmp_path, test_file=None))) == []


def _unreleased_at(tmp_path, number, title):
    """Write releases/unreleased/<number>.md, titled ``title``, into tmp_path; return its path."""
    path = f"releases/unreleased/{number}.md"
    (tmp_path / "releases" / "unreleased").mkdir(parents=True, exist_ok=True)
    (tmp_path / path).write_text(f"{title}\n\n## To check on the next build\n\n- [ ] Something.\n")
    return path


def test_new_unreleased_file_must_be_named_for_this_pull_request_or_a_mentioned_issue(tmp_path):
    """Should reject a file named for another number, which would credit the change to it in the release note.

    A file titled for an issue is how a check no pull request owns is recorded, so it passes when
    the description mentions that issue. A file titled for another pull request never does.
    """
    wrong = _unreleased_at(tmp_path, 1113, "# Issue 1113")
    (nothing_recorded, misnamed) = check_pull_request(
        _pull_request(body=""), [SOURCE_CHANGE, ChangedFile("A", wrong)], _files(tmp_path)
    )
    assert "records no effect" in nothing_recorded
    assert "is named for #1113" in misnamed and "Name it 1131.md" in misnamed

    assert (
        check_pull_request(
            _pull_request(body="Sets up #1113."), [SOURCE_CHANGE, ChangedFile("A", wrong)], _files(tmp_path)
        )
        == []
    )

    another_pull_request = _unreleased_at(tmp_path, 1114, "# Pull request 1114")
    (nothing_recorded, misnamed) = check_pull_request(
        _pull_request(body="Builds on #1114."),
        [SOURCE_CHANGE, ChangedFile("A", another_pull_request)],
        _files(tmp_path),
    )
    assert "records no effect" in nothing_recorded
    assert "is named for #1114" in misnamed


@pytest.mark.parametrize("status", ["M", "D"])
@pytest.mark.parametrize("body", ["", "Follow-up to #1110."])
def test_editing_or_deleting_another_pull_requests_unreleased_file_records_nothing(tmp_path, status, body):
    """Should not count a typo fix to, or the removal of, another pull request's file as this one's record.

    Not even when the description mentions that pull request: `#1110` alone can't say whether it is
    an issue, so the file's title decides. Neither is judged for its name either: editing another
    file is fine, it just isn't a record.
    """
    if status == "M":
        _unreleased_at(tmp_path, 1110, "# Pull request 1110")
    changed = [SOURCE_CHANGE, ChangedFile(status, "releases/unreleased/1110.md")]
    (problem,) = check_pull_request(_pull_request(body=body), changed, _files(tmp_path))
    assert "records no effect" in problem


def test_editing_an_issues_unreleased_file_the_description_mentions_is_a_record(tmp_path):
    """Should count a change to a file titled for an issue the description mentions, as amending that check."""
    changed = [SOURCE_CHANGE, ChangedFile("M", _unreleased_at(tmp_path, 1113, "# Issue 1113"))]
    assert check_pull_request(_pull_request(body="Updates the check for #1113."), changed, _files(tmp_path)) == []


def test_label_and_dependabot_are_exempt(tmp_path):
    """Should pass a labelled pull request and a Dependabot one whatever they change."""
    assert check_pull_request(_pull_request(labels=[NO_OUTPUT_CHANGE_LABEL]), [SOURCE_CHANGE], _files(tmp_path)) == []
    assert check_pull_request(_pull_request(author="dependabot[bot]"), [SOURCE_CHANGE], _files(tmp_path)) == []


def test_deleting_a_test_file_records_nothing(tmp_path):
    """Should not read a deleted test file, nor count it as a record of a source change made beside it.

    Deleting a reopened issue's test file is done in a commit that changes no pipeline code
    (docs/PullRequests.md, "After the merge"), which passes because it touches nothing that decides
    the output.
    """
    changed = [SOURCE_CHANGE, ChangedFile("D", TEST_FILE)]
    (problem,) = check_pull_request(_pull_request(body=""), changed, _files(_checkout(tmp_path, test_file=None)))
    assert "records no effect" in problem

    deletion_only = [ChangedFile("D", TEST_FILE), ChangedFile("M", "releases/unreleased/1110.md")]
    assert check_pull_request(_pull_request(body=""), deletion_only, _files(_checkout(tmp_path, test_file=None))) == []


def test_amending_an_existing_file_need_not_close_its_issue(tmp_path):
    """Should ask a pull request that adds a guard to an older file for its own unreleased file, but not to close the issue."""
    checkout = _checkout(tmp_path, test_file=TEST_FILE_TEXT.replace("1131", "[1131, 1300]"))
    (checkout / "releases" / "unreleased" / "1300.md").write_text(UNRELEASED_TEXT.replace("1131", "1300"))
    changed = [SOURCE_CHANGE, ChangedFile("M", TEST_FILE), ChangedFile("A", "releases/unreleased/1300.md")]
    assert check_pull_request(_pull_request(body="Adds a guard.", number=1300), changed, _files(checkout)) == []


def test_a_sub_issues_test_file_needs_the_sub_issue_closed_not_only_its_parent(tmp_path):
    """Should ask a pull request to close the sub-issue its test file is named for, as docs/PullRequests.md says.

    Here #1285 is a sub-issue carrying the BabelTests for a parent, #1284, that we can't edit.
    Closing the parent alone would leave the sub-issue open, failing `[XPASS(strict)]` every run.
    """
    changed = [SOURCE_CHANGE, ChangedFile("A", TEST_FILE), ChangedFile("A", UNRELEASED_FILE)]
    checkout = _files(_checkout(tmp_path))
    (problem, _see_docs) = check_pull_request(_pull_request(body="Closes #1284."), changed, checkout)
    assert "doesn't close #1285" in problem
    assert check_pull_request(_pull_request(body="Closes #1284, closes #1285."), changed, checkout) == []


def _checkout_with_own_number(tmp_path, unreleased):
    """Write a BabelTest file numbered for pull request 1457 itself, and its unreleased file, into tmp_path."""
    (tmp_path / "tests" / "babel_tests").mkdir(parents=True)
    (tmp_path / "tests" / "babel_tests" / "1457.yaml").write_text(
        TEST_FILE_TEXT.replace("1285", "1457").replace("1131", "1457")
    )
    (tmp_path / "releases" / "unreleased").mkdir(parents=True)
    (tmp_path / "releases" / "unreleased" / "1457.md").write_text(unreleased)
    return _files(tmp_path)


OWN_NUMBER_CHANGES = [
    SOURCE_CHANGE,
    ChangedFile("A", "tests/babel_tests/1457.yaml"),
    ChangedFile("A", "releases/unreleased/1457.md"),
]


def test_test_file_numbered_for_a_pull_request_without_an_issue_passes(tmp_path):
    """Should not ask a pull request to close itself, when its test file has its own number for want of an issue."""
    unreleased = "## To check on the next build\n\n- [ ] The BabelTests in `tests/babel_tests/1457.yaml` pass.\n"
    read_file = _checkout_with_own_number(tmp_path, unreleased)
    assert check_pull_request(_pull_request(body="Refs #25.", number=1457), OWN_NUMBER_CHANGES, read_file) == []


# PULL REQUESTS THAT FAIL


def test_test_file_numbered_for_its_pull_request_must_be_named_in_the_unreleased_file(tmp_path):
    """Should ask for an entry naming the file: nothing else says to run it, as babel-validation reads only issues."""
    read_file = _checkout_with_own_number(tmp_path, "## To check on the next build\n\n- [ ] Counts look right.\n")
    problems = check_pull_request(_pull_request(body="", number=1457), OWN_NUMBER_CHANGES, read_file)
    assert problems == [
        'releases/unreleased/1457.md doesn\'t name tests/babel_tests/1457.yaml. Add a "To check on the next build" '
        "item saying its BabelTests pass: they are on no issue, so babel-validation doesn't run them.",
        "See docs/PullRequests.md.",
    ]


def test_output_change_with_nothing_recorded_fails_with_all_three_ways_out(tmp_path):
    """Should name the changed file and offer the test file, the entry and the label."""
    (problem,) = check_pull_request(_pull_request(), [SOURCE_CHANGE], _files(tmp_path))
    assert SOURCE_CHANGE.path in problem
    assert "tests/babel_tests/<issue>.yaml" in problem
    assert "releases/unreleased/1131.md" in problem
    assert NO_OUTPUT_CHANGE_LABEL in problem
    assert "docs/PullRequests.md" in problem


def test_each_missing_piece_of_a_new_test_file_is_named(tmp_path):
    """Should report the missing entry and the missing closing keyword together."""
    checkout = _checkout(tmp_path, unreleased="# Pull request 1131\n\n## To check on the next build\n")
    changed = [SOURCE_CHANGE, ChangedFile("A", TEST_FILE)]
    problems = check_pull_request(_pull_request(body="Related to #1285."), changed, _files(checkout))
    assert len(problems) == 3
    assert "releases/unreleased/1131.md has no entry naming #1285" in problems[0]
    assert "Closes #1285" in problems[1]
    assert problems[2] == "See docs/PullRequests.md."


def test_file_naming_another_pull_request_gets_one_message_that_offers_the_label(tmp_path):
    """Should say the number is wrong, or the file is a backfill, and ask nothing more about that file."""
    checkout = _checkout(tmp_path, unreleased=None)
    changed = [SOURCE_CHANGE, ChangedFile("A", TEST_FILE)]
    problems = check_pull_request(_pull_request(body="", number=1400), changed, _files(checkout))
    assert len(problems) == 2
    assert "doesn't include this pull request (#1400)" in problems[0]
    assert NO_OUTPUT_CHANGE_LABEL in problems[0]


@pytest.mark.parametrize("path", ["tests/babel_tests/1285.yml", "tests/babel_tests/old/1285.yaml"])
def test_babel_test_file_that_would_not_be_read_fails(tmp_path, path):
    """Should reject a `.yml` or a file in a subdirectory, which nothing reads, even beside a valid record."""
    changed = [SOURCE_CHANGE, ChangedFile("A", path), ChangedFile("A", UNRELEASED_FILE)]
    (problem, see) = check_pull_request(_pull_request(body=""), changed, _files(_checkout(tmp_path, test_file=None)))
    assert f"{path} isn't read as a BabelTest file" in problem
    assert see == "See docs/PullRequests.md."

    (problem, _) = check_pull_request(_pull_request(body=""), [ChangedFile("A", path)], _files(tmp_path))
    assert "isn't read as a BabelTest file" in problem


def test_malformed_test_file_fails_with_the_readers_message(tmp_path):
    """Should surface load_babel_test_file()'s error, not a traceback, for a file that doesn't parse."""
    checkout = _checkout(tmp_path, test_file="issue: 1285\n")
    problems = check_pull_request(_pull_request(), [SOURCE_CHANGE, ChangedFile("A", TEST_FILE)], _files(checkout))
    assert "`babel_tests` must be a mapping" in problems[0]


# CLI


def _git(repo, *args):
    subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True)


@pytest.fixture
def repo(tmp_path):
    """A git repository with one commit, to which a test adds the pull request's commit."""
    repo = tmp_path / "repo"
    (repo / "src").mkdir(parents=True)
    (repo / "src" / "pipeline.py").write_text("x = 1\n")
    _git(repo, "init", "-q")
    _git(repo, "config", "user.email", "test@example.org")
    _git(repo, "config", "user.name", "Test")
    # A developer's global configuration may sign every commit, through an agent that asks for
    # approval. Left on, these tests wait a minute for a prompt nobody sees and then fail.
    _git(repo, "config", "commit.gpgsign", "false")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", "base")
    return repo


def _event(tmp_path, body, labels=()):
    path = tmp_path / "event.json"
    pull_request = {"number": 1131, "body": body, "labels": [{"name": n} for n in labels], "user": {"login": "x"}}
    path.write_text(json.dumps({"pull_request": pull_request}))
    return path


def _run(repo, event):
    return cli.main(["--event-path", str(event), "--base", "HEAD^1", "--repo-root", str(repo)])


def test_cli_fails_then_passes_as_the_pull_request_is_completed(repo, tmp_path, capsys):
    """Should exit 1 for a bare source change, and 0 once the test file and entry are committed."""
    (repo / "src" / "pipeline.py").write_text("x = 2\n")
    _git(repo, "commit", "-q", "-am", "change the output")
    assert _run(repo, _event(tmp_path, "Closes #1285.")) == 1
    assert "src/pipeline.py" in capsys.readouterr().out

    _checkout(repo)
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "--amend", "-m", "change the output, and record it")
    assert _run(repo, _event(tmp_path, "Closes #1285.")) == 0
    assert "#1131 records its effect" in capsys.readouterr().out


def test_cli_reads_files_from_the_commit_not_the_working_tree(repo, tmp_path, capsys):
    """Should judge the committed files, as CI will, and not a file written but never committed.

    A committed source change with the record only on disk fails here as it would once pushed; the
    reverse, a bad committed file fixed only on disk, fails for the same reason.
    """
    (repo / "src" / "pipeline.py").write_text("x = 2\n")
    _git(repo, "commit", "-q", "-am", "change the output")
    _checkout(repo, test_file=None)  # releases/unreleased/1131.md, uncommitted
    assert _run(repo, _event(tmp_path, "")) == 1

    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "--amend", "-m", "change the output, and record it")
    _checkout(repo)  # tests/babel_tests/1285.yaml, uncommitted: not yet part of the pull request
    (repo / UNRELEASED_FILE).write_text("not a valid unreleased file, and not committed\n")
    assert _run(repo, _event(tmp_path, "")) == 0


def test_cli_reads_a_null_body_and_labels_from_the_event(repo, tmp_path):
    """Should treat the null body GitHub sends for an empty description as empty, and honour the label."""
    (repo / "src" / "pipeline.py").write_text("x = 2\n")
    _git(repo, "commit", "-q", "-am", "refactor")
    assert _run(repo, _event(tmp_path, None)) == 1
    assert _run(repo, _event(tmp_path, None, labels=[NO_OUTPUT_CHANGE_LABEL])) == 0


def test_cli_rejects_an_event_that_is_not_a_pull_request(repo, tmp_path):
    """Should raise, not pass, when handed a push event's file."""
    event = tmp_path / "event.json"
    event.write_text(json.dumps({"ref": "refs/heads/main"}))
    with pytest.raises(ValueError, match="not a pull_request event"):
        _run(repo, event)


# CLI, READING THE PULL REQUEST FROM gh


def _fake_gh(monkeypatch, payload=None, returncode=0, stderr=""):
    """Replace `gh` (and only `gh`) with a canned answer, recording the command it was given."""
    commands = []
    real_run = subprocess.run

    def run(command, **kwargs):
        if command[0] != "gh":
            return real_run(command, **kwargs)
        commands.append(command)
        return subprocess.CompletedProcess(command, returncode, stdout=json.dumps(payload or {}), stderr=stderr)

    monkeypatch.setattr(cli.subprocess, "run", run)
    return commands


GH_PAYLOAD = {
    "number": 1131,
    "body": "Closes #1285.",
    "labels": [{"name": NO_OUTPUT_CHANGE_LABEL}],
    "author": {"login": "gaurav"},
    "baseRefName": "main",
}


def test_pull_request_from_gh_puts_the_selector_before_the_json_flag(tmp_path, monkeypatch):
    """Should ask `gh pr view <selector> --json ...` and read number, body, labels, author and base."""
    commands = _fake_gh(monkeypatch, GH_PAYLOAD)
    pull_request, base = cli.pull_request_from_gh(tmp_path, "1131")
    assert commands[0][:5] == ["gh", "pr", "view", "1131", "--json"]
    assert (pull_request.number, pull_request.body, pull_request.author, base) == (
        1131,
        "Closes #1285.",
        "gaurav",
        "main",
    )
    assert pull_request.labels == frozenset({NO_OUTPUT_CHANGE_LABEL})

    cli.pull_request_from_gh(tmp_path, None)
    assert commands[1][:4] == ["gh", "pr", "view", "--json"]


def test_pull_request_from_gh_raises_with_ghs_message(tmp_path, monkeypatch):
    """Should raise gh's own error, such as a branch with no pull request, and not a JSON traceback."""
    _fake_gh(monkeypatch, returncode=1, stderr="no pull requests found for branch")
    with pytest.raises(RuntimeError, match="no pull requests found for branch"):
        cli.pull_request_from_gh(tmp_path, None)


def test_cli_without_an_event_diffs_from_where_the_branch_left_its_base(repo, monkeypatch, capsys):
    """Should compare HEAD with its merge base on origin/<base>, so commits made on the base since don't count."""
    _git(repo, "update-ref", "refs/remotes/origin/main", "HEAD")
    (repo / "docs.md").write_text("only documentation\n")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", "docs")
    _fake_gh(monkeypatch, {**GH_PAYLOAD, "labels": []})
    assert cli.main(["--repo-root", str(repo)]) == 0

    (repo / "src" / "pipeline.py").write_text("x = 3\n")
    _git(repo, "commit", "-q", "-am", "change the output")
    assert cli.main(["--repo-root", str(repo)]) == 1
    assert "src/pipeline.py" in capsys.readouterr().out


def test_cli_without_an_event_warns_about_uncommitted_changes(repo, monkeypatch, capsys):
    """Should say that uncommitted changes aren't checked, when run locally over a dirty tree."""
    _git(repo, "update-ref", "refs/remotes/origin/main", "HEAD")
    _fake_gh(monkeypatch, {**GH_PAYLOAD, "labels": []})
    (repo / "notes.txt").write_text("untracked\n")
    assert cli.main(["--repo-root", str(repo)]) == 0
    assert "uncommitted changes aren't included" in capsys.readouterr().err
