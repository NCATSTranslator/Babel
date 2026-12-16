#!/usr/bin/env python
"""Replay create_typed_sets() to measure turning DrugBank food evidence into ComplexMolecularMixture.

Up to 2026jul22, the DrugBank food-and-extract retype (issue #828) gave its non-extract entries
``biolink:Food`` evidence. Those entries are allergenic extracts (DRUGBANK:DB10505 "Banana" is
"Banana allergenic extract"), not foods, so the retype now gives every entry
``biolink:ComplexMolecularMixture`` evidence. This script measures that change on a build made before
it, without a rebuild:

  1. it reads every ``partials/untyped_compendium`` clique holding an evidence CURIE, and the
     ``partials/types`` rows of their members;
  2. it runs the production ``create_typed_sets`` with the evidence as built ("before") and with every
     Food evidence row turned into ComplexMolecularMixture ("after");
  3. it asserts that the before replay reproduces the build's published ``Food.txt`` and the evidence
     cliques of ``ComplexMolecularMixture.txt`` exactly, after the prefix filter ``write_compendium``
     applies;
  4. it reports every clique whose type changes, and how many members the new type's prefix filter
     would drop;
  5. it writes mini before/after compendia of those cliques, for ``babel-clique-diff``.

ComplexMolecularMixture ranks above MolecularMixture and ChemicalMixture in
``config.yaml: chemical_type_order``, while Food ranked below them, so cliques that vote those types
can move too, not only Food.txt's. The report lists them.

It also reports how many evidence cliques hold a ``biolink:Drug`` member. Drug ranks below
ComplexMolecularMixture, so such a clique that votes Drug is typed ComplexMolecularMixture; that is
accepted (see config.yaml: chemical_type_order), and this is the number to watch.

Usage, with ``SOURCE`` a build's ``babel_outputs`` directory or its URL (the 2026jul22 build is at
https://stars.renci.org/var/babel_outputs/2026jul22); streaming the two ~9 GB and ~6 GB partials from
a URL takes about twenty minutes and stores nothing but the evidence cliques::

    uv run python docs/sources/DRUGBANK/food-and-extracts/scripts/replay_food_to_cmm.py SOURCE OUTDIR

then compare the mini compendia::

    uv run babel-clique-diff --before OUTDIR/before --after OUTDIR/after \\
        --files Food.txt ComplexMolecularMixture.txt MolecularMixture.txt SmallMolecule.txt ...
"""

import argparse
import ast
import io
import json
import urllib.request
from collections import Counter
from pathlib import Path

from src.categories import COMPLEX_MOLECULAR_MIXTURE, DRUG, FOOD
from src.createcompendia.chemicals import create_typed_sets
from src.util import get_biolink_model_toolkit, get_config


def open_text(source, relative):
    """Open ``relative`` under a babel_outputs directory or URL as a text stream."""
    if source.startswith(("http://", "https://")):
        return io.TextIOWrapper(urllib.request.urlopen(f"{source.rstrip('/')}/{relative}"), encoding="utf-8")
    return open(Path(source) / relative, encoding="utf-8")


def read_evidence(source):
    """Read the build's food/extract evidence file (CURIE\\tbiolink:Type)."""
    with open_text(source, "intermediate/chemicals/ids/DRUGBANK_food_extracts") as inf:
        return dict(line.rstrip("\n").split("\t") for line in inf if line.strip())


def read_evidence_cliques(source, evidence):
    """Read every untyped clique holding an evidence CURIE. Lines are Python set literals; every
    evidence CURIE is a DRUGBANK one, so only lines naming DRUGBANK are parsed."""
    cliques = []
    with open_text(source, "intermediate/chemicals/partials/untyped_compendium") as inf:
        for line in inf:
            if "DRUGBANK:" in line:
                clique = ast.literal_eval(line)
                if not evidence.keys().isdisjoint(clique):
                    cliques.append(frozenset(clique))
    return cliques


def read_types_for(source, wanted):
    """Read partials/types, keeping only the identifiers in ``wanted``."""
    types = {}
    with open_text(source, "intermediate/chemicals/partials/types") as inf:
        for line in inf:
            curie, _, biolink_type = line.rstrip("\n").partition("\t")
            if curie in wanted:
                types[curie] = biolink_type
    return types


def read_compendium_cliques(source, filename):
    """Read a published compendium's cliques as frozensets of member CURIEs."""
    with open_text(source, f"compendia/{filename}") as inf:
        return {frozenset(i["i"] for i in json.loads(line)["identifiers"]) for line in inf}


