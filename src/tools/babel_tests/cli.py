"""``babel-tests`` — check, run and import the BabelTest files in ``tests/babel_tests/``.

::

    uv run babel-tests check                          # are the files well formed? (offline)
    uv run babel-tests run --build-dir babel_outputs  # against a build's Parquet exports
    uv run babel-tests run --nodenorm https://nodenormalization-sri.renci.org/
    uv run babel-tests run 1109 1285 --build-dir ...  # only these issues' files
    uv run babel-tests import --issue 1285 --pr 1131 --justification "..."  # write tests/babel_tests/1285.yaml
    uv run babel-tests compare --build-dir ... --nodenorm https://... --github-issues

``run`` exits 1 if any assertion fails. Against a build it is the same code as the pipeline's
``run_babel_tests`` rule; against a NodeNorm URL it is the same assertions through babel-validation's
own client, which is how to see what a deployment says before or after a release.

``compare`` runs the same assertions against a build's Parquet exports and against the NodeNorm
that build was loaded into, and prints every assertion the two disagree on. The build check answers
from the exports, so this is what shows it answers as NodeNorm would. ``--github-issues`` adds the
assertions on every Babel issue, open or closed, to the committed files: a much larger sample, and
one that includes assertions that fail.

``import`` copies an issue's ``babel_tests`` block (or its one-line markers) into a file, using
babel-validation's parser so the file holds exactly what babel-validation would run. It needs a
GitHub token in ``GITHUB_TOKEN``; ``GITHUB_TOKEN=$(gh auth token)`` works. The file's ``purpose`` is ``post-build`` unless
``--purpose`` says otherwise, and ``--justification`` says why it is kept in the repository rather
than only on the issue (``docs/PullRequests.md``).
"""

import argparse
import logging
import os
import sys
from pathlib import Path

import yaml

from src.model.babel_test_files import (
    BABEL_TESTS_DIR,
    PURPOSES,
    BabelTestFile,
    load_babel_test_file,
    load_babel_test_files,
)
from src.reports import babel_tests
from src.util import get_repo_root

# The repository whose issues `import` reads. BabelTests about Babel's output live on Babel's issues.
REPOSITORY = "NCATSTranslator/Babel"


def _selected(repo_root: Path, issues: list[str]):
    """Every BabelTest file, or only those for the named issues; raises if a named one doesn't exist."""
    test_files = load_babel_test_files(repo_root)
    if not issues:
        return test_files
    wanted = {int(issue.lstrip("#")) for issue in issues}
    missing = sorted(wanted - {test_file.issue for test_file in test_files})
    if missing:
        raise ValueError(f"no file in {BABEL_TESTS_DIR} for issue(s) {missing}")
    return [test_file for test_file in test_files if test_file.issue in wanted]


def check(args) -> int:
    """Check every file's structure and, through babel-validation, its assertion names and parameters."""
    test_files = load_babel_test_files(args.repo_root)
    problems = [problem for test_file in test_files for problem in babel_tests.handler_problems(test_file)]
    for problem in problems:
        print(problem)
    print(f"{len(test_files)} BabelTest files in {BABEL_TESTS_DIR}, {len(problems)} problems.")
    return 1 if problems else 0


def run(args) -> int:
    """Run the files against a build or a deployed NodeNorm, print the failures, and write the report if asked."""
    test_files = _selected(args.repo_root, args.issues)
    if args.nodenorm:
        nodenorm = _nodenorm(args.nodenorm)
    else:
        parquet_root = args.parquet_root or args.build_dir / "duckdb" / "parquet"
        nodenorm = babel_tests.ParquetNodeNorm(parquet_root, progress_bar=False)
    rows = babel_tests.evaluate(test_files, nodenorm)
    if args.out:
        babel_tests.write_report(rows, args.out)
    for row in rows:
        if row["status"] != babel_tests.PASSED:
            print(f"{row['status']}\t#{row['issue']}\t{row['assertion']} {row['params']}\t{row['message']}")
    print(f"{nodenorm}: {babel_tests.summarize(rows)}")
    return 1 if any(row["status"] == babel_tests.FAILED for row in rows) else 0


