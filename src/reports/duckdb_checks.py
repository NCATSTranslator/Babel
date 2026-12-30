"""Declarative checks over a build's DuckDB Parquet tables: one YAML file per check, in ``src/reports/duckdb_checks/``.

Each check is an SQL query plus what its result should be. Rule ``run_duckdb_checks`` runs them all and writes their
results; rule ``assert_duckdb_checks_pass`` then fails the build if any check's expectation isn't met. Adding an audit
is adding a YAML file: no new rule, function or test. See ``docs/DuckDBChecks.md`` for the file format and the tables
a query can read.

A check file looks like::

    description: What the query finds, and why it matters.
    issue: https://github.com/NCATSTranslator/Babel/issues/N   # optional
    sql: |
      SELECT ... FROM Node JOIN Edge ...
    expect: report        # or {rows: 0}, {min_rows: N}, {max_rows: N}

``expect: report`` records the result without judging it. That is the right start for an audit whose normal level
isn't known yet; give it a bound once a build shows what normal is.

``babel-duckdb-checks`` (``src/tools/duckdb_checks/``) runs the same checks over an earlier or published build: a
local Parquet tree, or a build on stars.renci.org read in place over HTTP.
"""

import json
import os
import pathlib
import re
import threading
import urllib.error
import urllib.parse

import duckdb

from src.util import get_logger, safe_load_yaml_unique_keys
from src.utils.directory_listing import crawl_directory_listing, fetch_directory_listing
from src.utils.duckdb_setup import connect_duckdb, log_duckdb_settings_on_error
from src.utils.publication_prefixes import is_publication_sql

logger = get_logger(__name__)

# The directory of committed checks; rule run_duckdb_checks globs it, so a new file is picked up automatically.
CHECKS_DIRECTORY = os.path.join(os.path.dirname(__file__), "duckdb_checks")

# The Parquet tables a check can name, each a view over every compendium's (or conflation's) file of that name in
# the build's duckdb/parquet/filename=<name>/ tree, with that `filename` as a column (docs/DataFormats.md).
TABLES = ("Node", "Clique", "Edge", "Synonyms", "Conflation")

# The tables a check can also name that are one file each, beside the duckdb/parquet/ tree rather than in it. Their own
# `filename` column is the path of the intermediate file a row came from. export_intermediates_to_parquet() writes
# Identifier.parquet and Metadata.parquet there too: add one here when a check needs it.
INTERMEDIATE_TABLES = ("Concord",)

# The tables export_compendia_to_parquet() writes together for every compendium, so one without the others is a gap.
COMPENDIUM_TABLES = ("Node", "Clique", "Edge")

# The pass/fail forms of `expect`, each comparing the query's row count with an integer.
EXPECTATIONS = {
    "rows": lambda count, n: count == n,
    "min_rows": lambda count, n: count >= n,
    "max_rows": lambda count, n: count <= n,
}

# The DuckDB settings every check runs under, in the build and in babel-duckdb-checks; a caller's duckdb_config
# overrides them key by key. A check is meant to be a cheap query, and these settings stop one that isn't from taking
# the machine with it. memory_limit is 16G for the vm.max_map_count reason in check_for_shared_synonyms (#846); one
# thread keeps a query that spills within it; preserve_insertion_order off lets a join or aggregation spill without
# keeping rows in order; and max_temp_directory_size caps that spill, so a query that would need more fails with
# DuckDB's out-of-memory error instead of filling the build's shared tmp_directory (connect_duckdb() would otherwise
# allow 500GB). The cap was set after an Edge-Node join over every identifier with taxa, the first form of
# mixed_taxa_cliques, spilled 57 GB in half an hour over 2025dec11 without finishing; under DuckDB's own defaults
# (80% of RAM, a thread per core) the same join ran out of memory.
CHECKS_DUCKDB_CONFIG = {
    "memory_limit": "16G",
    "threads": 1,
    "preserve_insertion_order": False,
    "max_temp_directory_size": "50GB",
}

