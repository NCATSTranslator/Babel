"""Measure what sorting an exported Parquet file does to the lookups it is for.

Writes a copy of PARQUET_FILE sorted by SORT_COLUMN, then runs the same lookups against both files and reports, for
each, how many reads DuckDB made and how many bytes they fetched. Over HTTP each read is a range request, so these are
the numbers that decide how long a lookup in a published build takes; local timings mostly measure the disk cache.

    uv run python docs/parquet-sort-order/scripts/measure_lookup_reads.py \
        <build>/duckdb/parquet/filename=SmallMolecule/Edge.parquet curie \
        --values PUBCHEM.COMPOUND:5957 PUBCHEM.COMPOUND:2244 CHEBI:28939 UNII:2SPH1IMO2V \
        --also clique_leader=CHEBI:28939 --work-dir data/parquet-sort-order

Builds after 2026jul22 write each compendium in the order of its cliques' smallest CURIEs, which 2026jul22 did not.
With an ``Edge.parquet`` from 2026jul22 or before, --compendium-order puts the file in that order before measuring it,
so that "before" is what such a build would have exported without the sort.

The sorted copy and DuckDB's spill files go in --work-dir. Each can be as large as the input or larger (DuckDB spills
uncompressed rows), so check the free space first. Copies are deleted at the end unless --keep is given.
"""

import argparse
import os
import resource
import sys
import time

from src.util import sql_str
from src.utils.duckdb_setup import connect_duckdb


def measure_reads(parquet_file, query):
    """Run ``query`` on a new connection, so nothing is cached, and return (rows, reads, bytes read) for the file."""
    with connect_duckdb(":memory:") as db:
        db.execute("CALL enable_logging('FileSystem')")
        rows = len(db.execute(query).fetchall())
        db.execute("CALL disable_logging()")
        ((reads, read_bytes),) = db.execute(
            "SELECT count(*), coalesce(sum(bytes), 0) FROM duckdb_logs_parsed('FileSystem') "
            "WHERE upper(op) = 'READ' AND path = ?",
            [parquet_file],
        ).fetchall()
    if not reads:
        raise RuntimeError(f"DuckDB logged no reads of {parquet_file}: has its FileSystem log format changed?")
    return rows, reads, read_bytes


def write_in_compendium_order(db, edge_parquet, output_file):
    """Write a copy of an Edge.parquet with its cliques in the order write_compendium() gives them: by smallest CURIE."""
    edges = f"read_parquet({sql_str(edge_parquet)})"
    db.sql(
        f"SELECT edge.* FROM {edges} AS edge "
        f"JOIN (SELECT clique_leader, min(curie) AS smallest_curie FROM {edges} GROUP BY clique_leader) "
        "USING (clique_leader) ORDER BY smallest_curie"
    ).write_parquet(output_file)


def lookup_queries(parquet_file, sort_column, values, also):
    """Yield (description, SQL) for each way of looking up ``values``, and for the ``also`` (column, value) pairs."""
    select = f"SELECT * FROM read_parquet({sql_str(parquet_file)}) WHERE "
    for value in values:
        yield f"`{sort_column} = '{value}'`", f"{select}{sort_column} = {sql_str(value)}"
    for first, second in zip(values, values[1:]):
        yield (
            f"`{sort_column} IN ('{first}', '{second}')`",
            f"{select}{sort_column} IN ({sql_str(first)}, {sql_str(second)})",
        )
    if len(values) > 1:
        yield (
            f"`=` for each of the {len(values)}, with `UNION ALL`",
            " UNION ALL ".join(f"{select}{sort_column} = {sql_str(value)}" for value in values),
        )
    for column, value in also:
        yield f"`{column} = '{value}'`", f"{select}{column} = {sql_str(value)}"


