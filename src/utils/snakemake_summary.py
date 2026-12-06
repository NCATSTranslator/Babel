"""Ask Snakemake what depends on a rule, rather than keeping a list of UMLS-dependent rules in step with the snakefiles.

Two questions, both answered without running anything, in a second or two:

- Which of a build's *files* would a change to some rules make it rebuild?
  ``snakemake --forcerun RULE --summary`` prints one row per output file of the workflow, with a ``plan`` column
  that reads ``update pending`` for every file Snakemake would rebuild: the outputs of ``RULE``, of every rule
  downstream of it, and of anything that was already missing or out of date. babel-seed-variant uses it to
  decide which of a finished build's files a variant build must not inherit.
- Which *rules* are downstream of some rules? ``snakemake --forceall --rulegraph dot`` is the workflow's rule
  graph whatever has been built. ``docs/sources/UMLS/level-0/scripts/variant_rule_reuse.py`` uses it to measure
  how much of a build a UMLS variant can reuse.
"""

import os
import re
import subprocess
import sys
from pathlib import Path

from src.utils.config_overlay import CONFIG_OVERLAY_ENV

# The value of the summary's ``plan`` column for a file Snakemake would leave alone. Anything else is treated as
# "would be rebuilt", so that a wording Snakemake adds later errs towards rebuilding.
PLAN_NO_UPDATE = "no update"


def parse_summary(text: str) -> list[dict[str, str]]:
    """Parse ``snakemake --summary`` output into one dict per output file, keyed by the header's column names.

    Raises if the header row is missing, which is what an error message on stdout looks like.
    """
    lines = [line for line in text.splitlines() if line.strip()]
    header_index = next((i for i, line in enumerate(lines) if line.startswith("output_file\t")), None)
    if header_index is None:
        raise ValueError(f"No `output_file` header row in the Snakemake summary:\n{text[:2000]}")
    columns = lines[header_index].split("\t")
    for required in ("output_file", "rule", "plan"):
        if required not in columns:
            raise ValueError(f"The Snakemake summary has no {required!r} column: {columns}")
    rows = []
    for line in lines[header_index + 1 :]:
        fields = line.split("\t")
        if len(fields) != len(columns):
            raise ValueError(
                f"Expected {len(columns)} columns in this Snakemake summary row, got {len(fields)}: {line!r}"
            )
        rows.append(dict(zip(columns, fields)))
    return rows


def pending_outputs(rows: list[dict[str, str]], forced_rules: list[str]) -> set[str]:
    """The output files in ``rows`` that Snakemake would rebuild.

    Raises unless every one of ``forced_rules`` appears with an output to rebuild. A misspelt rule name is not an
    error to Snakemake's ``--forcerun``, and would otherwise come back as "nothing depends on it".
    """
    pending = {row["output_file"] for row in rows if row["plan"] != PLAN_NO_UPDATE}
    forced_seen = {row["rule"] for row in rows if row["plan"] != PLAN_NO_UPDATE}
    missing = sorted(set(forced_rules) - forced_seen)
    if missing:
        raise ValueError(
            f"Snakemake's summary shows nothing to rebuild for the forced rule(s) {missing}; check the rule names."
        )
    return pending


def fetch_outputs_pending_after_forcerun(forced_rules: list[str], workdir: Path) -> set[str]:
    """Run ``snakemake --forcerun <forced_rules> --summary`` in ``workdir`` and return the files it would rebuild.

    The paths are as Snakemake prints them: relative to ``workdir``. ``BABEL_CONFIG_OVERLAY`` is removed from the
    environment first, so the answer is always about the base build that ``config.yaml`` describes.
    """
    if not forced_rules:
        raise ValueError("At least one rule to force is needed.")
    env = {key: value for key, value in os.environ.items() if key != CONFIG_OVERLAY_ENV}
    # `--summary` after the list-valued `--forcerun` ends that list (docs/RunningBabel.md, "Common build issues").
    command = [sys.executable, "-m", "snakemake", "--forcerun", *forced_rules, "--summary"]
    result = subprocess.run(command, cwd=workdir, env=env, capture_output=True, text=True)
    if result.returncode != 0:
        raise RuntimeError(f"`{' '.join(command)}` failed with exit code {result.returncode}:\n{result.stderr[-4000:]}")
    return pending_outputs(parse_summary(result.stdout), forced_rules)


def parse_rulegraph(dot: str) -> tuple[set[str], dict[str, set[str]]]:
    """Parse ``snakemake --rulegraph dot`` into the rule names and, for each rule, the rules that consume its output."""
    names = {node: label for node, label in re.findall(r'^\s*(\d+)\[label = "([^"]+)"', dot, re.MULTILINE)}
    if not names:
        raise ValueError(f"No rules in the Snakemake rule graph:\n{dot[:2000]}")
    consumers: dict[str, set[str]] = {name: set() for name in names.values()}
    for producer, consumer in re.findall(r"^\s*(\d+) -> (\d+)", dot, re.MULTILINE):
        consumers[names[producer]].add(names[consumer])
    return set(names.values()), consumers


def rules_downstream_of(start_rules: list[str], consumers: dict[str, set[str]]) -> set[str]:
    """``start_rules`` and every rule that depends on them, directly or through other rules."""
    unknown = sorted(set(start_rules) - set(consumers))
    if unknown:
        raise ValueError(f"Not in the rule graph: {unknown}")
    downstream = set(start_rules)
    stack = list(start_rules)
    while stack:
        for consumer in consumers[stack.pop()]:
            if consumer not in downstream:
                downstream.add(consumer)
                stack.append(consumer)
    return downstream


def fetch_rulegraph(workdir: Path) -> tuple[set[str], dict[str, set[str]]]:
    """Run ``snakemake --forceall --rulegraph dot`` in ``workdir`` and parse it.

    ``--forceall`` makes the graph the whole workflow's, whatever has or hasn't been built there. Unlike
    ``fetch_outputs_pending_after_forcerun()`` this is about rules, not files, so it answers "which rules depend on
    the UMLS download?" on a machine with no build at all.
    """
    env = {key: value for key, value in os.environ.items() if key != CONFIG_OVERLAY_ENV}
    command = [sys.executable, "-m", "snakemake", "--forceall", "--rulegraph", "dot"]
    result = subprocess.run(command, cwd=workdir, env=env, capture_output=True, text=True)
    if result.returncode != 0:
        raise RuntimeError(f"`{' '.join(command)}` failed with exit code {result.returncode}:\n{result.stderr[-4000:]}")
    return parse_rulegraph(result.stdout)
