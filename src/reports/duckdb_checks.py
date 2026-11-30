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
"""

import json
import os

from src.util import get_logger, safe_load_yaml_unique_keys
from src.utils.duckdb_setup import connect_duckdb, log_duckdb_settings_on_error

logger = get_logger(__name__)

# The directory of committed checks; rule run_duckdb_checks globs it, so a new file is picked up automatically.
CHECKS_DIRECTORY = os.path.join(os.path.dirname(__file__), "duckdb_checks")

# The Parquet tables a check can name, each a view over every compendium's (or conflation's) file of that name in
# the build's duckdb/parquet/filename=<name>/ tree, with that `filename` as a column (docs/DataFormats.md).
TABLES = ("Node", "Clique", "Edge", "Synonyms", "Conflation")

# The pass/fail forms of `expect`, each comparing the query's row count with an integer.
EXPECTATIONS = {
    "rows": lambda count, n: count == n,
    "min_rows": lambda count, n: count >= n,
    "max_rows": lambda count, n: count <= n,
}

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


def _register_views(db, parquet_root):
    """Create one view per table in TABLES over ``parquet_root/**/<table>.parquet``, with hive partitioning so each
    row carries its ``filename``."""
    root = parquet_root.replace("'", "''")
    for table in TABLES:
        db.execute(
            f"CREATE OR REPLACE VIEW {table} AS "
            f"SELECT * FROM read_parquet('{root}/**/{table}.parquet', hive_partitioning = true)"
        )


def evaluate(expect, row_count):
    """Return True if ``row_count`` meets ``expect``; a ``report`` check always passes."""
    if expect == "report":
        return True
    (kind, bound), *_ = expect.items()
    return EXPECTATIONS[kind](row_count, bound)


def run_checks(parquet_root, duckdb_filename, output_directory, checks=None, duckdb_config=None):
    """Run every check over the Parquet tree at ``parquet_root`` and write the results to ``output_directory``.

    Writes ``<name>.tsv`` (the full result) per check and ``summary.json``: for each check its description, issue,
    expectation, row count, whether it passed and its first SUMMARY_SAMPLE_ROWS rows. Every check runs even if an
    earlier one fails its expectation, so one failure doesn't hide the rest; assert_checks_pass() decides whether
    the build fails. A query that errors (bad SQL, a missing column) still raises here, at once.

    :param checks: {name -> check}, as load_checks() returns; defaults to the committed checks.
    :return: the summary dict that was written.
    """
    checks = load_checks() if checks is None else checks
    os.makedirs(output_directory, exist_ok=True)
    summary = {}
    with connect_duckdb(duckdb_filename, duckdb_config) as db:
        _register_views(db, parquet_root)
        for name, check in checks.items():
            with log_duckdb_settings_on_error(db, f"run_checks: {name}"):
                db.execute(f"CREATE OR REPLACE TEMP TABLE check_result AS {check['sql']}")
                row_count = db.execute("SELECT count(*) FROM check_result").fetchone()[0]
                db.table("check_result").write_csv(os.path.join(output_directory, f"{name}.tsv"), sep="\t")
                result = db.table("check_result").limit(SUMMARY_SAMPLE_ROWS)
                sample = [dict(zip(result.columns, row)) for row in result.fetchall()]
            passed = evaluate(check["expect"], row_count)
            logger.info(
                f"DuckDB check {name}: {row_count:,} rows, expect {check['expect']}: {'ok' if passed else 'FAILED'}"
            )
            summary[name] = {
                "description": check["description"].strip(),
                "issue": check.get("issue"),
                "expect": check["expect"],
                "row_count": row_count,
                "passed": passed,
                "sample": sample,
            }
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
            f"- {name}: {result['row_count']:,} rows, expected {result['expect']}"
            f"{' (' + result['issue'] + ')' if result.get('issue') else ''}. {result['description']}"
            for name, result in failed.items()
        ]
        raise RuntimeError(
            f"{len(failed)} DuckDB check(s) failed; results are beside {summary_json}:\n" + "\n".join(lines)
        )
    with open(checked_file, "w") as outf:
        outf.write(f"{len(summary)} DuckDB checks passed.\n")