def _github_issues():
    """babel-validation's reader of BabelTests on GitHub issues, for Babel's repository."""
    from babel_validation.sources.github.github_issues_test_cases import GitHubIssuesTestCases

    token = os.environ.get("GITHUB_TOKEN", "")
    if not token:
        raise RuntimeError("This needs a GitHub token in GITHUB_TOKEN (GITHUB_TOKEN=$(gh auth token))")
    return GitHubIssuesTestCases(token, [REPOSITORY])


def _assertions_on(source, issue) -> dict[str, list[list[str]]]:
    """An issue's BabelTests as assertion name -> params lists, parsed by babel-validation."""
    assertions: dict[str, list[list[str]]] = {}
    for test in source.get_test_issues_from_issue(issue):
        assertions.setdefault(test.assertion, []).extend(list(params) for params in test.param_sets)
    return assertions


def _nodenorm(url: str):
    """babel-validation's client for a deployed NodeNorm."""
    from babel_validation.services.nodenorm import CachedNodeNorm

    return CachedNodeNorm(url if url.endswith("/") else url + "/")


def compare(args) -> int:
    """Run the same assertions against a build's exports and a NodeNorm, and print where they disagree."""
    test_files = load_babel_test_files(args.repo_root)
    if args.github_issues:
        source = _github_issues()
        committed = {test_file.issue for test_file in test_files}
        for issue in source.get_issues_with_tests([REPOSITORY]):
            if issue.number in committed:
                continue
            try:
                assertions = _assertions_on(source, issue)
            except ValueError as err:
                print(f"skipped #{issue.number}: {err}")
                continue
            # `Needed` is the placeholder for an issue with no real assertion yet: nothing to compare.
            assertions = {name: lists for name, lists in assertions.items() if name.lower() != "needed"}
            if assertions:
                path = args.repo_root / BABEL_TESTS_DIR / f"{issue.number}.yaml"
                # Never written: a stand-in for the issue's block, so its purpose is only there to fill the field.
                test_files.append(
                    BabelTestFile(
                        path=path,
                        issue=issue.number,
                        pull_requests=(),
                        purpose="long-term",
                        justification=f"Read from #{issue.number} by `babel-tests compare --github-issues`.",
                        assertions=assertions,
                    )
                )

    parquet_root = args.parquet_root or args.build_dir / "duckdb" / "parquet"
    stand_in = babel_tests.ParquetNodeNorm(parquet_root, progress_bar=False)
    disagreements = babel_tests.compare_backends(test_files, stand_in, _nodenorm(args.nodenorm))
    for disagreement in disagreements:
        print(f"#{disagreement['file'].removesuffix('.yaml')}\t{disagreement['assertion']} {disagreement['params']}")
        print(f"    build:    {disagreement['first']}")
        print(f"    nodenorm: {disagreement['second']}")
    params_lists = sum(len(lists) for test_file in test_files for lists in test_file.assertions.values())
    print(
        f"{params_lists} params lists from {len(test_files)} issues compared between {stand_in} and {args.nodenorm}: "
        f"{len(disagreements)} disagree. {len(stand_in.ambiguous)} CURIEs are in more than one compendium."
    )
    return 1 if disagreements else 0