def main():
    """Sort a copy of the file, run every lookup against both, and print a Markdown report."""
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("parquet_file", help="An exported Parquet file from a build before the exports were sorted.")
    parser.add_argument("sort_column", help="The column to sort by: curie, or clique_leader for Clique.parquet.")
    parser.add_argument("--values", nargs="+", required=True, help="Values of the sort column to look up.")
    parser.add_argument("--also", nargs="*", default=[], metavar="COLUMN=VALUE", help="Lookups by another column.")
    parser.add_argument("--work-dir", required=True, help="Where to write the sorted copy and DuckDB's spill files.")
    parser.add_argument("--memory-limit", default="16GB", help="DuckDB memory limit for the sort (default: 16GB).")
    parser.add_argument("--threads", type=int, default=4, help="Threads for the sort (default: 4, as the rule has).")
    parser.add_argument("--keep", action="store_true", help="Keep the sorted copy.")
    parser.add_argument(
        "--compendium-order",
        action="store_true",
        help="Edge.parquet only: first reorder its cliques by smallest CURIE, as builds after 2026jul22 write them.",
    )
    args = parser.parse_args()
    also = [tuple(pair.split("=", 1)) for pair in args.also]

    os.makedirs(args.work_dir, exist_ok=True)
    suffix = f"{os.getpid()}-{os.path.basename(args.parquet_file)}"
    sorted_file = os.path.join(args.work_dir, f"sorted-{suffix}")
    before_file = os.path.join(args.work_dir, f"compendium-order-{suffix}")
    try:
        sort_config = {"memory_limit": args.memory_limit, "threads": args.threads, "temp_directory": args.work_dir}
        if args.compendium_order:
            with connect_duckdb(":memory:", sort_config) as db:
                db.execute("SET enable_progress_bar = false")
                write_in_compendium_order(db, args.parquet_file, before_file)
        else:
            before_file = args.parquet_file

        started = time.monotonic()
        with connect_duckdb(":memory:", sort_config) as db:
            db.execute("SET enable_progress_bar = false")  # it draws on stdout, where the report goes
            source = f"read_parquet({sql_str(before_file)})"
            row_count = db.execute(f"SELECT count(*) FROM {source}").fetchall()[0][0]
            db.sql(f"SELECT * FROM {source} ORDER BY {args.sort_column}").write_parquet(sorted_file)
        seconds = time.monotonic() - started
        # ru_maxrss is in bytes on macOS and KiB on Linux.
        peak_rss = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss * (1 if sys.platform == "darwin" else 1024)

        before_size, after_size = os.path.getsize(before_file), os.path.getsize(sorted_file)
        print(f"- Rows: {row_count:,}")
        print(
            f"- Sort by `{args.sort_column}`: {seconds:.0f} s, {peak_rss / 1e9:.1f} GB peak RSS "
            f"({args.memory_limit} limit, {args.threads} threads)"
        )
        print(f"- File size: {before_size / 1e9:.2f} GB before, {after_size / 1e9:.2f} GB after\n")
        print("| Lookup | Rows | Reads before | MB before | Reads after | MB after |")
        print("|---|--:|--:|--:|--:|--:|")
        before_queries = lookup_queries(before_file, args.sort_column, args.values, also)
        after_queries = lookup_queries(sorted_file, args.sort_column, args.values, also)
        for (description, before_query), (_, after_query) in zip(before_queries, after_queries):
            rows, reads, read_bytes = measure_reads(before_file, before_query)
            rows_after, reads_after, bytes_after = measure_reads(sorted_file, after_query)
            if rows != rows_after:
                raise RuntimeError(f"{description} returned {rows} rows before sorting and {rows_after} after")
            print(
                f"| {description} | {rows:,} | {reads:,} | {read_bytes / 1e6:,.1f} | {reads_after:,} "
                f"| {bytes_after / 1e6:,.1f} |"
            )
    finally:
        for copy in (sorted_file, before_file):
            # before_file is the input itself without --compendium-order, and must never be deleted.
            if copy != args.parquet_file and not args.keep and os.path.exists(copy):
                os.remove(copy)


if __name__ == "__main__":
    main()
