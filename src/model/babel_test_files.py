"""Read and check the BabelTest files in ``tests/babel_tests/``.

A pull request that changes Babel's output states the effect as BabelTests: assertions about which
CURIEs normalize, with what, as what type and under what label. They belong on the issue the pull
request closes, where babel-validation runs them against every deployed NodeNorm and, once the
issue closes, keeps running them as regression tests. A file in ``tests/babel_tests/`` is the
exception, kept for one of the reasons in ``PURPOSES`` and saying why in ``justification``, so a
reviewer can judge whether it should be on an issue instead. ``docs/PullRequests.md`` has the
rule; this module is the one reader of the files::

    # tests/babel_tests/1109.yaml
    issue: 1109
    pull_request: 1110
    purpose: post-build
    justification: Check on the next build, before it is deployed, that the three malformed CURIEs are gone.
    babel_tests:
      DoesNotResolve:
        - "UniProtKB:P0DP24|P0DP23|P0DP25"
      DoesNotResolveWith:
        - ["NCIT:C16375", "UniProtKB:P0DP24"]

A pull request with no issue to close gives the file its own number, as ``issue`` too: GitHub numbers
issues and pull requests together, so no other file can want that name.

The ``babel_tests`` mapping has the syntax of the block on an issue (``docs/Triage.md``). The
checks here are structural only: whether an assertion name exists, and whether it has been given
the right number of parameters, is babel-validation's to say.

"""

import re
from dataclasses import dataclass
from pathlib import Path

import yaml

# Where the files live, relative to the repository root. One flat directory: the file name is the
# issue number (or, for a pull request without an issue, its own number), so two pull requests for
# one issue meet in one file instead of drifting apart.
BABEL_TESTS_DIR = "tests/babel_tests"

# The only keys a file may have. An unknown key is an error and not ignored, because a misspelt
# `babel_test:` would otherwise be a file that asserts nothing and passes.
_ALLOWED_KEYS = {"issue", "pull_request", "purpose", "justification", "babel_tests"}

# Why a BabelTest is in the repository rather than only on an issue, which is where it belongs by
# default. Each value decides what happens to the file at a release (draft_release_notes.py):
# - `post-build`: an assumption worth checking against a build's own output as soon as it finishes,
#   before it is deployed. The release's draft lists it as a check, and deletes it in the commit that
#   adds the note.
# - `no-issue`: it couldn't be put on an issue (GitHub was down, or there was no way to write one;
#   a sub-issue is the route for an issue nobody here can edit). The next release's draft asks for
#   it to be moved onto one.
# - `long-term`: some other reason to keep it here for good, which `justification` has to give.
PURPOSES = ("post-build", "no-issue", "long-term")

# What an assertion name looks like; the same pattern babel-validation applies to issue bodies.
_ASSERTION_NAME = re.compile(r"^[A-Za-z][A-Za-z0-9_]{0,63}$")

# `Needed` is babel-validation's placeholder for "this issue has no real assertion yet", and it
# always fails. That is right for an open issue and wrong here, where every file must pass on the
# next build.
_PLACEHOLDER_ASSERTION = "needed"


class _UniqueKeyLoader(yaml.SafeLoader):
    """A ``SafeLoader`` that refuses a mapping with a repeated key.

    YAML keeps only the last of two equal keys, so a file with two ``ResolvesWith:`` blocks would
    run the second and silently drop the first: the assertions a reviewer read would not be the
    ones the build checks.

    Only the keys written in the mapping itself are compared. A merge key (``<<: *anchor``) is
    skipped, both because it has no constructor of its own (``SafeConstructor`` resolves it when it
    flattens the mapping, after this check) and because a key written beside one is YAML's way to
    override what was merged in, not a repeat.
    """

    def construct_mapping(self, node, deep=False):
        seen = set()
        for key_node, _ in node.value:
            if key_node.tag == "tag:yaml.org,2002:merge":
                continue
            key = self.construct_object(key_node, deep=deep)
            try:
                repeated = key in seen
            except TypeError as err:
                # A key such as `? [a, b]` is a list, which can't be compared this way; raising a
                # YAMLError makes it a reported problem in the file, not a traceback.
                raise yaml.constructor.ConstructorError(
                    None, None, f"the key {key!r} is not a string or a number", key_node.start_mark
                ) from err
            if repeated:
                raise yaml.constructor.ConstructorError(
                    None, None, f"the key {key!r} appears twice", key_node.start_mark
                )
            seen.add(key)
        return super().construct_mapping(node, deep=deep)


