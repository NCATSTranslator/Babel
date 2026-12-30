"""List the CURIEs that a finished build puts in two cliques with different leaders, among the compendia that one
conflation's rule passes to conflate_synonyms() (src/synonyms/synonymconflation.py), and say which of those cliques
each CURIE leads. See ../README.md for the results.

conflate_synonyms() gives a CURIE that leads a clique to that clique alone. So a shared CURIE can make two conflation
groups claim one clique, which stops the rule, only if it leads neither of its cliques. That holds whatever the
conflation groups, so unlike check_split_cliques.py this needs no conflation file, and covers a conflation that the
build predates.

Usage: uv run python count_shared_curies.py <parquet_dir> <Compendium> [<Compendium> ...]
where <parquet_dir> is a build's `duckdb/parquet`, holding `filename=<Compendium>/Edge.parquet`.
"""

import sys

import duckdb

# CURIEs are grouped in this many passes, one hash bucket each, so that a few hundred million of them fit in memory.
BUCKETS = 8

parquet_dir, *compendia = sys.argv[1:]
files = [f"{parquet_dir}/filename={name}/Edge.parquet" for name in compendia]

db = duckdb.connect()
db.execute("SET memory_limit = '10GB'; SET preserve_insertion_order = false")
(edges,) = db.execute("SELECT count(*) FROM read_parquet(?)", [files]).fetchone()
print(f"{edges:,} edges in {', '.join(compendia)}")

# Compare hashes, not strings, then look up the CURIEs behind the few hashes found and compare those exactly.
db.execute("CREATE TABLE candidates (curie_hash UBIGINT)")
for bucket in range(BUCKETS):
    db.execute(
        f"""INSERT INTO candidates SELECT hash(curie) AS curie_hash FROM read_parquet(?)
        WHERE hash(curie) % {BUCKETS} = {bucket}
        GROUP BY curie_hash HAVING min(hash(clique_leader)) <> max(hash(clique_leader))""",
        [files],
    )
shared = db.execute(
    """SELECT curie, list_sort(list(DISTINCT clique_leader)) AS leaders FROM read_parquet(?)
    WHERE hash(curie) IN (SELECT curie_hash FROM candidates)
    GROUP BY curie HAVING count(DISTINCT clique_leader) > 1 ORDER BY curie""",
    [files],
).fetchall()

leading_none = [curie for curie, leaders in shared if curie not in leaders]
print(f"CURIEs in cliques with different leaders: {len(shared):,}")
print(f"... of which lead none of their cliques: {len(leading_none):,} {leading_none[:20]}")
for curie, leaders in shared[:50]:
    others = ", ".join(leader for leader in leaders if leader != curie)
    print(f"  {curie}: {'leads its own clique; also ' if curie in leaders else ''}in the clique(s) of {others}")
