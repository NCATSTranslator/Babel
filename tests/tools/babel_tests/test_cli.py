"""Unit tests for the babel-tests CLI wrapper.

The reader is tested in tests/model/test_babel_test_files.py and the runner, with a real Parquet
fixture, in tests/reports/test_babel_tests.py. These cover what the CLI adds: choosing the files and
the target, the exit status, and writing a file from an issue. NodeNorm and GitHub are faked.
"""

from types import SimpleNamespace

import pytest

from src.model.babel_test_files import load_babel_test_file
from src.tools.babel_tests import cli

pytestmark = pytest.mark.unit


class FakeNodeNorm:
    """A NodeNormService in which CHEBI:1 and CHEBI:2 share a clique and nothing else exists."""

    def __init__(self, name="fake"):
        self.name = name
        self.ambiguous = {}  # ParquetNodeNorm's record of CURIEs in two compendia

    def __str__(self):
        return self.name

    def normalize_curies(self, curies, **params):
        known = {"CHEBI:1", "CHEBI:2"}
        return {
            c: {"id": {"identifier": "CHEBI:1", "label": "one"}, "type": ["biolink:SmallMolecule"]}
            if c in known
            else None
            for c in curies
        }

    def normalize_curie(self, curie, **params):
        return self.normalize_curies([curie])[curie]

    def invalidate_curie(self, curie):
        pass


@pytest.fixture
def repo(tmp_path):
    """A checkout with one passing file (issue 10) and one failing file (issue 20)."""
    directory = tmp_path / "tests" / "babel_tests"
    directory.mkdir(parents=True)
    (directory / "10.yaml").write_text(
        "issue: 10\npull_request: 11\npurpose: post-build\njustification: A test file.\nbabel_tests:\n  ResolvesWith:\n    - [CHEBI:1, CHEBI:2]\n"
    )
    (directory / "20.yaml").write_text(
        "issue: 20\npull_request: 21\npurpose: post-build\njustification: A test file.\nbabel_tests:\n  Resolves:\n    - CHEBI:404\n"
    )
    return tmp_path


@pytest.fixture
def fake_build(monkeypatch):
    """Make `--parquet-root` open a FakeNodeNorm, recording the root it was asked for."""
    opened = []

    def parquet_nodenorm(parquet_root, progress_bar=True):
        opened.append(parquet_root)
        return FakeNodeNorm(f"build at {parquet_root}")

    monkeypatch.setattr(cli.babel_tests, "ParquetNodeNorm", parquet_nodenorm)
    return opened


# CHECK


def test_check_passes_well_formed_files(repo, capsys):
    """Should exit 0 and count the files when every assertion is one babel-validation knows."""
    assert cli.main(["--repo-root", str(repo), "check"]) == 0
    assert "2 BabelTest files in tests/babel_tests, 0 problems." in capsys.readouterr().out


def test_check_fails_on_an_unknown_assertion(repo, capsys):
    """Should exit 1 and name the misspelt assertion."""
    (repo / "tests" / "babel_tests" / "30.yaml").write_text(
        "issue: 30\npull_request: 31\npurpose: post-build\njustification: A test file.\nbabel_tests:\n  ResolveWith:\n    - [CHEBI:1, CHEBI:2]\n"
    )
    assert cli.main(["--repo-root", str(repo), "check"]) == 1
    assert "`ResolveWith` is not an assertion babel-validation knows" in capsys.readouterr().out


# RUN


def test_run_exits_1_and_prints_the_failure(repo, fake_build, capsys, tmp_path):
    """Should run every file against the build's duckdb/parquet/, print only what didn't pass, and write the report."""
    out = tmp_path / "report.tsv"
    assert cli.main(["--repo-root", str(repo), "run", "--build-dir", "babel_outputs", "--out", str(out)]) == 1
    assert [str(root) for root in fake_build] == ["babel_outputs/duckdb/parquet"]
    printed = capsys.readouterr().out
    assert 'failed\t#20\tResolves ["CHEBI:404"]' in printed
    assert "#10" not in printed
    assert "3 results from 2 BabelTest files: 2 passed, 1 failed" in printed
    assert out.read_text().count("\n") == 4


def test_run_can_be_limited_to_named_issues(repo, fake_build, capsys):
    """Should run only the named issue's file, and exit 0 when it passes."""
    assert cli.main(["--repo-root", str(repo), "run", "#10", "--parquet-root", "somewhere"]) == 0
    assert "2 results from 1 BabelTest files" in capsys.readouterr().out
    with pytest.raises(ValueError, match=r"no file in tests/babel_tests for issue\(s\) \[99\]"):
        cli.main(["--repo-root", str(repo), "run", "99", "--parquet-root", "somewhere"])


def test_run_against_a_nodenorm_url_adds_the_trailing_slash(repo, monkeypatch, capsys):
    """Should hand babel-validation's client a base URL ending in a slash, which it concatenates onto."""
    urls = []
    monkeypatch.setattr(
        "babel_validation.services.nodenorm.CachedNodeNorm", lambda url: urls.append(url) or FakeNodeNorm(url)
    )
    assert cli.main(["--repo-root", str(repo), "run", "10", "--nodenorm", "https://nodenorm.example.org"]) == 0
    assert urls == ["https://nodenorm.example.org/"]


# COMPARE


