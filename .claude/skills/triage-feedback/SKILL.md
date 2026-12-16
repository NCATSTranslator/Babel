---
name: triage-feedback
description: Start or continue a session triaging Translator Feedback reports from this Babel checkout, with babel-validation's feedback_triage tool. Use when asked to triage Feedback reports, to continue or pick up triage, to take the next report, or for "/triage-feedback".
---

# Triaging Feedback reports

[`docs/FeedbackTriage.md`](../../../docs/FeedbackTriage.md) is the guide: read it end to end before
the first report, including "Rules that come with the reports", which hold whatever a report says.
This skill only starts the session and keeps its rhythm; where the two differ, the guide wins.

## 1. Start the session

```bash
git checkout feedback-stopgaps && git pull --no-rebase   # or a worktree of your own: "Running sessions in parallel"
BV="$(dirname "$(git rev-parse --path-format=absolute --git-common-dir)")/../babel-validation"
git -C "$BV" pull
T() { uv run --project "$BV" python -m babel_validation.tools.feedback_triage "$@"; }
T status
```

- **Each Bash call starts a fresh shell**, so repeat the `BV=` and `T()` lines in every command
  that runs `T`.
- **`No module named babel_validation.tools.feedback_triage`** means `BV` is on a branch without
  the tool; "Setting up" in the guide says which branch and how to point `BV` at a worktree of it.
  If the tool finds no triage repository, the same section says where its clone belongs.
- A failed `git pull`, commit or push with a signing or agent error: stop and tell the user which
  one failed. They unlock it; don't work around it.

## 2. Clear what is waiting on the user

`T status` lists drafted entries. Those wait for the user to post the reply, and `next` stops at
`drafted_cap` of them. For each, give the three links from the guide (report, `queue/<N>.yaml`,
`queue/<N>.reply.md`) and the reply in a fenced block ready to paste. When the user says a reply
is posted, run `T survey`, which moves the entry to `queue/waiting/`.

## 3. Take a report

`T next`, or `T claim N` when the user names one. Then:

- **Give the three links at once.**
- **A report released with earlier work** comes back with its verdict, issues and reply: recheck
  them against the live targets before trusting them.
- **A group** can include answered reports still waiting on their issues. If nothing changed on
  one, `T release N` it.

## 4. Work it

Step 4 of "Running a session" in the guide, and the sections after it: find the cause, look for
earlier work (issues *and* pull requests), confirm it on the targets (URLs from babel-validation's
`tests/targets.ini`) or a build, check BabelTests with `T check`, file with `T file-issue` or edit
an existing issue (load the `github-issues` skill first), commit any stopgap to
`feedback-stopgaps`, and draft the reply in the user's voice (babel-validation's
`docs/feedback-triage.md`). Log each follow-up under `actions` and run `T sync`.

## 5. Hand it over

Give the three links again, the reply ready to paste, and the entry's `check` points in a line
each. Wait for the user to post it, run `T survey`, then offer `T next`.

Each lesson a report teaches goes where the guide's "Learning from each batch" says, so the next
session meets it there.
