"""Count what leaving UberGraph's deprecated terms out of the labels files does to a finished build.

`obo.pull_uber_deprecated()` writes every CURIE UberGraph marks `owl:deprecated true`, and the labels, synonyms and
descriptions downloads leave those CURIEs out (#1039). Clique membership doesn't depend on labels, so the effect on a
build is exactly this: every member with a deprecated CURIE loses its label, and a clique whose preferred name came
from such a member gets another name. This script measures both against a build that predates the change, without
rebuilding it.

For each compendium it prints how many members lose a label (by prefix), and how many cliques' preferred name would
change: those whose preferred name is the label of a deprecated member and of no other member. A clique left with no
name at all also leaves the synonym files, since `write_compendium()` writes no record for one. That second count is
an estimate, since a clique's preferred name is chosen among its labels by `choose_preferred_name()` with
type-specific boosts, but a name no live member carries is certain to go.

Usage:
    uv run python docs/sources/UberGraph/scripts/count_deprecated_labels.py \\
        babel_downloads/common/ubergraph/deprecated <build directory> [--examples N]

The deprecated file is what `uv run snakemake --cores 1 babel_downloads/common/ubergraph/deprecated` writes. The
build directory is either a build's `duckdb/duckdbs`, holding one `filename=<Compendium>/compendium.duckdb` per
compendium (as a build's `duckdb` rules write it, or as stars.renci.org publishes it), or a `compendia` directory of
compendium JSONL files, such as a local build's `babel_outputs/compendia`.

Measure against a build whose ids came from the same UberGraph release as the deprecated file. An older build's ids
include terms UberGraph has deprecated since, which a new build's subclass walks no longer reach; against it, those
terms show up as cliques left with no label at all, a loss a new build doesn't have. The build needs its UMLS labels
too: without them, a clique whose UMLS member would have supplied a name is counted as left with none.

It raises, so exits non-zero, when the build directory holds no compendium or the deprecated file is empty, and after
printing the table when a compendium couldn't be read: a count of 0 is the result a build check hopes for, so it must
never stand for something that wasn't measured.
"""

import argparse
import json
from collections import Counter
from pathlib import Path

import duckdb

from src.datahandlers.obo import read_deprecated


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("deprecated", help="babel_downloads/common/ubergraph/deprecated")
    parser.add_argument("build", help="a build's duckdb/duckdbs directory, or a directory of compendium JSONL files")
    parser.add_argument("--examples", type=int, default=3, help="example preferred-name changes per compendium")
    args = parser.parse_args()

    deprecated = read_deprecated(args.deprecated)
    duckdb_paths = sorted(Path(args.build).glob("filename=*/compendium.duckdb"))
    if duckdb_paths:
        compendia = [
            (path.parent.name.removeprefix("filename="), path, lambda p: measure(p, args.deprecated))
            for path in duckdb_paths
        ]
    else:
        compendia = [
            (path.stem, path, lambda p: measure_jsonl(p, deprecated)) for path in sorted(Path(args.build).glob("*.txt"))
        ]
    if not compendia:
        raise FileNotFoundError(
            f"{args.build} holds no compendia to measure: neither filename=*/compendium.duckdb (a build's "
            "duckdb/duckdbs directory) nor *.txt (a compendia directory, decompressed if it is .txt.gz)."
        )

    total_lost = Counter()
    total_renamed = 0
    total_nameless = 0
    unreadable = []
    print("| Compendium | Members losing a label | Preferred names changing (left with none) | Examples |")
    print("|---|---|---|---|")
    for compendium, path, measure_one in compendia:
        try:
            lost, renamed = measure_one(path)
        except (duckdb.Error, OSError, ValueError) as err:
            unreadable.append(f"{compendium} ({err})")
            continue
        if not lost and not renamed:
            continue
        total_lost += lost
        total_renamed += len(renamed)
        by_prefix = ", ".join(f"{prefix} {n:,}" for prefix, n in lost.most_common())
        nameless = sum(1 for _, _, live in renamed if live == 0)
        examples = "; ".join(f'{leader} "{name}"' for leader, name, _ in renamed[: args.examples])
        print(f"| {compendium} | {sum(lost.values()):,} ({by_prefix}) | {len(renamed):,} ({nameless:,}) | {examples} |")
        total_nameless += nameless

    by_prefix = ", ".join(f"{prefix} {n:,}" for prefix, n in total_lost.most_common())
    print(f"| **Total** | {sum(total_lost.values()):,} ({by_prefix}) | {total_renamed:,} ({total_nameless:,}) | |")
    if unreadable:
        raise RuntimeError(
            f"The Total leaves out {len(unreadable):,} of {len(compendia):,} compendia, which could not be read: "
            + "; ".join(unreadable)
        )