# How long one check may run before DuckDB is interrupted. A check over a finished build should take seconds to
# minutes; one that runs this long is doing something it shouldn't (above), and stopping it here fails the build at
# once, naming the check, rather than when SLURM kills the job at its time limit, which skips the clean-up of its
# spill directory (slurm/README.md, "Temporary Scratch Space").
CHECK_TIME_LIMIT_SECONDS = 30 * 60

# How many result rows summary.json keeps per check; the full result is in the check's TSV.
SUMMARY_SAMPLE_ROWS = 20


def load_checks(directory=CHECKS_DIRECTORY):
    """Read and validate every ``*.yaml`` check in ``directory``, returning {check name -> check dict}.

    The name is the file's stem. Raises ``ValueError`` naming the file for an unknown key, a missing
    ``description``/``sql``/``expect``, or an ``expect`` that isn't ``report`` or a one-key mapping from
    ``rows``/``min_rows``/``max_rows`` to a non-negative integer -- so a typo fails in CI, not after a build.
    """
    checks = {}
    for filename in sorted(os.listdir(directory)):
        if not filename.endswith(".yaml"):
            continue
        path = os.path.join(directory, filename)
        with open(path) as inf:
            check = safe_load_yaml_unique_keys(inf)
        if not isinstance(check, dict):
            raise ValueError(f"{path}: a check must be a YAML mapping")
        unknown = check.keys() - {"description", "issue", "sql", "expect"}
        if unknown:
            raise ValueError(f"{path}: unknown keys {sorted(unknown)}")
        for key in ("description", "sql"):
            if not isinstance(check.get(key), str) or not check[key].strip():
                raise ValueError(f"{path}: `{key}` must be a non-empty string")
        expect = check.get("expect")
        if expect != "report" and not (
            isinstance(expect, dict)
            and len(expect) == 1
            and next(iter(expect)) in EXPECTATIONS
            and isinstance(next(iter(expect.values())), int)
            and next(iter(expect.values())) >= 0
        ):
            raise ValueError(
                f"{path}: `expect` must be `report` or one of {sorted(EXPECTATIONS)} mapped to a non-negative integer,"
                f" not {expect!r}"
            )
        checks[filename.removesuffix(".yaml")] = check
    return checks


def _list_directory_above(parquet_root):
    """Return the paths or URLs of the entries in the directory that holds ``parquet_root``, a build's ``duckdb/``.

    Over HTTP this reads that one listing page. A server that has no such page, or refuses to list it, offers no
    files there, so that is an empty list; any other failure is raised."""
    if parquet_root.startswith(("http://", "https://")):
        above = urllib.parse.urljoin(parquet_root.rstrip("/") + "/", "../")
        try:
            return [above + entry for entry in fetch_directory_listing(above)]
        except urllib.error.HTTPError as exc:
            if exc.code in (403, 404):
                return []
            raise
    # resolve(), because the parent of "." is "."
    return [path.as_posix() for path in pathlib.Path(parquet_root).resolve().parent.glob("*.parquet")]


def find_parquet_files(parquet_root):
    """Return {table -> sorted paths or URLs of its files} for each table in TABLES and INTERMEDIATE_TABLES.

    ``parquet_root`` is a build's ``duckdb/parquet/`` directory, either local or an ``http(s)://`` URL whose
    directory listing is crawled (HTTP has no globbing). TABLES are looked for under it, and INTERMEDIATE_TABLES in
    the directory above. A table with no files maps to an empty list. Raises ``ValueError`` if none of TABLES has any
    file, so a mistyped root can't look like a clean result.
    """
    if parquet_root.startswith(("http://", "https://")):
        root = parquet_root if parquet_root.endswith("/") else parquet_root + "/"
        # nginx lists the directory filename=Cell/ as filename%3DCell/. DuckDB's hive partitioning reads only a
        # literal "=": given the encoded URL it sets `filename` to the whole URL, without an error.
        files = [re.sub("%3D", "=", url, flags=re.IGNORECASE) for url in crawl_directory_listing(root)]
    else:
        files = [path.as_posix() for path in pathlib.Path(parquet_root).rglob("*.parquet")]
    files_by_table = {table: sorted(f for f in files if f.rsplit("/", 1)[-1] == f"{table}.parquet") for table in TABLES}
    if not any(files_by_table.values()):
        raise ValueError(f"No Parquet tables ({', '.join(TABLES)}) found under {parquet_root}")
    above = _list_directory_above(parquet_root)
    for table in INTERMEDIATE_TABLES:
        files_by_table[table] = [f for f in above if f.rsplit("/", 1)[-1] == f"{table}.parquet"]
    return files_by_table


