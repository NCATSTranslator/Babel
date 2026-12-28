"""Checks on the coding-agent instruction files (`AGENTS.md`).

Every agent instruction file in this repository is an `AGENTS.md`, and there are no `CLAUDE.md` files
(`docs/AgentInstructions.md`). Claude Code reads a directory's `AGENTS.md` only when that
directory has no `CLAUDE.md`, so a `CLAUDE.md` added anywhere, by hand or by `/init`, silently hides
the `AGENTS.md` beside it from Claude Code. The root `AGENTS.md` also lists every directory that has
its own `AGENTS.md`, and that list is the only way an agent that doesn't load nested files learns
they exist, so it is checked against the files too. And since no `CLAUDE.md` is tracked, a path to
one anywhere in the repository (`docs/sources/CLAUDE.md`) is a dead reference left over from the
rename to `AGENTS.md`, which no link checker sees when it sits in a code span or a docstring.

Every check asks Git for the tracked files rather than walking the tree, through `tracked_files()`
in `tests/conftest.py` (its docstring says why).
"""

import re
from pathlib import Path, PurePosixPath

import pytest

from tests.conftest import REPO_ROOT, tracked_files

pytestmark = pytest.mark.unit

ROOT_AGENTS_MD = REPO_ROOT / "AGENTS.md"
DIRECTORY_SECTION_HEADING = "## Directory-scoped instructions"

# Every file name Claude Code loads as project instructions in place of an AGENTS.md. `.claude/CLAUDE.md`
# needs no pattern of its own: `**/` matches inside dot-directories too.
CLAUDE_INSTRUCTION_PATHSPECS = (":(glob,icase)**/CLAUDE.md", ":(glob,icase)**/CLAUDE.local.md")

# Every AGENTS.md in any letter case, so a misspelt `agents.md` is caught rather than overlooked.
AGENTS_MD_PATHSPEC = ":(glob,icase)**/AGENTS.md"


def _repo_relative(*pathspecs: str) -> list[PurePosixPath]:
    """Tracked files matching any of `pathspecs`, as repo-relative POSIX paths."""
    return [PurePosixPath(path.relative_to(REPO_ROOT).as_posix()) for path in tracked_files(*pathspecs)]


def _directories_listed_in_root_agents_md() -> set[str]:
    """The directories named by the list items in root `AGENTS.md`'s directory section.

    Each item names its directories in backticks before an em-dash and describes them after it
    (`` - `src/tools/` (plus `src/tools/slurm/`) — the convention ``). Only that head counts, so a
    directory mentioned in a description, or in prose around the list, isn't taken as listed.
    """
    text = ROOT_AGENTS_MD.read_text(encoding="utf-8")
    start = text.index(DIRECTORY_SECTION_HEADING) + len(DIRECTORY_SECTION_HEADING)
    end = text.find("\n## ", start)
    section = text[start:] if end == -1 else text[start:end]

    # Each top-level list item, with its indented continuation lines.
    items = re.findall(r"^- (.*(?:\n[ \t]+\S.*)*)", section, flags=re.MULTILINE)
    return {directory for item in items for directory in re.findall(r"`([^`\s]+/)`", item.split(" — ", 1)[0])}


# NO CLAUDE.md


def test_no_claude_md_is_tracked():
    """No tracked file should be named CLAUDE.md or CLAUDE.local.md, in any directory (`.claude/`
    included) or letter case: Claude Code would read it instead of the AGENTS.md beside it."""
    claude_mds = _repo_relative(*CLAUDE_INSTRUCTION_PATHSPECS)
    assert not claude_mds, (
        f"Found {', '.join(map(str, claude_mds))}. This repository keeps agent instructions in "
        "AGENTS.md only: Claude Code reads a directory's AGENTS.md only when there is no CLAUDE.md "
        "beside it. Merge the file's content into that directory's AGENTS.md (creating one if "
        "needed, and listing it in root AGENTS.md) and delete the CLAUDE.md."
    )


# NO PATH TO A CLAUDE.md

