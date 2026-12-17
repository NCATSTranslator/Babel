"""Compare the families and subfamilies of two PANTHER releases, as Babel would label them.

Downloads each release's human sequence classification file (~24 MB) into ``data/panther/``, unless it is already
there, and prints its size and shape, then how many families and subfamilies are kept, dropped, new or relabelled
between the two, with examples. A dropped identifier is one Babel stops normalizing when ``config.yaml:
panther_family_version`` moves from the first release to the second.

It also counts what would break ``pantherfamily.pull_labels()`` or make its output depend on row order: rows without
the 11 columns, identifiers given two different labels, and empty labels. All should be 0.

Run from the repo root:

    uv run python docs/sources/PANTHER/scripts/compare_releases.py 19.0 20.0
"""

import os
import sys
from urllib.request import urlretrieve

from src.datahandlers.pantherfamily import HTTP_ROOT, family_file_location

COLUMNS = 11


def read_labels(version):
    """Return ({family: label}, {subfamily: label}) for a release, printing the file's shape."""
    directory, name = family_file_location(version)
    path = os.path.join("data", "panther", name)
    if not os.path.exists(path):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        urlretrieve(HTTP_ROOT + directory + name, path + ".part")
        os.replace(path + ".part", path)
    families, subfamilies = {}, {}
    rows = malformed = conflicting = empty = 0
    with open(path) as inf:
        for line in inf:
            rows += 1
            columns = line.rstrip("\n").split("\t")
            if len(columns) != COLUMNS or ":" not in columns[3]:
                malformed += 1
                continue
            for labels, identifier, label in [
                (families, columns[3].split(":")[0], columns[4]),
                (subfamilies, columns[3], columns[5]),
            ]:
                conflicting += labels.setdefault(identifier, label) != label
                empty += not label.strip()
    print(
        f"{version}: {rows:,} rows, {len(families):,} families, {len(subfamilies):,} subfamilies; "
        f"{malformed} malformed rows, {conflicting} conflicting labels, {empty} empty labels"
    )
    return families, subfamilies


def compare(old_version, new_version):
    for kind, old, new in zip(
        ["families", "subfamilies"], read_labels(old_version), read_labels(new_version), strict=True
    ):
        dropped, added = sorted(old.keys() - new.keys()), sorted(new.keys() - old.keys())
        relabelled = sorted(i for i in old.keys() & new.keys() if old[i] != new[i])
        print(
            f"{kind}: {len(old.keys() & new.keys()):,} kept ({len(relabelled):,} relabelled), {len(dropped):,} dropped, "
            f"{len(added):,} new"
        )
        new_labels = set(new.values())
        print(f"  dropped, with a label the new release still uses: {sum(old[i] in new_labels for i in dropped):,}")
        print("  dropped, e.g.:", "; ".join(f'{i} "{old[i]}"' for i in dropped[:3]))
        print("  new, e.g.:", "; ".join(f'{i} "{new[i]}"' for i in added[:3]))
        print("  relabelled, e.g.:", "; ".join(f'{i} "{old[i]}" -> "{new[i]}"' for i in relabelled[:3]))


if __name__ == "__main__":
    if len(sys.argv) != 3:
        sys.exit(f"usage: {sys.argv[0]} <old version> <new version>")
    compare(*sys.argv[1:])
