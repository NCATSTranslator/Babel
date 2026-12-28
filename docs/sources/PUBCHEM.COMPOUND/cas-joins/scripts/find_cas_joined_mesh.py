"""List the chemical cliques in which a CAS number may have joined unrelated substances to a PubChem compound (#1598).

PubChem gives some compounds another substance's CAS number, and MeSH gives the same number to the substance itself, so
`concords/PUBCHEM_CAS` and `concords/mesh_cas` join the two. ../README.md says how that happens.

A MeSH record reaches a CID when PubChem links the two (`concords/PUBCHEM_MESH`) or when they share a CAS number. This
lists every CID whose clique holds two or more MeSH records that reach it, at least one of them by a CAS number alone.
Most are synonyms or close variants that MeSH has separate records for, so the list is for reviewing by hand, not for
filtering a build. A CID that only one MeSH record reaches is not listed, though that record can be wrong too.

It writes a CSV with a row per CID and MeSH record, in CID order:

- pubchem, pubchem_label: the CID, and its label in the build;
- clique_leader: the clique both are in;
- mesh, mesh_label: a MeSH record that reaches the CID;
- cas: the CAS numbers the two share, separated by spaces;
- pubchem_links_mesh: "yes" if PubChem itself links them. The records without a "yes" are the ones to judge;
- bad_xref: "yes" if this checkout's input_data/chemical_badxrefs.txt drops one of the pairs joining them, which splits
  them in the next build.

Usage, for a build directory on disk that holds duckdb/Concord.parquet and duckdb/parquet/:

    uv run python docs/sources/PUBCHEM.COMPOUND/cas-joins/scripts/find_cas_joined_mesh.py <build> <output CSV>

It takes a few seconds.
"""

import argparse
import csv
import tempfile
from pathlib import Path

import duckdb

from src.babel_utils import read_badxrefs
from src.createcompendia.chemicals import CHEMICAL_BAD_XREFS
from src.util import get_config

COLUMNS = [
    "pubchem",
    "pubchem_label",
    "clique_leader",
    "mesh",
    "mesh_label",
    "cas",
    "pubchem_links_mesh",
    "bad_xref",
]


def load_concord(db, table, build, name):
    """Read one chemical concord into a table of distinct (subj, obj). Raises if the build has no rows for it."""
    db.execute(
        f"CREATE TEMP TABLE {table} AS SELECT DISTINCT subj, obj FROM read_parquet(?) WHERE ends_with(filename, ?)",
        [str(build / "duckdb" / "Concord.parquet"), f"/chemicals/concords/{name}"],
    )
    if not db.execute(f"SELECT count(*) FROM {table}").fetchone()[0]:
        raise ValueError(f"{build} has no rows for chemicals/concords/{name}")


def find_joins(db, build, compendia):
    """Return (cid, cid_label, clique_leader, mesh, mesh_label, [cas, ...], linked) for each row of the CSV."""
    load_concord(db, "pubchem_cas", build, "PUBCHEM_CAS")
    load_concord(db, "mesh_cas", build, "mesh_cas")
    load_concord(db, "pubchem_mesh", build, "PUBCHEM_MESH")
    db.execute(
        """CREATE TEMP TABLE reach AS
        SELECT cid, mesh, list(DISTINCT cas ORDER BY cas) FILTER (cas IS NOT NULL) AS cas, bool_or(linked) AS linked
        FROM (SELECT p.subj AS cid, m.subj AS mesh, p.obj AS cas, false AS linked
              FROM pubchem_cas p JOIN mesh_cas m ON p.obj = m.obj
              UNION ALL SELECT subj, obj, NULL, true FROM pubchem_mesh)
        GROUP BY cid, mesh"""
    )
    # Only these CIDs can be listed, and there are few enough that the joins with Edge and Node below stay small.
    db.execute(
        """CREATE TEMP TABLE candidate AS SELECT * FROM reach WHERE cid IN (
            SELECT cid FROM reach GROUP BY cid HAVING count(*) > 1 AND NOT bool_and(linked))"""
    )
    db.execute("CREATE TEMP TABLE wanted AS SELECT cid AS curie FROM candidate UNION SELECT mesh FROM candidate")
    files = {
        table: [str(build / "duckdb" / "parquet" / f"filename={name}" / f"{table}.parquet") for name in compendia]
        for table in ("Edge", "Node")
    }
    db.execute(
        "CREATE TEMP TABLE member AS SELECT DISTINCT curie, clique_leader FROM read_parquet(?) SEMI JOIN wanted "
        "USING (curie)",
        [files["Edge"]],
    )
    db.execute(
        "CREATE TEMP TABLE name AS SELECT curie, max(label) AS label_text FROM read_parquet(?) SEMI JOIN wanted "
        "USING (curie) GROUP BY curie",
        [files["Node"]],
    )
    # A MeSH record can be in another compendium too, or in another chemical clique, so count only the ones that are in
    # the CID's own.
    return db.execute(
        """WITH together AS (
            SELECT candidate.*, c.clique_leader FROM candidate
            JOIN member c ON c.curie = cid JOIN member m ON m.curie = mesh AND m.clique_leader = c.clique_leader)
        SELECT cid, coalesce(cn.label_text, ''), clique_leader, mesh, coalesce(mn.label_text, ''),
               coalesce(cas, []), linked
        FROM together LEFT JOIN name cn ON cn.curie = cid LEFT JOIN name mn ON mn.curie = mesh
        QUALIFY count(*) OVER (PARTITION BY cid, clique_leader) > 1
            AND NOT bool_and(linked) OVER (PARTITION BY cid, clique_leader)
        ORDER BY CAST(split_part(cid, ':', 2) AS BIGINT), clique_leader, linked DESC, mesh"""
    ).fetchall()


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("build", type=Path, help="a build directory holding duckdb/")
    parser.add_argument("output", type=Path, help="the CSV to write")
    args = parser.parse_args()

    # read_badxrefs() pairs match in either direction, as in chemicals.build_untyped_compendia().
    bad = {frozenset(pair) for pair in read_badxrefs(CHEMICAL_BAD_XREFS)}
    compendia = [output.removesuffix(".txt") for output in get_config()["chemical_outputs"]]
    with tempfile.TemporaryDirectory() as spill:
        with duckdb.connect(config={"memory_limit": "12GB", "temp_directory": spill}) as db:
            joins = find_joins(db, args.build, compendia)

    listed = set()
    with open(args.output, "w", newline="") as outf:
        writer = csv.writer(outf, lineterminator="\n")
        writer.writerow(COLUMNS)
        for cid, cid_label, leader, mesh, mesh_label, cas, linked in joins:
            is_bad = any(frozenset((cid, other)) in bad for other in [mesh, *cas])
            if is_bad:
                listed.add(cid)
            flags = ["yes" if flag else "" for flag in (linked, is_bad)]
            writer.writerow([cid, cid_label, leader, mesh, mesh_label, " ".join(cas), *flags])

    cids = {row[0] for row in joins}
    print(f"PubChem CIDs to review: {len(cids):,}")
    print(f"  with a pair in chemical_badxrefs.txt already: {len(listed):,}")
    print(f"MeSH records joined to them by a CAS number alone: {sum(not row[6] for row in joins):,}")


if __name__ == "__main__":
    main()