@dataclass(frozen=True)
class BabelTestFile:
    """One ``tests/babel_tests/<issue>.yaml``, checked and normalized.

    ``pull_requests`` is empty for an issue that was closed by hand. ``assertions`` maps each assertion name, as written, to its params lists: every entry under an
    assertion is one list of strings, whether the file wrote it as a bare string or as a list.
    """

    path: Path
    issue: int
    pull_requests: tuple[int, ...]
    purpose: str
    justification: str
    assertions: dict[str, list[list[str]]]

    def curies_and_params(self) -> list[str]:
        """Every parameter of every assertion, in file order (labels and types included)."""
        return [param for lists in self.assertions.values() for params in lists for param in params]


def _is_int(value) -> bool:
    """True for a positive integer. ``bool`` is a subclass of ``int``, so ``issue: yes`` is excluded."""
    return isinstance(value, int) and not isinstance(value, bool) and value > 0


def _pull_requests(value, problems: list[str]) -> tuple[int, ...]:
    """Normalize ``pull_request`` (one number, or a list once a later pull request amends the file).

    Absent means the issue was closed by hand, with no pull request to name: found fixed in a
    release, say. That is the only reason to leave it out.
    """
    if value is None:
        return ()
    numbers = value if isinstance(value, list) else [value]
    if not numbers or not all(_is_int(number) for number in numbers):
        problems.append(f"`pull_request` must be a pull request number or a list of them, not {value!r}")
        return ()
    return tuple(numbers)


def _params_lists(name: str, value, problems: list[str]) -> list[list[str]]:
    """Normalize one assertion's entries into params lists, recording anything that isn't a string."""
    entries = value if isinstance(value, list) else [value]
    if not entries:
        problems.append(f"`{name}` has no entries")
    lists = []
    for entry in entries:
        params = entry if isinstance(entry, list) else [entry]
        if not params:
            problems.append(f"`{name}` has an empty params list")
            continue
        not_strings = [param for param in params if not isinstance(param, str)]
        if not_strings:
            # YAML 1.1 reads an unquoted `no`, `on` or `1.5` as a boolean or a number, which is the
            # usual way a label or a CURIE-like value stops being a string.
            problems.append(f"`{name}` has parameters that are not strings (quote them): {not_strings!r}")
            continue
        if any(not param.strip() for param in params):
            problems.append(f"`{name}` has an empty parameter in {params!r}")
            continue
        lists.append(list(params))
    return lists


def load_babel_test_file(path: Path) -> BabelTestFile:
    """Read one BabelTest file from disk; see ``parse_babel_test_file()``."""
    path = Path(path)
    return parse_babel_test_file(path.read_text(encoding="utf-8"), path)


