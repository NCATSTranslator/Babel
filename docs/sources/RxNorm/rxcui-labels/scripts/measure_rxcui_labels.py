"""Measure what giving RXCUIs labels does to the names of a finished build's chemical cliques.

Before RXCUI had a labels file, an RXCUI was named only through another member of its clique, so a clique with no
other labelled member had no name. This replays choose_preferred_name() (src/babel_utils.py) over every chemical
clique holding an RXCUI, once with the build's own labels and once with an RXCUI labels file added, and reports:

- how many cliques the build left unnamed, and how many of those the RXCUI labels name;
- how many named cliques change name, with every change listed in renamed_cliques.tsv;
- with --mrconso, why each unnamed clique's RXCUI had no other member: where the UMLS CUI that carries the RXCUI in
  MRCONSO ended up in the build, if anywhere.

The replay with the build's own labels is checked against the build's preferred names first, and the counts are
only as good as that agreement, which the report prints.

Usage (paths are examples; see ../README.md):

    uv run python docs/sources/RxNorm/rxcui-labels/scripts/measure_rxcui_labels.py \\
        --parquet-dir data/2026jul22/duckdb/parquet \\
        --rxcui-labels babel_downloads/RXCUI/labels \\
        --mrconso babel_downloads/UMLS/MRCONSO.RRF \\
        --out data/rxcui-labels/2026jul22
"""

import argparse
import csv
import os
from collections import Counter, defaultdict

import duckdb

from src.babel_utils import choose_preferred_name
from src.util import get_biolink_model_toolkit, get_config

# The chemical compendia that can hold an RXCUI (config.yaml: chemical_outputs, without the .txt).
CHEMICAL_COMPENDIA = [os.path.splitext(f)[0] for f in get_config()["chemical_outputs"]]


def prefix_order(toolkit, biolink_type, extra_prefixes):
    """Return a clique's prefix order as NodeFactory.create_node() builds it: id_prefixes, then the extra prefixes."""
    order = []
    for p in list(toolkit.get_element(biolink_type).id_prefixes) + extra_prefixes:
        if p.upper() not in (o.upper() for o in order):
            order.append(p)
    return order


def ordered_identifiers(members, order, labels):
    """Order (curie, label) pairs as create_node() does: by prefix rank, then lexically within a prefix."""
    rank = {p.upper(): i for i, p in enumerate(order)}
    kept = [c for c in members if c.split(":", 1)[0].upper() in rank]
    kept.sort(key=lambda c: (rank[c.split(":", 1)[0].upper()], c))
    return [{"identifier": c, "label": labels.get(c, "")} for c in kept]


def read_rxcui_labels(path):
    labels = {}
    with open(path) as inf:
        for line in inf:
            curie, label = line.rstrip("\n").split("\t", 1)
            labels[curie] = label
    return labels


def locate_cuis_of_rxcuis(db, parquet_dir, mrconso, rxcuis):
    """For each RXCUI, the compendium its UMLS CUI is in, or "no usable UMLS atom" or "in no compendium".

    A CUI in several compendia (a duplicate the build reports) is placed in the first by name, so counts repeat.
    """
    codes = {r.split(":", 1)[1] for r in rxcuis}
    cui_of = {}
    with open(mrconso) as inf:
        for line in inf:
            x = line.split("|")
            if x[11] == "RXNORM" and x[13] in codes and x[1] == "ENG" and x[16] not in ("O", "E"):
                cui_of.setdefault(f"RXCUI:{x[13]}", f"UMLS:{x[0]}")
    db.execute("CREATE TEMP TABLE cuis (curie VARCHAR)")
    db.executemany("INSERT INTO cuis VALUES (?)", [(c,) for c in set(cui_of.values())])
    where = dict(
        db.execute(
            f"""SELECT e.curie, min(e.filename) FROM read_parquet('{parquet_dir}/filename=*/Edge.parquet',
                hive_partitioning=true) e JOIN cuis USING (curie) WHERE e.conflation = 'None' GROUP BY e.curie"""
        ).fetchall()
    )
    places = {r: (where.get(cui_of[r], "in no compendium") if r in cui_of else "no usable UMLS atom") for r in rxcuis}
    return places, cui_of


