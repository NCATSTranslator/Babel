#!/usr/bin/env python
"""Assemble the disease intermediates behind the committed results of replay_hpo_term_types.py.

Don't use it for a new measurement. Its ``ids/UMLS`` is from 2025dec11, when the disease pipeline still claimed the
T033 "Finding" and T034 "Laboratory or Test Result" CUIs that #818 stopped it claiming, and it makes neither a
UMLS_followers concord nor a MeSH ownership file. Replay over a disease build made with the current code instead: any
build that reads HP 2026-09-01 or later has HP without its UMLS xrefs, which is what this was written to imitate.
#1524 is to make one tool that prepares replay inputs.

It puts together:

- ``concords/HP``, ``MP``, ``MONDO``, ``MONDO_close`` and ``MONDO_GARD``, regenerated from UberGraph today with the
  production ``diseasephenotype.build_disease_obo_relationships()``;
- ``concords/DOID``, ``EFO`` and ``Manual``, and every ``ids/`` file, from a published build's ``intermediate/disease/``
  (by default 2025dec11, the newest on stars.renci.org). Its EFO concord has rows with a space before the object, which
  today's EFO handler strips and ``read_concords()`` rejects, so every concord column is stripped here.

UberGraph's content changes with each of its releases, so a later run gives slightly different concords.

Usage::

    uv run python docs/sources/HP/umls-term-types/scripts/assemble_inputs.py data/hp-replay/intermediate/disease
"""

import argparse
from pathlib import Path

from src.createcompendia import diseasephenotype
from src.utils.http_download import download_url, list_http_directory

UBERGRAPH_CONCORDS = ["MONDO", "MONDO_close", "MONDO_GARD", "HP", "MP"]
BUILD_CONCORDS = ["DOID", "EFO", "Manual"]


def strip_columns(path):
    """Rewrite a concord file with whitespace stripped from each tab-separated column."""
    rows = ["\t".join(col.strip() for col in line.rstrip("\n").split("\t")) for line in open(path)]
    path.write_text("".join(row + "\n" for row in rows))


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("outdir", type=Path, help="the intermediate/disease directory to write")
    parser.add_argument(
        "--build-url",
        default="https://stars.renci.org/var/babel/2025dec11/intermediate/disease/",
        help="a published build's intermediate/disease/ directory",
    )
    args = parser.parse_args()
    concords, ids = args.outdir / "concords", args.outdir / "ids"
    concords.mkdir(parents=True, exist_ok=True)
    ids.mkdir(parents=True, exist_ok=True)

    for name in BUILD_CONCORDS:
        download_url(args.build_url + "concords/" + name, str(concords / name))
        strip_columns(concords / name)
    for name in list_http_directory(args.build_url + "ids/"):
        if "/" not in name:
            download_url(args.build_url + "ids/" + name, str(ids / name))

    diseasephenotype.build_disease_obo_relationships(
        str(concords), {name: str(concords / f"metadata-{name}.yaml") for name in UBERGRAPH_CONCORDS}
    )


if __name__ == "__main__":
    main()