def _partition(path):
    """The ``filename=`` partition a Parquet file is in (``Disease``, ``GeneProtein``), or None.

    The partition may start the path: that is what find_parquet_files(".") returns."""
    match = re.search(r"(?:^|/)filename=([^/]+)/[^/]+$", path)
    return match.group(1) if match else None


def find_missing_compendium_tables(files_by_table):
    """Return {table -> sorted compendia without it} for each of COMPENDIUM_TABLES that any compendium lacks.

    A compendium is a ``filename=`` partition with any of those tables; the partitions that hold only
    ``Conflation.parquet`` or ``Synonyms.parquet`` aren't compendia. Every compendium a build exports has all three
    tables, so a gap means a partial download. A check over it still runs, but counts nothing from the missing
    compendia. A compendium with none of the three can't be seen here, so it isn't reported.
    """
    partitions = {table: {_partition(path) for path in files_by_table[table]} - {None} for table in COMPENDIUM_TABLES}
    compendia = set().union(*partitions.values())
    return {table: sorted(compendia - found) for table, found in partitions.items() if compendia - found}


def _register_views(db, files_by_table):
    """Create one view per table over its files, with hive partitioning so each row of a table in TABLES carries its
    ``filename``. A table with no files gets no view, so a check that names it fails on the missing table."""
    for table, files in files_by_table.items():
        if not files:
            logger.warning(f"No {table}.parquet found: a check that reads {table} will fail")
            continue
        file_list = ", ".join("'" + f.replace("'", "''") + "'" for f in files)
        db.execute(
            f"CREATE OR REPLACE VIEW {table} AS SELECT * FROM read_parquet([{file_list}], hive_partitioning = true)"
        )


def _register_macros(db):
    """Create the functions a check can call besides DuckDB's own (docs/DuckDBChecks.md, "Writing a check").

    ``is_publication(curie)`` is src/utils/publication_prefixes.py's definition, which the concord writers use to drop
    citations, so a check can't disagree with them about what a publication is."""
    db.execute(f"CREATE OR REPLACE MACRO is_publication(curie) AS {is_publication_sql('curie')}")


def evaluate(expect, row_count):
    """Return True if ``row_count`` meets ``expect``; a ``report`` check always passes."""
    if expect == "report":
        return True
    (kind, bound), *_ = expect.items()
    return EXPECTATIONS[kind](row_count, bound)


