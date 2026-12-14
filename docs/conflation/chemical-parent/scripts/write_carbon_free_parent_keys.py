"""Write the carbon-free parent keys file from UniChem's and GtoPdb's downloads, without splitting any InChI.

``rule chemicalparent_inchi_components`` writes ``carbon_free_parent_keys.tsv`` as it splits InChIs, which takes
hours of RDKit. ``measure_protonation_groups.py`` needs only the carbon-free list, and a build older than the file
has none, so this writes it on its own with the rule's own steps (``inchi_components._standard_only()`` and
``_note_carbon_free()``): under 4 minutes over a 13.5 GB ``structure.tsv.gz`` on a laptop. Example::

    uv run python docs/conflation/chemical-parent/scripts/write_carbon_free_parent_keys.py \\
        babel_downloads/UNICHEM/structure.tsv.gz babel_downloads/GTOPDB/ligands.tsv \\
        data/chemicalparent/carbon_free_parent_keys.tsv

Carbon-free structures change little between releases, so a download a few months from the build's is close
enough for a measurement; say which one the report used.
"""

import argparse
import os
import sys
from collections import Counter
from itertools import chain

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "..", "..")))

from src.createcompendia.inchi_components import (  # noqa: E402
    _note_carbon_free,
    _standard_only,
    read_gtopdb_inchis,
    read_unichem_inchis,
    write_carbon_free_parent_keys,
)


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("unichem_structure", help="UniChem's structure.tsv.gz")
    parser.add_argument("gtopdb_ligands", help="GtoPdb's ligands.tsv")
    parser.add_argument("output", help="carbon_free_parent_keys.tsv to write")
    args = parser.parse_args()

    counts = Counter()
    carbon_free = set()
    inchis = chain(read_unichem_inchis(args.unichem_structure), read_gtopdb_inchis(args.gtopdb_ligands))
    for _ in _note_carbon_free(_standard_only(inchis, counts), carbon_free):
        counts["standard_inchis"] += 1
    write_carbon_free_parent_keys(carbon_free, args.output)
    print(f"{counts['standard_inchis']:,} standard InChIs, {counts['non_standard_inchis_skipped']:,} non-standard")
    print(f"{len(carbon_free):,} carbon-free parent keys written to {args.output}")


if __name__ == "__main__":
    main()