def import_issue(args) -> int:
    """Write ``tests/babel_tests/<issue>.yaml`` from the BabelTests on a GitHub issue."""
    path = args.repo_root / BABEL_TESTS_DIR / f"{args.issue}.yaml"
    if path.exists() and not args.force:
        raise RuntimeError(f"{path} exists; add this pull request to it by hand, or pass --force to replace it")

    source = _github_issues()
    issue = source.github.get_repo(REPOSITORY).get_issue(args.issue)
    # One params list per entry; a single parameter is written bare, as it would be on the issue.
    assertions = {
        name: [params[0] if len(params) == 1 else params for params in lists]
        for name, lists in _assertions_on(source, issue).items()
    }
    if not assertions:
        raise RuntimeError(f"{REPOSITORY}#{args.issue} has no BabelTests to import")

    content = {
        "issue": args.issue,
        "pull_request": args.pr,
        "purpose": args.purpose,
        "justification": args.justification,
        "babel_tests": assertions,
    }
    if args.pr is None:
        del content["pull_request"]
    path.parent.mkdir(parents=True, exist_ok=True)
    # The title as a comment, so the directory can be read without opening each issue. It is someone
    # else's text: one line, and only ever inside a YAML comment.
    title = " ".join(issue.title.split())
    path.write_text(f"# {title}\n" + yaml.safe_dump(content, sort_keys=False, allow_unicode=True, width=120))
    test_file = load_babel_test_file(path)
    problems = babel_tests.handler_problems(test_file)
    for problem in problems:
        print(problem)
    print(
        f"Wrote {path.relative_to(args.repo_root)} from {REPOSITORY}#{args.issue} ({issue.state}): "
        f"{sum(len(lists) for lists in test_file.assertions.values())} params lists, {len(problems)} problems."
    )
    return 1 if problems else 0


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="babel-tests", description=__doc__.split("\n\n")[0])
    parser.add_argument(
        "--repo-root", type=Path, default=get_repo_root(), help="The checkout to read (default: this one)."
    )
    parser.add_argument("--verbose", action="store_true", help="Show INFO logging: DuckDB's settings, each request.")
    commands = parser.add_subparsers(dest="command", required=True)

    commands.add_parser("check", help="Check that every file is well formed.").set_defaults(function=check)

    run_parser = commands.add_parser("run", help="Run the files against a build or a deployed NodeNorm.")
    run_parser.add_argument("issues", nargs="*", help="Only these issues' files (default: all).")
    target = run_parser.add_mutually_exclusive_group(required=True)
    target.add_argument("--build-dir", type=Path, help="A build's output directory (reads its duckdb/parquet/).")
    target.add_argument("--parquet-root", type=Path, help="A directory of filename=<Compendium>/ Parquet exports.")
    target.add_argument("--nodenorm", help="A NodeNorm base URL to run against instead.")
    run_parser.add_argument("--out", type=Path, help="Write every result to this TSV.")
    run_parser.set_defaults(function=run)

    compare_parser = commands.add_parser("compare", help="Find assertions a build and a NodeNorm disagree on.")
    build = compare_parser.add_mutually_exclusive_group(required=True)
    build.add_argument("--build-dir", type=Path, help="A build's output directory (reads its duckdb/parquet/).")
    build.add_argument("--parquet-root", type=Path, help="A directory of filename=<Compendium>/ Parquet exports.")
    compare_parser.add_argument("--nodenorm", required=True, help="The NodeNorm that build was loaded into.")
    compare_parser.add_argument(
        "--github-issues", action="store_true", help="Also compare the BabelTests on every Babel issue."
    )
    compare_parser.set_defaults(function=compare)

    import_parser = commands.add_parser("import", help="Write a file from the BabelTests on an issue.")
    import_parser.add_argument("--issue", type=int, required=True, help="The issue number.")
    import_parser.add_argument(
        "--pr", type=int, help="The pull request that closes it. Leave out only for an issue closed by hand."
    )
    import_parser.add_argument(
        "--purpose",
        choices=PURPOSES,
        default="post-build",
        help="Why the file is in the repository rather than only on the issue (default: post-build).",
    )
    import_parser.add_argument(
        "--justification", required=True, help="Why, in a sentence a reviewer can judge (docs/PullRequests.md)."
    )
    import_parser.add_argument("--force", action="store_true", help="Replace an existing file.")
    import_parser.set_defaults(function=import_issue)

    args = parser.parse_args(argv)
    if not args.verbose:
        # connect_duckdb() logs every DuckDB setting (some two hundred lines), babel-validation logs
        # each request with its CURIEs, and loading the Biolink Model logs its imports. All of it
        # belongs in a build's log and none of it around one command's answer. Warnings still show.
        logging.disable(logging.INFO)
    try:
        return args.function(args)
    finally:
        logging.disable(logging.NOTSET)


if __name__ == "__main__":
    sys.exit(main())
