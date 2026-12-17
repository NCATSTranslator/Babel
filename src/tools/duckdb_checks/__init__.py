"""``babel-duckdb-checks`` — what do the build's DuckDB checks say about an earlier or published build?

The checks, and the code that finds a build's Parquet files and runs them, are in :mod:`src.reports.duckdb_checks`,
the same code rule ``run_duckdb_checks`` calls; ``cli.py`` only resolves which build to read, picks the checks and
prints the result. See ``docs/tools/DuckDBChecks.md``.
"""