def test_compare_prints_what_the_build_and_nodenorm_disagree_on(repo, fake_build, monkeypatch, capsys):
    """Should exit 1 and show both verdicts when the deployment resolves a CURIE the build doesn't."""

    class Deployed(FakeNodeNorm):
        def normalize_curies(self, curies, **params):
            return {c: {"id": {"identifier": c}, "type": []} for c in curies}

    monkeypatch.setattr(cli, "_nodenorm", lambda url: Deployed(url))
    assert cli.main(["--repo-root", str(repo), "compare", "--parquet-root", "x", "--nodenorm", "https://nn/"]) == 1
    printed = capsys.readouterr().out
    assert '#20\tResolves ["CHEBI:404"]' in printed
    assert "2 params lists from 2 issues compared" in printed
    # ResolvesWith also disagrees: the deployment puts CHEBI:1 and CHEBI:2 in different cliques.
    assert "2 disagree" in printed


def test_compare_with_github_issues_adds_issues_that_have_no_file(repo, fake_build, monkeypatch, capsys):
    """Should add each issue's assertions once, skipping committed issues, placeholders and unparsable bodies."""

    def assertions_on(issue):
        if issue.number == 40:
            raise ValueError("duplicate key")
        return {
            10: [SimpleNamespace(assertion="Resolves", param_sets=[["CHEBI:404"]])],  # has a file: not read twice
            30: [SimpleNamespace(assertion="Resolves", param_sets=[["CHEBI:1"], ["CHEBI:2"]])],
            50: [SimpleNamespace(assertion="Needed", param_sets=[[]])],
        }[issue.number]

    source = SimpleNamespace(
        get_issues_with_tests=lambda repositories: [SimpleNamespace(number=n) for n in (10, 30, 40, 50)],
        get_test_issues_from_issue=assertions_on,
    )
    monkeypatch.setattr(cli, "_github_issues", lambda: source)
    monkeypatch.setattr(cli, "_nodenorm", lambda url: FakeNodeNorm(url))
    args = ["--repo-root", str(repo), "compare", "--parquet-root", "x", "--nodenorm", "https://nn/", "--github-issues"]
    assert cli.main(args) == 0
    printed = capsys.readouterr().out
    assert "skipped #40: duplicate key" in printed
    # Issues 10 and 20 from their files (one params list each) and issue 30 from GitHub (two).
    assert "4 params lists from 3 issues compared" in printed


# IMPORT


def _fake_github(monkeypatch, tests, title="An issue\nwith a two-line title", state="closed"):
    issue = SimpleNamespace(number=1109, title=title, state=state)
    source = SimpleNamespace(
        github=SimpleNamespace(get_repo=lambda name: SimpleNamespace(get_issue=lambda number: issue)),
        get_test_issues_from_issue=lambda issue: tests,
    )
    monkeypatch.setattr(cli, "_github_issues", lambda: source)


def test_import_writes_a_file_the_reader_accepts(tmp_path, monkeypatch, capsys):
    """Should write the issue's assertions, one entry per params list, under a one-line title comment."""
    _fake_github(
        monkeypatch,
        [
            SimpleNamespace(assertion="DoesNotResolve", param_sets=[["UniProtKB:P0DP24|P0DP23|P0DP25"]]),
            SimpleNamespace(assertion="HasLabel", param_sets=[["MONDO:0005578", "no"]]),
            SimpleNamespace(assertion="DoesNotResolve", param_sets=[["UniProtKB:P0DTC1|P0DTD1"]]),
        ],
    )
    assert (
        cli.main(["--repo-root", str(tmp_path), "import", "--issue", "1109", "--pr", "1110", "--justification", "Why."])
        == 0
    )
    path = tmp_path / "tests" / "babel_tests" / "1109.yaml"
    assert path.read_text().startswith(
        "# An issue with a two-line title\nissue: 1109\npull_request: 1110\npurpose: post-build\njustification: Why.\n"
    )
    test_file = load_babel_test_file(path)
    assert test_file.assertions == {
        "DoesNotResolve": [["UniProtKB:P0DP24|P0DP23|P0DP25"], ["UniProtKB:P0DTC1|P0DTD1"]],
        # "no" must come back a string: yaml.safe_dump quotes what YAML 1.1 would read as a boolean.
        "HasLabel": [["MONDO:0005578", "no"]],
    }
    assert "Wrote tests/babel_tests/1109.yaml" in capsys.readouterr().out


def test_import_without_a_pull_request_writes_none(tmp_path, monkeypatch):
    """Should leave `pull_request` out of the file for an issue that was closed by hand."""
    _fake_github(monkeypatch, [SimpleNamespace(assertion="Resolves", param_sets=[["CHEBI:1"]])])
    assert cli.main(["--repo-root", str(tmp_path), "import", "--issue", "1109", "--justification", "Why."]) == 0
    path = tmp_path / "tests" / "babel_tests" / "1109.yaml"
    assert "pull_request" not in path.read_text()
    assert load_babel_test_file(path).pull_requests == ()


def test_import_refuses_to_replace_a_file_or_write_an_empty_one(tmp_path, monkeypatch):
    """Should raise for an issue with no BabelTests, and for an existing file unless --force is given."""
    _fake_github(monkeypatch, [])
    with pytest.raises(RuntimeError, match="has no BabelTests to import"):
        cli.main(["--repo-root", str(tmp_path), "import", "--issue", "1109", "--pr", "1110", "--justification", "Why."])

    _fake_github(monkeypatch, [SimpleNamespace(assertion="Resolves", param_sets=[["CHEBI:1"]])])
    assert (
        cli.main(["--repo-root", str(tmp_path), "import", "--issue", "1109", "--pr", "1110", "--justification", "Why."])
        == 0
    )
    with pytest.raises(RuntimeError, match="pass --force to replace it"):
        cli.main(["--repo-root", str(tmp_path), "import", "--issue", "1109", "--pr", "1110", "--justification", "Why."])
    assert (
        cli.main(
            [
                "--repo-root",
                str(tmp_path),
                "import",
                "--issue",
                "1109",
                "--pr",
                "1110",
                "--justification",
                "Why.",
                "--force",
            ]
        )
        == 0
    )