def type_cliques(cliques, types, evidence):
    """{clique -> biolink type} from the production type vote."""
    return {clique: t for t, sets in create_typed_sets(cliques, types, evidence).items() for clique in sets}


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("source", help="A build's babel_outputs directory, or its URL.")
    parser.add_argument("outdir", type=Path, help="Where to write the before/after mini compendia.")
    args = parser.parse_args()

    config = get_config()
    toolkit = get_biolink_model_toolkit(config["biolink_version"])
    extra_prefixes = config["chemical_extra_prefixes_by_biolink_class"]

    def shipped(biolink_type, clique):
        """The members write_compendium() keeps for a clique of this type."""
        allowed = set(toolkit.get_element(biolink_type).id_prefixes) | set(extra_prefixes.get(biolink_type, []))
        return frozenset(c for c in clique if c.split(":", 1)[0] in allowed)

    before_evidence = read_evidence(args.source)
    after_evidence = {c: COMPLEX_MOLECULAR_MIXTURE if t == FOOD else t for c, t in before_evidence.items()}
    print("Evidence as built: " + ", ".join(f"{t}={n}" for t, n in sorted(Counter(before_evidence.values()).items())))

    cliques = read_evidence_cliques(args.source, before_evidence)
    members = frozenset().union(*cliques)
    types = read_types_for(args.source, members)
    print(f"Read {len(cliques)} evidence cliques ({len(members)} identifiers, {len(types)} typed).")

    before = type_cliques(cliques, types, before_evidence)
    after = type_cliques(cliques, types, after_evidence)
    assert before.keys() == after.keys(), "the two replays typed different cliques"

    # Check that the before replay is the build: every replayed clique of these types is published.
    for filename, biolink_type in (("Food.txt", FOOD), ("ComplexMolecularMixture.txt", COMPLEX_MOLECULAR_MIXTURE)):
        published = read_compendium_cliques(args.source, filename)
        replayed = {shipped(biolink_type, c) for c, t in before.items() if t == biolink_type}
        assert replayed <= published, f"{len(replayed - published)} replayed {filename} cliques are not published"
        print(f"OK: all {len(replayed)} replayed {biolink_type} cliques are in the published {filename}.")
    published_food = read_compendium_cliques(args.source, "Food.txt")
    assert len(published_food) == sum(t == FOOD for t in before.values()), "Food.txt has cliques the replay lacks"

    print("\nBefore: " + ", ".join(f"{t}={n}" for t, n in sorted(Counter(before.values()).items())))
    print("After:  " + ", ".join(f"{t}={n}" for t, n in sorted(Counter(after.values()).items())))
    moves = Counter((before[c], after[c]) for c in before if before[c] != after[c])
    print("\nMoves:")
    for (old, new), n in sorted(moves.items()):
        print(f"  {old} -> {new}: {n}")

    # Cliques that move from a type other than Food: the ones this change reaches beyond Food.txt.
    others = sorted(sorted(c) for c in before if before[c] != after[c] and before[c] != FOOD)
    print(f"\n{len(others)} clique(s) move from a type other than {FOOD}:")
    for clique in others:
        print(f"  {before[frozenset(clique)]} -> {after[frozenset(clique)]}: {clique}")

    dropped = Counter(
        c.split(":", 1)[0]
        for clique in before
        for c in shipped(before[clique], clique) - shipped(after[clique], clique)
    )
    print(f"\nMembers shipped before but dropped after, by prefix: {dict(sorted(dropped.items())) or 'none'}")

    drugs = sum(1 for c in cliques if any(types.get(curie) == DRUG for curie in c))
    print(f"Evidence cliques holding a {DRUG} member: {drugs}")

    for side, assignment in (("before", before), ("after", after)):
        records = {}
        for clique, biolink_type in assignment.items():
            ids = sorted(shipped(biolink_type, clique))
            records.setdefault(biolink_type, []).append({"type": biolink_type, "identifiers": [{"i": i} for i in ids]})
        (args.outdir / side).mkdir(parents=True, exist_ok=True)
        for biolink_type in set(before.values()) | set(after.values()):
            with open(args.outdir / side / f"{biolink_type.removeprefix('biolink:')}.txt", "w") as outf:
                for record in sorted(records.get(biolink_type, []), key=lambda r: r["identifiers"][0]["i"]):
                    outf.write(json.dumps(record) + "\n")
    print(f"\nWrote before/after mini compendia to {args.outdir}.")


if __name__ == "__main__":
    main()
