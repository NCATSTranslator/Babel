"""``babel-check-pr`` — does this pull request say what it does to Babel's output?

Run it on the branch of an open pull request before pushing::

    uv run babel-check-pr

That reads the pull request's number, description, labels and base branch from ``gh pr view``, and
compares the checkout with where it left that base branch. In GitHub Actions the same facts come
from the event file instead, so the job needs no token and makes no API call::

    python -m src.tools.output_tracking.cli --event-path "$GITHUB_EVENT_PATH" --base HEAD^1

Prints what is missing and exits 1, or prints one line and exits 0. The rule is in
``docs/PullRequests.md``; the decision is ``check.check_pull_request()``.
"""

import argparse
import json
import subprocess
import sys
from pathlib import Path

from src.tools.output_tracking.check import ChangedFile, PullRequest, check_pull_request


def _git(repo_root: Path, *args: str) -> str:
    """Run git in ``repo_root`` and return its output, raising with git's own message on failure."""
    result = subprocess.run(["git", "-C", str(repo_root), *args], capture_output=True, text=True)
    if result.returncode != 0:
        raise RuntimeError(f"git {' '.join(args)} failed: {result.stderr.strip()}")
    return result.stdout


def changed_files(repo_root: Path, base: str, head: str) -> list[ChangedFile]:
    """The files that differ between ``base`` and ``head``.

    ``--no-renames`` reports a moved file as one deletion and one addition, so a BabelTest file
    renamed to another issue's number is checked as the new file it is.
    """
    listing = _git(repo_root, "diff", "--name-status", "--no-renames", "-z", base, head)
    fields = [field for field in listing.split("\0") if field]
    return [ChangedFile(status=status, path=path) for status, path in zip(fields[::2], fields[1::2])]


def pull_request_from_event(event_path: Path) -> PullRequest:
    """Read the pull request out of a GitHub Actions ``pull_request`` event file."""
    event = json.loads(Path(event_path).read_text(encoding="utf-8"))
    if "pull_request" not in event:
        raise ValueError(f"{event_path} is not a pull_request event")
    data = event["pull_request"]
    return PullRequest(
        number=data["number"],
        body=data.get("body") or "",
        labels=frozenset(label["name"] for label in data.get("labels", [])),
        author=(data.get("user") or {}).get("login", ""),
    )


def pull_request_from_gh(repo_root: Path, selector: str | None) -> tuple[PullRequest, str]:
    """Ask ``gh`` for a pull request (the current branch's if ``selector`` is None) and its base branch."""
    command = ["gh", "pr", "view", "--json", "number,body,labels,author,baseRefName"]
    if selector:
        command.insert(3, selector)
    try:
        result = subprocess.run(command, cwd=repo_root, capture_output=True, text=True)
    except FileNotFoundError as err:
        raise RuntimeError("babel-check-pr needs the GitHub CLI (`gh`) unless --event-path is given") from err
    if result.returncode != 0:
        raise RuntimeError(f"gh pr view failed: {result.stderr.strip()}")
    data = json.loads(result.stdout)
    pull_request = PullRequest(
        number=data["number"],
        body=data.get("body") or "",
        labels=frozenset(label["name"] for label in data.get("labels", [])),
        author=(data.get("author") or {}).get("login", ""),
    )
    return pull_request, data["baseRefName"]


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(
        prog="babel-check-pr",
        description="Check that a pull request records its effect on Babel's output (docs/PullRequests.md).",
    )
    parser.add_argument("pull_request", nargs="?", help="Pull request number or URL; default: the current branch's.")
    parser.add_argument("--event-path", type=Path, help="A GitHub Actions pull_request event file; `gh` is not used.")
    parser.add_argument("--base", help="Commit to diff from. Default: where HEAD left origin/<base branch>.")
    parser.add_argument("--head", default="HEAD", help="Commit to diff to (default: HEAD).")
    parser.add_argument("--repo-root", type=Path, default=Path.cwd(), help="The checkout to read (default: here).")
    args = parser.parse_args(argv)

    repo_root = args.repo_root
    if args.event_path:
        if not args.base:
            parser.error("--event-path needs --base (in a pull_request job's merge checkout, HEAD^1)")
        pull_request, base = pull_request_from_event(args.event_path), args.base
    else:
        pull_request, base_branch = pull_request_from_gh(repo_root, args.pull_request)
        base = args.base or _git(repo_root, "merge-base", f"origin/{base_branch}", args.head).strip()

    problems = check_pull_request(pull_request, changed_files(repo_root, base, args.head), repo_root)
    if problems:
        print(f"Pull request #{pull_request.number} doesn't yet record its effect on Babel's output:\n")
        for problem in problems:
            print(f"- {problem}")
        return 1
    print(f"Pull request #{pull_request.number} records its effect on Babel's output, or has none to record.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