def run_checks(
    parquet_root,
    duckdb_filename,
    output_directory,
    checks=None,
    duckdb_config=None,
    files_by_table=None,
    stop_on_error=True,
    time_limit_seconds=CHECK_TIME_LIMIT_SECONDS,
):
    """Run every check over the Parquet tree at ``parquet_root`` and write the results to ``output_directory``.

    Writes ``<name>.tsv`` (the full result) per check and ``summary.json``: for each check its description, issue,
    expectation, row count, whether it passed and its first SUMMARY_SAMPLE_ROWS rows. Every check runs even if an
    earlier one fails its expectation, so one failure doesn't hide the rest; assert_checks_pass() decides whether
    the build fails.

    A query that errors (bad SQL, a missing column, more spill than CHECKS_DUCKDB_CONFIG allows) raises at once by
    default: in a build, that's a broken check. So does one still running after ``time_limit_seconds``, which is
    interrupted and raises ``RuntimeError`` naming the check. With ``stop_on_error=False`` either is recorded
    instead, as a failed check with ``row_count`` None and the message in ``error``, and the other checks still run.
    That's for an older build, whose schema a check written for the current one may not match.

    :param parquet_root: A local directory or an ``http(s)://`` URL; see find_parquet_files().
    :param checks: {name -> check}, as load_checks() returns; defaults to the committed checks.
    :param duckdb_config: Settings overriding CHECKS_DUCKDB_CONFIG, key by key.
    :param files_by_table: find_parquet_files(parquet_root), if the caller has already called it.
    :param time_limit_seconds: How long each check may run; see CHECK_TIME_LIMIT_SECONDS.
    :return: the summary dict that was written.
    """
    checks = load_checks() if checks is None else checks
    files_by_table = find_parquet_files(parquet_root) if files_by_table is None else files_by_table
    os.makedirs(output_directory, exist_ok=True)
    summary = {}
    with connect_duckdb(duckdb_filename, {**CHECKS_DUCKDB_CONFIG, **(duckdb_config or {})}) as db:
        _register_views(db, files_by_table)
        _register_macros(db)
        for name, check in checks.items():
            tsv_path = os.path.join(output_directory, f"{name}.tsv")
            entry = {
                "description": check["description"].strip(),
                "issue": check.get("issue"),
                "expect": check["expect"],
            }
            timed_out = threading.Event()

            def stop(timed_out=timed_out):
                timed_out.set()
                db.interrupt()

            timer = threading.Timer(time_limit_seconds, stop)
            timer.start()
            try:
                with log_duckdb_settings_on_error(db, f"run_checks: {name}"):
                    db.execute(f"CREATE OR REPLACE TEMP TABLE check_result AS {check['sql']}")
                    row_count = db.execute("SELECT count(*) FROM check_result").fetchone()[0]
                    db.table("check_result").write_csv(tsv_path, sep="\t")
                    result = db.table("check_result").limit(SUMMARY_SAMPLE_ROWS)
                    sample = [dict(zip(result.columns, row)) for row in result.fetchall()]
            except duckdb.Error as exc:
                message = str(exc)
                if timed_out.is_set():
                    message = f"stopped after its time limit of {time_limit_seconds:,} s ({exc})"
                    if stop_on_error:
                        raise RuntimeError(f"DuckDB check {name} {message}: {check['description'].strip()}") from exc
                if stop_on_error:
                    raise
                # A TSV from an earlier run into the same directory would otherwise sit beside this error.
                if os.path.exists(tsv_path):
                    os.remove(tsv_path)
                logger.error(f"DuckDB check {name}: ERROR {message}")
                summary[name] = {**entry, "row_count": None, "passed": False, "error": message, "sample": []}
                continue
            finally:
                timer.cancel()
            passed = evaluate(check["expect"], row_count)
            logger.info(
                f"DuckDB check {name}: {row_count:,} rows, expect {check['expect']}: {'ok' if passed else 'FAILED'}"
            )
            summary[name] = {**entry, "row_count": row_count, "passed": passed, "sample": sample}
    with open(os.path.join(output_directory, "summary.json"), "w") as outf:
        json.dump(summary, outf, indent=2, default=str)
        outf.write("\n")
    return summary


def assert_checks_pass(summary_json, checked_file):
    """Raise ``RuntimeError`` listing every check in ``summary_json`` that failed its expectation; otherwise write
    ``checked_file``. Kept apart from run_checks() so a failed build still has every check's results to read."""
    with open(summary_json) as inf:
        summary = json.load(inf)
    failed = {name: result for name, result in summary.items() if not result["passed"]}
    if failed:
        lines = [
            f"- {name}: "
            + (f"error: {result['error']}" if result.get("error") else f"{result['row_count']:,} rows")
            + f", expected {result['expect']}"
            f"{' (' + result['issue'] + ')' if result.get('issue') else ''}. {result['description']}"
            for name, result in failed.items()
        ]
        raise RuntimeError(
            f"{len(failed)} DuckDB check(s) failed; results are beside {summary_json}:\n" + "\n".join(lines)
        )
    with open(checked_file, "w") as outf:
        outf.write(f"{len(summary)} DuckDB checks passed.\n")
