#!/usr/bin/env bash
# Run babel-validation's Feedback triage tool from any Babel checkout or worktree:
#
#   scripts/feedback-triage.sh status
#
# A script rather than a shell function, because a coding agent's shell may keep neither functions
# nor variables between commands. See docs/FeedbackTriage.md.
#
# BABEL_VALIDATION_DIR: the babel-validation checkout to run the tool from. Default: the one beside
# Babel's main checkout, found through the Git directory its worktrees share.
set -euo pipefail

if [[ -z "${BABEL_VALIDATION_DIR:-}" ]]; then
    git_dir="$(git -C "$(dirname "${BASH_SOURCE[0]}")" rev-parse --path-format=absolute --git-common-dir)"
    BABEL_VALIDATION_DIR="$(dirname "$(dirname "$git_dir")")/babel-validation"
fi
if [[ ! -f "$BABEL_VALIDATION_DIR/pyproject.toml" ]]; then
    echo "No babel-validation checkout at $BABEL_VALIDATION_DIR: clone TranslatorSRI/babel-validation there," \
        "or set BABEL_VALIDATION_DIR (docs/FeedbackTriage.md)" >&2
    exit 1
fi
# TranslatorSRI/babel-validation#244 moves the tool out of the library. A checkout from before it has
# the tool at the old path; once #244 is on main and no such checkout is in use, keep only the new one. The test is
# for a file, because switching branches can leave the directory behind with only __pycache__ in it.
module=babel_validation.tools.feedback_triage
if [[ -f "$BABEL_VALIDATION_DIR/src/feedback_triage/__main__.py" ]]; then
    module=feedback_triage
fi
exec uv run --project "$BABEL_VALIDATION_DIR" python -m "$module" "$@"
