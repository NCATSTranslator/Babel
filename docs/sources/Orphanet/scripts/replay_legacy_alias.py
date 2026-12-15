#!/usr/bin/env python
"""Measure what the Orphanet_legacy concord does to a build's disease cliques.

Replays the production disease clique building (``diseasephenotype.compute_cliques_for_impact_report``,
the function ``build_compendium`` calls) over a build's ``intermediate/disease/`` twice: once with the
concords ``config.yaml: disease_concords`` lists except ``Orphanet_legacy``, and once with that
concord too, written from the build's own ``ids/ORDO`` by ``orphanet.write_legacy_concord()``. It
then checks the claim in that function's docstring: the second run's cliques are the first run's
with one ``orphanet:<n>`` added beside each ``ORDO:Orphanet_<n>``, and nothing else changes.

Concords the build lacks are skipped and named on stderr. The ids files are those in
``config.yaml: disease_ids``. Pass a build made with ``ORDO`` ids (#1309 or later); an older build's
Orphanet ids are ``orphanet:<n>`` already, and ``write_legacy_concord()`` refuses them.

Usage::

    uv run python docs/sources/Orphanet/scripts/replay_legacy_alias.py babel_outputs/intermediate

It prints a summary and exits non-zero if the claim fails. It writes nothing.
"""

import argparse
import sys
import tempfile
from pathlib import Path

# Allow running this script directly from a checkout without installing the package.
sys.path.insert(0, str(Path(__file__).resolve().parents[4]))

from src.createcompendia import diseasephenotype  # noqa: E402
from src.datahandlers import orphanet  # noqa: E402
from src.prefixes import ORPHANET_LEGACY  # noqa: E402
from src.util import get_config  # noqa: E402

LEGACY_CONCORD = "Orphanet_legacy"


def cliques(dicts):
    """The distinct cliques of a glom() dict-of-sets, as frozensets."""
    return {frozenset(members) for members in dicts.values()}


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("intermediate", type=Path, help="a build's intermediate/ directory")
    args = parser.parse_args()

    config = get_config()
    disease = args.intermediate / "disease"
    ids = [str(disease / "ids" / name) for name in config["disease_ids"] if (disease / "ids" / name).exists()]
    concords = []
    for name in config["disease_concords"]:
        if name == LEGACY_CONCORD:
            continue
        if (disease / "concords" / name).exists():
            concords.append(str(disease / "concords" / name))
        else:
            print(f"skipping {name}: not in this build", file=sys.stderr)
    mondoclose = disease / "concords" / "MONDO_close"
    ownership = args.intermediate / "umls" / "mesh_ownership.tsv"
    kwargs = {
        "mondoclose": str(mondoclose) if mondoclose.exists() else None,
        "mesh_ownership": str(ownership) if ownership.exists() else None,
    }

    before, _ = diseasephenotype.compute_cliques_for_impact_report(concords, ids, **kwargs)
    with tempfile.TemporaryDirectory() as tmp:
        legacy = Path(tmp) / LEGACY_CONCORD
        rows = orphanet.write_legacy_concord(disease / "ids" / "ORDO", legacy)
        after, _ = diseasephenotype.compute_cliques_for_impact_report([*concords, str(legacy)], ids, **kwargs)

    before_cliques = cliques(before)
    after_cliques = cliques(after)
    legacy_prefix = f"{ORPHANET_LEGACY}:"
    stripped = {frozenset(m for m in c if not m.startswith(legacy_prefix)) for c in after_cliques}
    misplaced = [
        alias
        for alias, members in after.items()
        if alias.startswith(legacy_prefix) and orphanet.normalize_orphanet_curie(alias) not in members
    ]
    gained = [c for c in after_cliques if any(m.startswith(legacy_prefix) for m in c)]
    two_aliases = [c for c in gained if sum(m.startswith(legacy_prefix) for m in c) > 1]

    print(f"{rows:,} Orphanet_legacy rows from ids/ORDO")
    print(f"cliques before: {len(before_cliques):,}; after: {len(after_cliques):,}")
    print(f"cliques gaining an alias: {len(gained):,}; gaining more than one: {len(two_aliases):,}")
    print(f"aliases not beside their ORDO identifier: {len(misplaced):,}")
    unchanged = stripped == before_cliques
    print(f"after, less the aliases, equals before: {unchanged}")
    if not unchanged or misplaced or len(after_cliques) != len(before_cliques):
        sys.exit(1)


if __name__ == "__main__":
    main()
