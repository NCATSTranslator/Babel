"""Replay rule drugchemicalparent_conflation and the claiming half of drugchemicalparent_conflated_synonyms over a
finished build, to see whether conflate_synonyms() accepts the merged conflation and where each clique's record goes.
See ../README.md for the results.

It builds ChemicalParent's charge-state groups with the production grouping, merges them with the build's DrugChemical
using merge_conflation_groups(), and runs conflate_synonyms() over every clique that is in a group or shares a CURIE
with one that is. Each clique's synonym record holds one name, its own leader, so the output shows which record each
clique ended up in. Real names are left out: they change what a merged record says, not which cliques it holds.

Not covered: salts and hydrates, whose parents a build before ChemicalParent didn't write, and the order of a
ChemicalParent group's members, which is by CURIE here.

Usage: uv run python replay_merged_conflation.py <parquet_dir> <DrugChemical.txt> <carbon_free_parent_keys.tsv> <workdir>
where <parquet_dir> is a build's `duckdb/parquet`, <workdir> an empty directory under data/, and the TSV comes from
docs/conflation/chemical-parent/scripts/write_carbon_free_parent_keys.py for a build that didn't write one.
"""

import gzip
import json
import sys
from pathlib import Path

import duckdb

sys.path.insert(0, str(Path(__file__).resolve().parents[4]))

from src.createcompendia.chemicalparent import (  # noqa: E402
    group_cliques_by_parent_key,
    load_carbon_free_parent_keys,
)
from src.synonyms.synonymconflation import conflate_synonyms, merge_conflation_groups  # noqa: E402
from src.util import get_config  # noqa: E402

parquet_dir, drugchemical, carbon_free, workdir = sys.argv[1:]
workdir = Path(workdir)
workdir.mkdir(parents=True, exist_ok=True)
compendia = [filename.removesuffix(".txt") for filename in get_config()["chemical_outputs"]]
edges = [f"{parquet_dir}/filename={name}/Edge.parquet" for name in compendia]

db = duckdb.connect()
db.execute("SET memory_limit = '12GB'; SET preserve_insertion_order = false")

# The cliques whose InChIKey parent key (the key less its protonation block) another clique shares.
candidates = db.execute(
    """WITH keys AS (SELECT clique_leader, curie, substr(curie, 10, 25) AS parent FROM read_parquet(?)
                     WHERE curie LIKE 'INCHIKEY:%'),
    shared AS (SELECT parent FROM keys GROUP BY parent HAVING count(*) > 1)
    SELECT clique_leader, list(curie) FROM keys WHERE parent IN (SELECT parent FROM shared)
    GROUP BY clique_leader ORDER BY clique_leader""",
    [edges],
).fetchall()
groups, _ = group_cliques_by_parent_key(candidates, {}, load_carbon_free_parent_keys(carbon_free))
chemicalparent = workdir / "ChemicalParent.txt"
with open(chemicalparent, "w") as outf:
    for parent in sorted(groups):
        outf.write(json.dumps([leader for leader, _, _ in groups[parent]]) + "\n")

merged = workdir / "DrugChemicalParent.txt"
print("merge_conflation_groups():", merge_conflation_groups([drugchemical, str(chemicalparent)], str(merged)))
group_of = {}
with open(merged) as inf:
    for line in inf:
        ids = json.loads(line)
        group_of.update(dict.fromkeys(ids, ids[0]))

# Every clique in a group, and every other clique that shares a CURIE with one.
leaders = workdir / "leaders.tsv"
leaders.write_text("".join(f"{leader}\n" for leader in group_of))
db.execute(
    f"CREATE TABLE listed AS SELECT * FROM read_csv('{leaders}', header = false, columns = {{'leader': 'VARCHAR'}}, "
    "delim = '\t', quote = '')"
)
db.execute(
    "CREATE TABLE members AS SELECT DISTINCT curie FROM read_parquet(?) WHERE clique_leader IN (FROM listed)", [edges]
)
rows = db.execute(
    """WITH hit AS (SELECT DISTINCT clique_leader FROM read_parquet($1) WHERE curie IN (FROM members))
    SELECT clique_leader, list(DISTINCT curie) FROM read_parquet($1)
    WHERE clique_leader IN (FROM hit) GROUP BY clique_leader ORDER BY clique_leader""",
    [edges],
).fetchall()
compendium, synonyms, output = (workdir / name for name in ("compendium.txt", "synonyms.txt.gz", "conflated.txt.gz"))
with open(compendium, "w") as cliquef, gzip.open(synonyms, "wt", compresslevel=1) as synonymf:
    for leader, members in rows:
        ids = [leader, *(curie for curie in members if curie != leader)]
        cliquef.write(json.dumps({"identifiers": [{"i": curie} for curie in ids]}) + "\n")
        synonymf.write(json.dumps({"curie": leader, "names": [leader], "types": []}) + "\n")

conflate_synonyms([str(synonyms)], [str(compendium)], [str(merged)], str(output))

record_of = {}
with gzip.open(output, "rt") as inf:
    for count, line in enumerate(inf, start=1):
        record = json.loads(line)
        record_of.update(dict.fromkeys(record["names"], record["curie"]))
wrong = [(leader, record_of.get(leader)) for leader, _ in rows if record_of.get(leader) != group_of.get(leader, leader)]
unlisted = [leader for leader, _ in rows if leader not in group_of]
print(f"{len(rows):,} cliques, {len(unlisted):,} of them in no group {unlisted[:20]}; {count:,} records written")
print(f"cliques whose names are in the wrong record: {len(wrong):,}")
for leader, record in wrong[:20]:
    print(f"  {leader} is in the record of {record}")