def parse_babel_test_file(text: str, path: Path) -> BabelTestFile:
    """Check the text of the BabelTest file at ``path``, raising ``ValueError`` that lists everything wrong.

    ``path`` names the file in messages and decides the issue number it must hold; the text need
    not come from disk (the release drafter may read it from a commit). All the problems are
    reported at once, so a file with three mistakes needs one round trip through CI and not three.
    """
    path = Path(path)
    try:
        # Not yaml.safe_load(), which can't reject a repeated key; _UniqueKeyLoader is a SafeLoader
        # subclass, so it constructs the same plain types and no Python objects.
        content = yaml.load(text, Loader=_UniqueKeyLoader)
    except yaml.YAMLError as err:
        raise ValueError(f"{path}: not valid YAML: {err}") from err
    if not isinstance(content, dict):
        raise ValueError(f"{path}: must be a mapping with the keys {sorted(_ALLOWED_KEYS)}")

    problems: list[str] = []
    unknown = sorted(str(key) for key in set(content) - _ALLOWED_KEYS)
    if unknown:
        problems.append(f"unknown keys {unknown}; the only keys are {sorted(_ALLOWED_KEYS)}")

    issue = content.get("issue")
    if not _is_int(issue):
        problems.append(f"`issue` must be an issue number, not {issue!r}")
    elif path.stem != str(issue):
        problems.append(f"the file for issue {issue} must be named {issue}.yaml")

    pull_requests = _pull_requests(content.get("pull_request"), problems)

    purpose = content.get("purpose")
    if purpose not in PURPOSES:
        problems.append(f"`purpose` must be one of {list(PURPOSES)}, not {purpose!r}")
    justification = content.get("justification")
    if not isinstance(justification, str) or not justification.strip():
        problems.append("`justification` must say why this BabelTest is kept here rather than only on an issue")

    assertions: dict[str, list[list[str]]] = {}
    babel_tests = content.get("babel_tests")
    if not isinstance(babel_tests, dict) or not babel_tests:
        problems.append("`babel_tests` must be a mapping of assertion names to their parameters")
    else:
        for name, value in babel_tests.items():
            if not isinstance(name, str) or not _ASSERTION_NAME.match(name):
                problems.append(f"{name!r} is not an assertion name")
            elif name.lower() == _PLACEHOLDER_ASSERTION:
                problems.append("`Needed` is a placeholder that always fails; write the real assertion")
            else:
                assertions[name] = _params_lists(name, value, problems)

    if problems:
        raise ValueError(f"{path}: " + "; ".join(problems))
    return BabelTestFile(
        path=path,
        issue=issue,
        pull_requests=pull_requests,
        purpose=purpose,
        justification=justification.strip(),
        assertions=assertions,
    )


def is_babel_test_path(path: str) -> bool:
    """True for a repository-relative path that is a ``*.yaml`` directly in ``BABEL_TESTS_DIR``.

    These are the files ``find_babel_test_files()`` reads. A ``*.yaml`` whose name isn't a number
    is still one: reading it is what reports that it is misnamed.
    """
    directory, _, name = path.rpartition("/")
    return directory == BABEL_TESTS_DIR and name.endswith(".yaml")


def is_stray_babel_test_path(path: str) -> bool:
    """True for a file under ``BABEL_TESTS_DIR`` that nothing reads: a ``.yml``, a note, a subdirectory.

    Every file there is meant to be a BabelTest file, and one that isn't read asserts nothing while
    looking as if it does, so the checks reject it rather than skip it.
    """
    return path.startswith(BABEL_TESTS_DIR + "/") and not is_babel_test_path(path)


def find_babel_test_files(repo_root: Path) -> list[Path]:
    """Every ``*.yaml`` in the BabelTest directory under ``repo_root``, sorted by issue number."""
    directory = Path(repo_root) / BABEL_TESTS_DIR
    # Sort numerically where the name is a number, so 906 comes before 1109; a misnamed file sorts
    # last and is then rejected by load_babel_test_file().
    return sorted(
        directory.glob("*.yaml"), key=lambda p: (not p.stem.isdigit(), int(p.stem) if p.stem.isdigit() else 0, p.name)
    )


def load_babel_test_files(repo_root: Path) -> list[BabelTestFile]:
    """Read every BabelTest file under ``repo_root``, raising ``ValueError`` for all the bad ones at once."""
    files, errors = [], []
    for path in find_babel_test_files(repo_root):
        try:
            files.append(load_babel_test_file(path))
        except ValueError as err:
            errors.append(str(err))
    if errors:
        raise ValueError("\n".join(errors))
    return files