# Where a reference to a CLAUDE.md can be: a URL, which is matched whole so that its tail isn't taken
# for a path; a path with at least one segment before the name (`docs/sources/CLAUDE.md`,
# `../CLAUDE.md`); or the bare name as a Markdown link target (`](CLAUDE.md)`, `](/CLAUDE.md)`). A
# bare `CLAUDE.md` in prose names the file kind, as in "never add a CLAUDE.md", and is not a
# reference to one. `*` can't be part of a path, so the glob pathspecs above (`**/CLAUDE.md`) aren't
# matched.
CLAUDE_MD_REFERENCE_RE = re.compile(
    r"""(?P<url>https?://[^\s<>()\[\]"'`]+)"""
    r"|(?P<path>/?[\w.~-][\w.~/-]*/CLAUDE(?:\.local)?\.md)(?!\w)"
    r"|\]\((?P<link>(?:\.?/)?CLAUDE(?:\.local)?\.md)(?:#[^)]*)?\)"
)

# A CLAUDE.md on this repository's `main`. A URL naming a tag or commit from before the rename to
# AGENTS.md still works, so only `main` counts. It ends at the file name, because the URL matched above
# can carry a fragment, or the punctuation that follows it in the text (`CLAUDE.md.`, `CLAUDE.md**`).
BABEL_MAIN_CLAUDE_MD_URL_RE = re.compile(
    r"https?://github\.com/NCATSTranslator/Babel/(?:blob|raw)/main/(?:.*/)?CLAUDE(?:\.local)?\.md(?!\w)",
    flags=re.IGNORECASE,
)


def _is_outside_the_repository(path: str) -> bool:
    """Whether a matched path names a CLAUDE.md that is not one of the repository's own files: one in
    a user's home directory (`~/.claude/CLAUDE.md`), the `.claude/CLAUDE.md` file name Claude Code
    reads, which this file's own comments and `docs/AgentInstructions.md` mention as a kind of file,
    or an absolute file system path (`/etc/claude-code/CLAUDE.md`). GitHub resolves a link starting
    with `/` from the repository root, so an absolute path whose first segment exists there
    (`/docs/sources/CLAUDE.md`) is one of ours."""
    if path.startswith("~") or PurePosixPath(path).parent.name == ".claude":
        return True
    return path.startswith("/") and not (REPO_ROOT / PurePosixPath(path).parts[1]).exists()


def _dead_claude_md_paths(text: str) -> list[str]:
    """Every reference in `text` to a CLAUDE.md in this repository, all of them dead because
    `test_no_claude_md_is_tracked()` guarantees there are none."""
    dead = []
    for match in CLAUDE_MD_REFERENCE_RE.finditer(text):
        if match["url"]:
            if url := BABEL_MAIN_CLAUDE_MD_URL_RE.match(match["url"]):
                dead.append(url[0])
        elif match["link"]:
            dead.append(match["link"])
        elif not _is_outside_the_repository(match["path"]):
            dead.append(match["path"])
    return dead


