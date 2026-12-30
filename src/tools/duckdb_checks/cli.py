"""``babel-duckdb-checks`` — run the build's DuckDB checks over an earlier or published build.

Rule ``run_duckdb_checks`` runs every check in ``src/reports/duckdb_checks/`` at the end of a build. This runs the
same checks over a build that already exists, to see what normal looks like before giving a check a bound, to try a
new check on real data before committing it, or to compare two releases::

    uv run babel-duckdb-checks 2025dec11 --out data/duckdb-checks/2025dec11
    uv run babel-duckdb-checks babel_outputs --check mixed_taxa_cliques --out data/duckdb-checks/local

``--list`` describes the checks instead, from their YAML files, without reading a build::

    uv run babel-duckdb-checks --list

The build is a published build's name, read in place from stars.renci.org over HTTP; a local build directory or
its ``duckdb/parquet/`` directory; or the URL of a ``duckdb/parquet/`` directory listing. A check whose query
errors (an older build may lack a column a check reads) is reported and the others still run.

Writes ``<check>.tsv`` per check and ``summary.json`` to ``--out``, in the same format as the build, plus
``inputs.json``: the source and every Parquet file read. Prints one line per check and exits 1 if any check failed
or errored.
"""

import argparse
import json
import os
import re
import sys
import textwrap

from src.reports import duckdb_checks
from src.util import get_logger

logger = get_logger(__name__)

# Where published builds are served, one directory per build name (docs/DataFormats.md, "Querying a published
# build without downloading it"). Only public builds are published, so a build that isn't listed there has to be
# read from a local copy.
PUBLISHED_BUILDS_URL = "https://stars.renci.org/var/babel/"

# A name with nothing but these characters, that isn't a local path, is taken as a published build's name.
_BUILD_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")


def resolve_parquet_root(build: str) -> str:
    """Return the ``duckdb/parquet/`` directory, local path or URL, that ``build`` names."""
    if build.startswith(("http://", "https://")):
        return build
    if os.path.exists(build):
        for candidate in (os.path.join(build, "duckdb", "parquet"), os.path.join(build, "parquet")):
            if os.path.isdir(candidate):
                return candidate
        return build
    if _BUILD_NAME.match(build):
        return f"{PUBLISHED_BUILDS_URL}{build}/duckdb/parquet/"
    raise ValueError(f"{build!r} is neither a local path, a URL nor a build name")


def describe_checks(checks: dict) -> str:
    """Return one paragraph per check: its name and ``expect``, then its issue, if any, and its description."""
    paragraphs = []
    for name, check in checks.items():
        lines = [f"{name}  {json.dumps(check['expect'])}"]
        if check.get("issue"):
            lines.append(f"    {check['issue']}")
        # Only break at spaces, so that a hyphenated name, path or URL can be searched for and copied.
        lines.append(
            textwrap.fill(
                check["description"],
                width=100,
                initial_indent="    ",
                subsequent_indent="    ",
                break_on_hyphens=False,
                break_long_words=False,
            )
        )
        paragraphs.append("\n".join(lines))
    return "\n\n".join(paragraphs)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument(
        "build", nargs="?", help="A published build's name, a local build or Parquet directory, or a URL."
    )
    parser.add_argument("--out", help="Directory to write results to, such as data/duckdb-checks/X.")
    parser.add_argument(
        "--list",
        action="store_true",
        help="Print each check's name, expectation, issue and description, and exit without reading a build.",
    )
    parser.add_argument(
        "--check",
        action="append",
        metavar="NAME",
        help="Run or list only this check (the YAML file's name without .yaml); repeat for more. Default: every check.",
    )
    parser.add_argument(
        "--memory-limit",
        help="DuckDB memory_limit, such as 32GB. Default: the build's, 16G (CHECKS_DUCKDB_CONFIG).",
    )
    parser.add_argument(
        "--threads",
        type=int,
        help="DuckDB threads. Default: the build's, 1. More is faster but needs a higher --memory-limit to match.",
    )
    parser.add_argument(
        "--max-temp-size",
        help="DuckDB max_temp_directory_size, the most a query may spill to disk. Default: the build's, 50GB.",
    )
    parser.add_argument(
        "--time-limit",
        type=float,
        metavar="MINUTES",
        help=f"Stop a check that runs longer than this. Default: the build's, "
        f"{duckdb_checks.CHECK_TIME_LIMIT_SECONDS // 60} minutes.",
    )
    args = parser.parse_args(argv)
    if not args.list and (args.build is None or args.out is None):
        parser.error("a build and --out are required unless --list is given")

    checks = duckdb_checks.load_checks()
    if args.check:
        unknown = sorted(set(args.check) - checks.keys())
        if unknown:
            raise ValueError(f"No such check(s) {unknown}; the checks are {sorted(checks)}")
        checks = {name: check for name, check in checks.items() if name in args.check}

    if args.list:
        print(describe_checks(checks))
        return 0

    parquet_root = resolve_parquet_root(args.build)
    logger.info(f"Reading Parquet tables from {parquet_root}")
    files_by_table = duckdb_checks.find_parquet_files(parquet_root)
    missing = duckdb_checks.find_missing_compendium_tables(files_by_table)

    os.makedirs(args.out, exist_ok=True)
    with open(os.path.join(args.out, "inputs.json"), "w") as outf:
        json.dump(
            {"build": args.build, "parquet_root": parquet_root, "missing": missing, "files": files_by_table},
            outf,
            indent=2,
        )
        outf.write("\n")

    duckdb_config = {}
    if args.memory_limit:
        duckdb_config["memory_limit"] = args.memory_limit
    if args.threads:
        duckdb_config["threads"] = args.threads
    if args.max_temp_size:
        duckdb_config["max_temp_directory_size"] = args.max_temp_size
    time_limit_seconds = args.time_limit * 60 if args.time_limit else duckdb_checks.CHECK_TIME_LIMIT_SECONDS
    summary = duckdb_checks.run_checks(
        parquet_root,
        ":memory:",
        args.out,
        checks=checks,
        duckdb_config=duckdb_config,
        files_by_table=files_by_table,
        stop_on_error=False,
        time_limit_seconds=time_limit_seconds,
    )

    for table, compendia in missing.items():
        # A check over a partial download counts nothing from these compendia, so its zero isn't a clean result.
        print(f"# no {table}.parquet for {len(compendia)} compendia: {', '.join(compendia)}")
    for table, files in files_by_table.items():
        if not files:
            print(f"# no {table}.parquet at all: any check that reads {table} errors")
    print("check\trows\texpect\tresult")
    for name, result in summary.items():
        if result.get("error"):
            outcome = f"ERROR: {result['error'].splitlines()[0]}"
        else:
            outcome = "ok" if result["passed"] else "FAILED"
        rows = "" if result["row_count"] is None else result["row_count"]
        print(f"{name}\t{rows}\t{json.dumps(result['expect'])}\t{outcome}")
    return 0 if all(result["passed"] for result in summary.values()) else 1


if __name__ == "__main__":
    sys.exit(main())
