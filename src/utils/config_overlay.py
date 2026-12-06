"""Config overlays: a small YAML file laid over ``config.yaml`` to build a variant of Babel.

A variant build (the UMLS Level 0 build is the one that exists, ``config/level-0.yaml``) differs from the main build
in a few settings and in where it reads and writes. Naming an overlay file in the ``BABEL_CONFIG_OVERLAY`` environment
variable changes those settings for both halves of the pipeline:

- the top-level ``Snakefile`` loads it as a second ``configfile:``, which moves every rule's paths, and
- ``src.util.get_config()`` merges it over ``config.yaml``, which moves what the Python code reads for itself
  (``write_compendium()``'s output directory, and the label and synonym files it looks up under the download
  directory).

It is an environment variable rather than ``snakemake --config`` because ``--config`` reaches only the first half:
a directory overridden that way moves the rules' paths while ``write_compendium()`` goes on reading labels from, and
writing compendia to, the directories in ``config.yaml``. ``src.snakefiles.util.check_config_matches_python()`` fails
the workflow when the two halves disagree. An environment variable also reaches every SLURM job, which re-reads the
Snakefile for itself.

This module imports nothing from ``src.util``, which imports it.
"""

import os
from pathlib import Path

import yaml

# The environment variable naming the overlay file. A relative path is taken from the working directory, which for
# Snakemake is the repository root -- the same place its own ``configfile:`` looks.
CONFIG_OVERLAY_ENV = "BABEL_CONFIG_OVERLAY"


def deep_merge(base: dict, overlay: dict) -> dict:
    """Return ``base`` with ``overlay`` laid over it, without changing either.

    A mapping in both is merged key by key, so an overlay can set ``umls.subset`` without repeating the rest of
    ``umls``. Anything else in the overlay (a scalar, a list) replaces the base value whole: a list is never
    appended to, so an overlay that shortens a list says so by giving the list it wants. That is also how
    Snakemake merges a second ``configfile:``, so both halves of the pipeline end up with the same values.
    """
    merged = dict(base)
    for key, value in overlay.items():
        if isinstance(value, dict) and isinstance(merged.get(key), dict):
            merged[key] = deep_merge(merged[key], value)
        else:
            merged[key] = value
    return merged


def get_config_overlay_path() -> Path | None:
    """The overlay file named by ``BABEL_CONFIG_OVERLAY``, or None when the variable is unset or empty."""
    value = os.environ.get(CONFIG_OVERLAY_ENV)
    return Path(value) if value else None


def load_config_overlay() -> dict:
    """Read the overlay named by ``BABEL_CONFIG_OVERLAY``; an empty dict when the variable is unset.

    Raises rather than falling back to the main configuration when the file is missing or isn't a mapping: a variant
    build that silently became the main build would write over the main build's outputs.
    """
    path = get_config_overlay_path()
    if path is None:
        return {}
    if not path.is_file():
        raise FileNotFoundError(f"{CONFIG_OVERLAY_ENV} is set to {str(path)!r}, which is not a file.")
    with open(path) as overlay_file:
        overlay = yaml.safe_load(overlay_file)
    if not isinstance(overlay, dict):
        raise ValueError(
            f"{CONFIG_OVERLAY_ENV} file {str(path)!r} must be a YAML mapping, not {type(overlay).__name__}."
        )
    return overlay