def read_semantic_types(mrsty, cuis):
    """Return {CUI: "T121 Pharmacologic Substance + ..."} for the given CUIs (without their UMLS: prefix)."""
    types = defaultdict(set)
    with open(mrsty) as inf:
        for line in inf:
            x = line.split("|")
            if x[0] in cuis:
                types[x[0]].add(f"{x[1]} {x[3]}")
    return {cui: " + ".join(sorted(t)) for cui, t in types.items()}


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--parquet-dir", required=True, help="A build's duckdb/parquet directory")
    ap.add_argument("--rxcui-labels", required=True, help="RXCUI labels, as umls.pull_rxnorm_labels_and_synonyms()")
    ap.add_argument("--mrconso", help="UMLS MRCONSO.RRF, to say why each unnamed RXCUI clique had no other name")
    ap.add_argument("--mrsty", help="UMLS MRSTY.RRF, to give the semantic types of CUIs that went to leftover UMLS")
    ap.add_argument("--out", required=True, help="Directory for the TSVs")
    args = ap.parse_args()
    os.makedirs(args.out, exist_ok=True)

    cfg = get_config()
    toolkit = get_biolink_model_toolkit(cfg["biolink_version"])
    boost, demote = cfg["preferred_name_boost_prefixes"], cfg.get("demote_labels_longer_than", {})
    extras = cfg["chemical_extra_prefixes_by_biolink_class"]
    rxcui_labels = read_rxcui_labels(args.rxcui_labels)

    db = duckdb.connect()
    files = ", ".join(f"'{args.parquet_dir}/filename={c}/{{t}}.parquet'" for c in CHEMICAL_COMPENDIA)
    db.execute(
        f"""CREATE TEMP TABLE leaders AS SELECT DISTINCT clique_leader, filename
            FROM read_parquet([{files.format(t="Edge")}], hive_partitioning=true)
            WHERE conflation = 'None' AND curie_prefix = 'RXCUI'"""
    )
    rows = db.execute(
        f"""SELECT c.clique_leader, c.filename, c.biolink_type, c.preferred_name, e.curie, n.label
            FROM leaders l
            JOIN read_parquet([{files.format(t="Clique")}], hive_partitioning=true) c USING (clique_leader, filename)
            JOIN read_parquet([{files.format(t="Edge")}], hive_partitioning=true) e USING (clique_leader, filename)
            LEFT JOIN read_parquet([{files.format(t="Node")}], hive_partitioning=true) n USING (curie, filename)
            WHERE e.conflation = 'None'"""
    ).fetchall()
    cliques = defaultdict(lambda: {"members": [], "labels": {}})
    for leader, filename, btype, name, curie, label in rows:
        c = cliques[leader]
        c.update(filename=filename, type=btype, name=name or "")
        c["members"].append(curie)
        if label:
            c["labels"][curie] = label

    agree = 0
    unnamed, named_now, renamed, mismatched = [], [], [], []
    for leader, c in sorted(cliques.items()):
        types = toolkit.get_ancestors(c["type"], formatted=True, reflexive=True, mixin=True)
        order = prefix_order(toolkit, c["type"], extras.get(c["type"], []))
        before = choose_preferred_name(
            {"identifiers": ordered_identifiers(c["members"], order, c["labels"])}, types, boost, demote
        )
        agree += before == c["name"]
        if before != c["name"]:
            # The replay leaves out pubchemsort(), create_node()'s own ordering of PubChem CIDs; don't count a rename
            # for a clique whose current name it doesn't reproduce.
            mismatched.append((leader, c["filename"], c["type"], c["name"], before))
            continue
        with_rx = {**c["labels"], **{m: rxcui_labels[m] for m in c["members"] if m in rxcui_labels}}
        after = choose_preferred_name(
            {"identifiers": ordered_identifiers(c["members"], order, with_rx)}, types, boost, demote
        )
        row = (leader, c["filename"], c["type"], c["name"], after)
        if not c["name"]:
            unnamed.append(row)
            if after:
                named_now.append(row)
        elif after != c["name"]:
            renamed.append(row)

    header = ["clique_leader", "compendium", "biolink_type", "build_name", "name_with_rxcui_labels"]
    tables = [("unnamed_cliques.tsv", unnamed), ("renamed_cliques.tsv", renamed), ("replay_mismatches.tsv", mismatched)]
    for fname, table in tables:
        with open(os.path.join(args.out, fname), "w", newline="") as outf:
            w = csv.writer(outf, delimiter="\t", lineterminator="\n")
            w.writerow(header)
            w.writerows(table)

    print(f"Chemical cliques holding an RXCUI: {len(cliques)}")
    print(f"Replay with the build's own labels matches the build's name for {agree} ({agree / len(cliques):.2%})")
    print(f"Unnamed in the build: {len(unnamed)}, of which the RXCUI labels name {len(named_now)}")
    print(f"  by compendium: {Counter(r[1] for r in unnamed).most_common()}")
    print(f"  ({len(mismatched)} not counted below, listed in replay_mismatches.tsv)")
    print(f"Named cliques whose name changes: {len(renamed)}")
    case_only = sum(r[3].lower() == r[4].lower() for r in renamed)
    print(f"  of which only the letter case changes (RxNorm's Tall Man synonyms, like guaiFENesin): {case_only}")
    print(f"  by compendium: {Counter(r[1] for r in renamed).most_common()}")
    if args.mrconso:
        rx_of = {r[0]: next(m for m in cliques[r[0]]["members"] if m.startswith("RXCUI:")) for r in unnamed}
        where, cui_of = locate_cuis_of_rxcuis(db, args.parquet_dir, args.mrconso, set(rx_of.values()))
        print("Where each unnamed clique's RXCUI's UMLS CUI is:")
        for place, n in Counter(where[rx_of[leader]] for leader in rx_of).most_common():
            print(f"  {place}: {n}")
        if args.mrsty:
            leftover = {cui_of[r].split(":", 1)[1] for r in rx_of.values() if where[r] == "umls"}
            stys = read_semantic_types(args.mrsty, leftover)
            print("Semantic types of the CUIs in leftover UMLS (umls.txt), most common first:")
            for combo, n in Counter(stys.values()).most_common(5):
                print(f"  {combo}: {n}")


if __name__ == "__main__":
    main()