def measure_jsonl(path, deprecated):
    """measure() for a compendium JSONL file: one clique per line, members under "identifiers".

    ``deprecated`` is the set of deprecated CURIEs, read once by main().
    """
    lost = Counter()
    renamed = []
    with open(path) as inf:
        for line in inf:
            clique = json.loads(line)
            members = clique["identifiers"]
            preferred = clique.get("preferred_name") or ""
            for member in members:
                if member["i"] in deprecated and member.get("l"):
                    lost[member["i"].split(":", 1)[0]] += 1
            live = [m for m in members if m["i"] not in deprecated and m.get("l")]
            # A clique that never had a name has "" as its name and its members' labels, and has none to lose.
            if (
                preferred
                and any(m["i"] in deprecated and m.get("l") == preferred for m in members)
                and not any(m["l"] == preferred for m in live)
            ):
                renamed.append((members[0]["i"], preferred, len(live)))
    return lost, renamed


def measure(path, deprecated_file):
    """Return (members losing a label, by prefix; the cliques whose preferred name would change) for one compendium.

    Each changing clique is (leader, preferred name, number of live members with a label); 0 means the clique would
    be left with no label at all. The deprecated CURIEs are loaded with read_csv(), which reads the ~61,000-line file
    in one pass, where executemany() would insert it a row at a time for every compendium.
    """
    with duckdb.connect(str(path), read_only=True) as db:
        db.execute(
            """CREATE TEMP TABLE deprecated AS
               SELECT DISTINCT curie FROM read_csv(?, header = false, delim = '\t', columns = {'curie': 'VARCHAR'})""",
            [str(deprecated_file)],
        )
        lost = Counter(
            dict(
                db.sql(
                    """SELECT n.curie_prefix, count(*) FROM Node n JOIN deprecated d USING (curie)
                       WHERE n.label IS NOT NULL AND n.label <> '' GROUP BY 1"""
                ).fetchall()
            )
        )
        # Starts from the deprecated members, so each join has a small side: labelling every member first ran out of
        # memory on SmallMolecule (20 GB). Only a non-empty label can match, since a clique that never had a name
        # (preferred_name "") has none to lose.
        renamed = db.sql(
            """WITH candidates AS (
                   SELECT DISTINCT c.clique_leader, c.preferred_name
                   FROM deprecated d JOIN Node n USING (curie) JOIN Edge e USING (curie)
                        JOIN Clique c ON c.clique_leader = e.clique_leader AND c.preferred_name = n.label
                   WHERE n.label <> ''
               ), live AS (
                   SELECT k.clique_leader, count(*) AS labelled, bool_or(n.label = k.preferred_name) AS same_name
                   FROM candidates k JOIN Edge e USING (clique_leader) JOIN Node n ON n.curie = e.curie
                        ANTI JOIN deprecated d ON d.curie = e.curie
                   WHERE n.label <> ''
                   GROUP BY 1
               )
               SELECT k.clique_leader, k.preferred_name, coalesce(l.labelled, 0)
               FROM candidates k LEFT JOIN live l USING (clique_leader)
               WHERE NOT coalesce(l.same_name, false)
               ORDER BY 1"""
        ).fetchall()
    return lost, renamed


if __name__ == "__main__":
    main()