@pytest.mark.parametrize(
    "text, expected",
    [
        # Paths to a file in this repository, however they are written.
        ("see `docs/sources/CLAUDE.md`", ["docs/sources/CLAUDE.md"]),
        ("see tests/CLAUDE.local.md:", ["tests/CLAUDE.local.md"]),
        ("[conventions](../sources/CLAUDE.md#xrefs)", ["../sources/CLAUDE.md"]),
        ("[here](CLAUDE.md)", ["CLAUDE.md"]),
        ("[here](./CLAUDE.md#heading)", ["./CLAUDE.md"]),
        ("[from the root](/CLAUDE.md)", ["/CLAUDE.md"]),
        ("[from the root](/docs/sources/CLAUDE.md)", ["/docs/sources/CLAUDE.md"]),
        (
            "https://github.com/NCATSTranslator/Babel/blob/main/docs/sources/CLAUDE.md#xrefs",
            ["https://github.com/NCATSTranslator/Babel/blob/main/docs/sources/CLAUDE.md"],
        ),
        # A URL runs up to the next space, so it takes in any punctuation or markup written after it.
        *(
            (
                f"See https://github.com/NCATSTranslator/Babel/blob/main/tests/CLAUDE.md{after}",
                ["https://github.com/NCATSTranslator/Babel/blob/main/tests/CLAUDE.md"],
            )
            for after in (".", ",", ":", "|", "**", "\\n")
        ),
        # The kind of file, or a pattern for one, rather than a path to one.
        ("never add a `CLAUDE.md`", []),
        ("`AGENTS.md`/`CLAUDE.md`", []),
        (":(glob,icase)**/CLAUDE.md", []),
        ("the `.claude/CLAUDE.md` file name", []),
        ("docs/sources/CLAUDE.mdx", []),
        ("https://github.com/NCATSTranslator/Babel/blob/main/docs/sources/CLAUDE.mdx", []),
        # A file outside this repository, or a version of it that does have the file.
        ("~/.claude/CLAUDE.md", []),
        ("~/work/CLAUDE.md", []),
        ("/etc/claude-code/CLAUDE.md", []),
        ("[theirs](https://github.com/anthropics/claude-code/blob/main/CLAUDE.md)", []),
        ("http://localhost:8080/docs/sources/CLAUDE.md", []),
        ("https://github.com/NCATSTranslator/Babel/blob/2026jul22/docs/sources/CLAUDE.md", []),
    ],
)
def test_dead_claude_md_paths(text, expected):
    """Only a path to a CLAUDE.md in this repository, as it now stands, should count as dead."""
    assert _dead_claude_md_paths(text) == expected


def test_no_path_points_at_a_claude_md():
    """No tracked text file should name a path to a CLAUDE.md. `test_no_claude_md_is_tracked()`
    guarantees none exists, so every such path is dead, usually one written before a directory's
    CLAUDE.md became an AGENTS.md (#1239) and merged in after."""
    dead = []
    for file in tracked_files():
        if file == Path(__file__).resolve():
            continue  # the examples in this file's own comments and docstring
        try:
            text = file.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            continue  # a binary file can't hold a reference anyone reads
        for line_number, line in enumerate(text.splitlines(), start=1):
            for path in _dead_claude_md_paths(line):
                dead.append(f"{file.relative_to(REPO_ROOT).as_posix()}:{line_number}: {path}")
    assert not dead, (
        "These name a CLAUDE.md, but the repository has none: point each at the AGENTS.md that "
        "replaced it, which holds the same sections.\n" + "\n".join(dead)
    )


# AGENTS.md SPELLING


def test_every_agents_md_is_spelt_in_capitals():
    """Every agent instruction file should be named exactly AGENTS.md: on a case-sensitive file
    system an agent looking for AGENTS.md won't find an `agents.md` or `Agents.md`."""
    misspelt = [path for path in _repo_relative(AGENTS_MD_PATHSPEC) if path.name != "AGENTS.md"]
    assert not misspelt, f"Rename these to AGENTS.md: {', '.join(map(str, misspelt))}"


# ROOT AGENTS.md DIRECTORY LIST


def test_root_agents_md_lists_every_nested_agents_md():
    """Root AGENTS.md's "Directory-scoped instructions" list should name exactly the directories that
    hold a tracked AGENTS.md (in any letter case), so neither a new file nor a removed one goes
    unmentioned."""
    nested = {f"{path.parent}/" for path in _repo_relative(AGENTS_MD_PATHSPEC) if path.parent != PurePosixPath(".")}
    listed = _directories_listed_in_root_agents_md()
    assert nested, "Found no nested AGENTS.md at all; is git ls-files working?"
    assert not nested - listed, (
        f"These directories have an AGENTS.md that root AGENTS.md doesn't list under "
        f"{DIRECTORY_SECTION_HEADING!r}: {sorted(nested - listed)}. Add a list item naming the "
        "directory in backticks before the em-dash."
    )
    assert not listed - nested, (
        f"Root AGENTS.md lists these directories under {DIRECTORY_SECTION_HEADING!r}, but none has an "
        f"AGENTS.md: {sorted(listed - nested)}"
    )
