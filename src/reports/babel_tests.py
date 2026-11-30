"""Run the BabelTests in ``tests/babel_tests/`` against a finished build.

A pull request that changes the output writes down, as BabelTests, what it expects the next build to
contain (``docs/PullRequests.md``). This module is what holds a build to them: it runs every file
against the build's own Parquet exports, writes one row per result, and fails the build if any
assertion a merged pull request made turns out to be false.

The assertions themselves are babel-validation's, the same handlers that run against every deployed
NodeNorm, so "ResolvesWith" means one thing everywhere. Those handlers never call HTTP; they ask a
``NodeNormService`` for three things about a CURIE (its clique leader, the leader's label, its
types), and :class:`ParquetNodeNorm` answers those three from ``Edge``, ``Clique`` and
``Conflation``. It is an emulation of NodeNorm, not NodeNorm: ``docs/tools/BabelTests.md`` lists
where the two are known to differ and how that was measured.
"""

import copy
import csv
import glob
import itertools
import json
import os
from collections import ChainMap, Counter, defaultdict
from pathlib import Path

from babel_validation.assertions import ASSERTION_HANDLERS, NodeNormTest
from babel_validation.core.testrow import TestStatus

from src import util
from src.model.babel_test_files import BabelTestFile, load_babel_test_files
from src.utils.duckdb_setup import connect_duckdb, log_duckdb_settings_on_error

logger = util.get_logger(__name__)

# The columns of the report, one row per result. `params` is a JSON list, since a label can hold
# any character a TSV cell could otherwise use as a separator.
REPORT_COLUMNS = ["file", "issue", "pull_requests", "assertion", "params", "status", "message"]

# What a row's `status` can be. Only FAILED fails the build.
PASSED = "passed"
FAILED = "failed"
# An assertion a build can't answer: SearchByName asks NameRes how it ranks a query, and that
# ranking doesn't exist until the build is loaded into Solr. Reported, never passed.
NOT_CHECKABLE = "not_checkable"
# A CURIE the build put in more than one compendium, in an assertion that comes out the same
# whichever of them answers. (One that comes out differently is FAILED: see evaluate().)
WARNING = "warning"

# An assertion naming several CURIEs that are each in several compendia is tried under every
# combination of answers. Past this many combinations it is failed without trying: no real
# assertion comes near it (the most in 2026jul22's issues is 8), so reaching it means a build
# with duplication on a scale that needs fixing before any assertion about it means anything.
MAX_AMBIGUOUS_COMBINATIONS = 64

_STATUS = {TestStatus.Passed: PASSED, TestStatus.Failed: FAILED, TestStatus.Skipped: NOT_CHECKABLE}

# The conflations NodeNorm applies, in the order it applies them, with the request parameter that
# turns each on and that parameter's default. The defaults are those of the POST body
# babel-validation sends (`CurieList` in NodeNorm's OpenAPI document): GeneProtein on, DrugChemical
# off. They are not the GET endpoint's defaults, where DrugChemical is on.
_CONFLATIONS = (("GeneProtein", "conflate", True), ("DrugChemical", "drug_chemical_conflate", False))


class ParquetNodeNorm:
    """Answer babel-validation's NodeNorm questions from a build's Parquet exports.

    Implements babel-validation's ``NodeNormService`` protocol. Each answer has the shape of a
    NodeNorm result, with only the fields the assertion handlers read::

        {"id": {"identifier": <clique leader>, "label": <its preferred name>}, "type": [<types>]}

    or ``None`` for a CURIE in no compendium. ``label`` is absent when the clique has no preferred
    name, as it is from NodeNorm. A conflated clique whose leader has no name takes the name of its
    first member that has one, again as NodeNorm does. A CURIE that matches nothing exactly is looked up again ignoring
    case, as NodeNorm does (``meddra:10079385`` finds ``MEDDRA:10079385``).

    A CURIE in more than one compendium has more than one answer. NodeNorm gives whichever
    compendium it loaded last, which a build can't know, so this class answers from the first by
    name, lists the CURIE in ``ambiguous``, and offers :meth:`choosing` so that a caller can ask
    what each of the other answers would be.

    Call :meth:`preload` with every CURIE first. A lookup is a scan of every ``Edge.parquet``, so a
    thousand CURIEs in one query cost about what one does; the handlers' own cache-warming calls
    then find everything already here.
    """

    def __init__(self, parquet_root, ancestors=None, expected_compendia=None, duckdb_config=None, progress_bar=True):
        """
        :param parquet_root: A build's ``duckdb/parquet/`` directory, holding
            ``filename=<Compendium>/{Edge,Clique}.parquet`` and ``filename=<Conflation>/Conflation.parquet``.
        :param ancestors: A function from a Biolink class to its list of ancestors, itself first.
            Defaults to the Biolink Model version in ``config.yaml``, which is fetched over the
            network on first use; tests pass their own.
        :param expected_compendia: Compendium names that must each have an ``Edge.parquet``. A glob
            over ``filename=*`` silently skips a compendium whose export is missing, and every CURIE
            in it would then read as "does not normalize", which passes ``DoesNotResolve``.
        :param duckdb_config: Per-call DuckDB settings, as for :func:`connect_duckdb`.
        :param progress_bar: False to stop DuckDB drawing its progress bar over a command's output.
        :raises RuntimeError: if a compendium has an Edge file but no Clique file, or an expected
            compendium has no Edge file.
        """
        self.parquet_root = str(parquet_root)
        self.duckdb_config = duckdb_config
        self.progress_bar = progress_bar
        self._ancestors = ancestors or _config_biolink_ancestors
        self._ancestor_cache: dict[str, list[str]] = {}

        self.compendia = self._partitions("Edge.parquet")
        missing_cliques = sorted(set(self.compendia) - set(self._partitions("Clique.parquet")))
        missing_edges = sorted(set(expected_compendia or []) - set(self.compendia))
        if not self.compendia or missing_cliques or missing_edges:
            raise RuntimeError(
                f"{self.parquet_root} is not a complete Parquet export: {len(self.compendia)} compendia have an "
                f"Edge.parquet; missing Clique.parquet for {missing_cliques}; missing Edge.parquet for {missing_edges}. "
                f"A missing compendium would make every CURIE in it look like one that doesn't normalize."
            )
        self.conflations = self._partitions("Conflation.parquet")

        # What has been read from the build so far. `None` in _edges means "looked up, in no compendium".
        self._edges: dict[str, tuple[str, str] | None] = {}  # curie -> (clique leader, compendium)
        self._conflation_leaders: dict[tuple[str, str], str] = {}  # (conflation, clique leader) -> conflation leader
        self._cliques: dict[str, dict[str, tuple[str | None, str]]] = defaultdict(
            dict
        )  # leader -> compendium -> (name, type)
        # (conflation, conflation leader) -> the first named member's name, for leaders with no name.
        self._conflation_labels: dict[tuple[str, str], str] = {}
        # curie -> every (compendium, clique leader) it has, for the CURIEs that have more than one.
        self.ambiguous: dict[str, list[tuple[str, str]]] = {}

    def __str__(self):
        return f"ParquetNodeNorm({self.parquet_root})"

    def _partitions(self, basename: str) -> list[str]:
        """The ``filename=<name>`` partitions under the root that hold a file called ``basename``."""
        paths = glob.glob(os.path.join(glob.escape(self.parquet_root), "filename=*", basename))
        return sorted(os.path.basename(os.path.dirname(path)).removeprefix("filename=") for path in paths)

    def preload(self, curies) -> None:
        """Read everything needed to answer for ``curies`` from the build, in one pass over it."""
        wanted = sorted({curie for curie in curies if curie not in self._edges})
        if not wanted:
            return
        root = self.parquet_root
        with connect_duckdb(":memory:", self.duckdb_config) as db:
            with log_duckdb_settings_on_error(db, f"ParquetNodeNorm.preload ({len(wanted)} CURIEs)"):
                if not self.progress_bar:
                    # A session setting: duckdb.connect() rejects it as a config option.
                    db.execute("SET enable_progress_bar = false")
                db.execute("CREATE TEMP TABLE wanted AS SELECT unnest(?) AS curie", [wanted])
                edges = db.read_parquet(os.path.join(root, "filename=*", "Edge.parquet"), hive_partitioning=True)  # noqa: F841
                found = db.execute(
                    "SELECT DISTINCT e.curie, e.filename, e.clique_leader FROM edges e SEMI JOIN wanted w ON e.curie = w.curie ORDER BY ALL"
                ).fetchall()

                by_curie = defaultdict(list)
                for curie, compendium, leader in found:
                    by_curie[curie].append((compendium, leader))

                # NodeNorm falls back to a case-insensitive match for a CURIE it doesn't have. A second
                # scan, and only for the CURIEs the first one missed: upper() on every row can't use
                # the Parquet statistics that make the exact match quick.
                unmatched = sorted({curie.upper() for curie in wanted if curie not in by_curie})
                if unmatched:
                    db.execute("CREATE TEMP TABLE unmatched AS SELECT unnest(?) AS curie", [unmatched])
                    by_upper = defaultdict(list)
                    for upper, compendium, leader in db.execute(
                        "SELECT DISTINCT upper(e.curie), e.filename, e.clique_leader FROM edges e "
                        "SEMI JOIN unmatched u ON upper(e.curie) = u.curie ORDER BY ALL"
                    ).fetchall():
                        by_upper[upper].append((compendium, leader))
                    for curie in wanted:
                        if curie not in by_curie and curie.upper() in by_upper:
                            by_curie[curie] = sorted(set(by_upper[curie.upper()]))

                for curie in wanted:
                    memberships = by_curie.get(curie)
                    if not memberships:
                        self._edges[curie] = None
                        continue
                    # Deterministic, not NodeNorm's answer: it serves whichever compendium loaded last.
                    compendium, leader = memberships[0]
                    self._edges[curie] = (leader, compendium)
                    if len(memberships) > 1:
                        self.ambiguous[curie] = memberships

                # Every leader a CURIE could resolve to, not only the one picked above: choosing()
                # answers from the others, and needs their names, types and conflations too.
                leaders = sorted(
                    {edge[0] for edge in self._edges.values() if edge}
                    | {leader for memberships in self.ambiguous.values() for _, leader in memberships}
                )
                db.execute("CREATE TEMP TABLE leaders AS SELECT unnest(?::VARCHAR[]) AS curie", [leaders])
                if self.conflations:
                    conflation = db.read_parquet(  # noqa: F841
                        os.path.join(root, "filename=*", "Conflation.parquet"), hive_partitioning=True
                    )
                    rows = db.execute(
                        "SELECT DISTINCT c.conflation_type, c.curie, c.conflation_leader FROM conflation c "
                        "SEMI JOIN leaders l ON c.curie = l.curie"
                    ).fetchall()
                    for conflation_type, leader, conflation_leader in rows:
                        self._conflation_leaders[(conflation_type, leader)] = conflation_leader
                    db.execute(
                        "INSERT INTO leaders SELECT DISTINCT unnest(?::VARCHAR[])",
                        [sorted(set(self._conflation_leaders.values()) - set(leaders))],
                    )

                cliques = db.read_parquet(os.path.join(root, "filename=*", "Clique.parquet"), hive_partitioning=True)  # noqa: F841
                rows = db.execute(
                    "SELECT c.clique_leader, c.filename, c.preferred_name, c.biolink_type FROM cliques c "
                    "SEMI JOIN leaders l ON c.clique_leader = l.curie"
                ).fetchall()
                for leader, compendium, preferred_name, biolink_type in rows:
                    self._cliques[leader][compendium] = (preferred_name or None, biolink_type)

                # A conflated clique takes the label of its first member that has one. That is
                # nearly always the leader, so the members are only read for the leaders with no
                # name of their own (408 DrugChemical leaders in 2026jul22, and no GeneProtein one).
                unnamed = sorted(
                    {
                        leader
                        for leader in self._conflation_leaders.values()
                        if not any(name for name, _ in self._cliques.get(leader, {}).values())
                    }
                )
                if unnamed:
                    db.execute("CREATE TEMP TABLE unnamed AS SELECT unnest(?) AS curie", [unnamed])
                    # Members in the order the conflation lists them. The Parquet has no column for
                    # that, but the exporter writes each group's rows in order, so the row number is it.
                    ordered = db.read_parquet(  # noqa: F841
                        os.path.join(root, "filename=*", "Conflation.parquet"),
                        hive_partitioning=True,
                        file_row_number=True,
                    )
                    rows = db.execute(
                        "SELECT o.conflation_type, o.conflation_leader, first(c.preferred_name ORDER BY o.file_row_number) "
                        "FROM ordered o SEMI JOIN unnamed u ON o.conflation_leader = u.curie "
                        "JOIN cliques c ON c.clique_leader = o.curie "
                        "WHERE c.preferred_name IS NOT NULL AND c.preferred_name <> '' GROUP BY ALL"
                    ).fetchall()
                    for conflation_type, leader, name in rows:
                        self._conflation_labels[(conflation_type, leader)] = name

    def choosing(self, choices: dict[str, tuple[str, str]]) -> "ParquetNodeNorm":
        """A view of the same build that answers for each CURIE in ``choices`` from the given
        ``(compendium, clique leader)``, one of its entries in ``ambiguous``.

        The view shares everything this object has read, so making one costs nothing.
        """
        view = copy.copy(self)
        overrides = {curie: (leader, compendium) for curie, (compendium, leader) in choices.items()}
        view._edges = ChainMap(overrides, self._edges)
        return view

    def _types(self, biolink_type: str) -> list[str]:
        if biolink_type not in self._ancestor_cache:
            self._ancestor_cache[biolink_type] = list(self._ancestors(biolink_type))
        return self._ancestor_cache[biolink_type]

    def _result(self, curie: str, flags: dict[str, bool]) -> dict | None:
        """Compose NodeNorm's answer for one preloaded CURIE under the given conflation flags."""
        edge = self._edges[curie]
        if edge is None:
            return None
        leader, compendium = edge
        conflated_by = None
        for conflation_type, parameter, _ in _CONFLATIONS:
            if flags[parameter] and (conflation_type, leader) in self._conflation_leaders:
                leader = self._conflation_leaders[(conflation_type, leader)]
                conflated_by = conflation_type
        cliques = self._cliques.get(leader, {})
        # The CURIE's own compendium if the leader didn't change; otherwise the conflation leader's.
        if compendium not in cliques and cliques:
            compendium = sorted(cliques)[0]
        preferred_name, biolink_type = cliques.get(compendium, (None, None))
        if not preferred_name and conflated_by:
            preferred_name = self._conflation_labels.get((conflated_by, leader))
        identifier = {"identifier": leader}
        if preferred_name:
            identifier["label"] = preferred_name
        return {"id": identifier, "type": self._types(biolink_type) if biolink_type else []}

    def normalize_curies(self, curies: list[str], **params) -> dict[str, dict | None]:
        """One entry per requested CURIE, in request order, ``None`` for one in no compendium.

        Accepts NodeNorm's two conflation parameters and nothing else: a parameter this class
        doesn't implement must fail, not be ignored into a wrong answer.
        """
        if not curies or not isinstance(curies, list):
            raise ValueError(f"curies must be a non-empty list when calling normalize_curies({curies!r}) on {self}")
        flags = {parameter: default for _, parameter, default in _CONFLATIONS}
        unknown = sorted(set(params) - set(flags))
        if unknown:
            raise ValueError(f"{self} doesn't implement the NodeNorm parameters {unknown}; only {sorted(flags)}")
        flags.update({name: bool(value) for name, value in params.items()})
        self.preload(curies)
        return {curie: self._result(curie, flags) for curie in curies}

    def normalize_curie(self, curie: str, **params) -> dict | None:
        """The answer for a single CURIE."""
        return self.normalize_curies([curie], **params)[curie]

    def invalidate_curie(self, curie: str) -> None:
        """Part of the protocol; a finished build's answer can't go stale, so there is nothing to drop."""


def _config_biolink_ancestors(biolink_type: str) -> list[str]:
    """A Biolink class and its ancestors as mapped class URIs, from the model version in ``config.yaml``.

    The same list ``NodeFactory.get_ancestors()`` builds, and the one NodeNorm returns as ``type``:
    mixins included, the class itself first.
    """
    toolkit = util.get_biolink_model_toolkit(util.get_config()["biolink_version"])
    ancestors = [toolkit.get_element(name)["class_uri"] for name in toolkit.get_ancestors(biolink_type)]
    return ancestors if biolink_type in ancestors else [biolink_type, *ancestors]


class _NoNodeNorm:
    """A ``NodeNormService`` that knows nothing, for checking parameters without looking anything up."""

    def __str__(self):
        return "no NodeNorm"

    def normalize_curies(self, curies, **params):
        return dict.fromkeys(curies)

    def normalize_curie(self, curie, **params):
        return None

    def invalidate_curie(self, curie):
        pass


def handler_problems(test_file: BabelTestFile) -> list[str]:
    """What babel-validation would reject in a file before running it: unknown assertions and bad parameters.

    ``src.model.babel_test_files`` checks a file's structure without babel-validation; this is the
    other half, and the unit tests run it over every committed file so that a misspelt assertion
    is caught in a pull request and not at the end of a build.
    """
    problems = []
    for name, params_lists in test_file.assertions.items():
        handler = ASSERTION_HANDLERS.get(name.lower())
        if handler is None:
            known = sorted(type(h).display_name() for h in ASSERTION_HANDLERS.values())
            problems.append(f"{test_file.path.name}: `{name}` is not an assertion babel-validation knows ({known})")
            continue
        for prepared in handler.prepare_params_lists(params_lists, _NoNodeNorm(), test_file.path.name):
            if prepared.failure:
                problems.append(f"{test_file.path.name}: {prepared.failure.message}")
    return problems


def _curies_to_look_up(test_files: list[BabelTestFile]) -> list[str]:
    """Every parameter of every NodeNorm assertion that the handler will look up as a CURIE."""
    curies = []
    for test_file in test_files:
        for name, params_lists in test_file.assertions.items():
            handler = ASSERTION_HANDLERS.get(name.lower())
            if isinstance(handler, NodeNormTest):
                for params in params_lists:
                    curies.extend(param.strip() for param in handler.curie_params(params))
    return curies


def evaluate(test_files: list[BabelTestFile], nodenorm) -> list[dict]:
    """Run every assertion in ``test_files`` against ``nodenorm``, returning one report row per result.

    ``nodenorm`` is any ``NodeNormService``: a :class:`ParquetNodeNorm` for a build, or
    babel-validation's ``CachedNodeNorm`` for a deployment. Each params list is handed to its
    handler separately, so that a row can say which parameters it is about; a handler yields one
    result per CURIE checked, so one params list can produce several rows.
    """
    if hasattr(nodenorm, "preload"):
        nodenorm.preload(_curies_to_look_up(test_files))

    rows = []
    for test_file in test_files:
        label = f"{test_file.path.name} (#{test_file.issue})"

        def row(assertion, params, status, message, test_file=test_file):
            return {
                "file": test_file.path.name,
                "issue": test_file.issue,
                "pull_requests": ",".join(str(number) for number in test_file.pull_requests),
                "assertion": assertion,
                "params": json.dumps(params, ensure_ascii=False),
                "status": status,
                "message": " ".join(str(message).split()),
            }

        for name, params_lists in test_file.assertions.items():
            handler = ASSERTION_HANDLERS.get(name.lower())
            for params in params_lists:
                if handler is None:
                    rows.append(row(name, params, FAILED, f"`{name}` is not an assertion babel-validation knows"))
                elif not isinstance(handler, NodeNormTest):
                    rows.append(
                        row(
                            name,
                            params,
                            NOT_CHECKABLE,
                            f"{name} is not answered by NodeNorm, so a build can't check it",
                        )
                    )
                else:
                    for status, message in _verdicts(handler, params, nodenorm, label):
                        rows.append(row(name, params, status, message))
    return rows


def _verdicts(handler, params: list[str], nodenorm, label: str) -> list[tuple[str, str]]:
    """One params list's results as ``(status, message)`` pairs, under every answer the build could give.

    For most params lists that is one answer. When a CURIE in the list is in more than one
    compendium, NodeNorm will answer from whichever it loads last, so the assertion is run once per
    combination of answers. A result that is the same under all of them stands, followed by a
    warning naming the duplicated CURIE. A result that differs is failed: an assertion that holds
    only if the compendia happen to load in the right order is not one the build satisfies.
    """
    ambiguous = getattr(nodenorm, "ambiguous", {})
    duplicated = sorted({param.strip() for param in params} & set(ambiguous))

    def run(service):
        return [
            (_STATUS[result.status], result.message) for result in handler.test_with_nodenorm([params], service, label)
        ]

    if not duplicated:
        return run(nodenorm)

    memberships = "; ".join(f"{curie} is {leader} in {c}" for curie in duplicated for c, leader in ambiguous[curie])
    combinations = list(
        itertools.islice(itertools.product(*(ambiguous[curie] for curie in duplicated)), MAX_AMBIGUOUS_COMBINATIONS + 1)
    )
    if len(combinations) > MAX_AMBIGUOUS_COMBINATIONS:
        return [
            (
                FAILED,
                f"More than {MAX_AMBIGUOUS_COMBINATIONS} ways to answer, because of CURIEs in several compendia: {memberships}",
            )
        ]
    outcomes = [run(nodenorm.choosing(dict(zip(duplicated, combination)))) for combination in combinations]

    verdicts = []
    for position, (status, message) in enumerate(outcomes[0]):
        alternatives = {outcome[position] for outcome in outcomes if position < len(outcome)}
        if len({alternative[0] for alternative in alternatives}) > 1 or any(
            len(o) != len(outcomes[0]) for o in outcomes
        ):
            both = " | ".join(f"{s}: {m}" for s, m in sorted(alternatives))
            verdicts.append((FAILED, f"Depends on which compendium NodeNorm answers from ({memberships}). {both}"))
        else:
            verdicts.append((status, message))
    verdicts.append((WARNING, f"In more than one compendium: {memberships}"))
    return verdicts


def compare_backends(test_files: list[BabelTestFile], first, second) -> list[dict]:
    """Run the same assertions against two NodeNorm services and return the ones they disagree on.

    This is how the Parquet stand-in is checked: a build's exports and the NodeNorm that build was
    loaded into should give every assertion the same verdict. Each returned dict names the file,
    assertion and params, with the statuses and messages each service gave. Warnings are left out,
    since only the stand-in can produce them.
    """

    def verdicts(nodenorm):
        by_key = defaultdict(list)
        for row in evaluate(test_files, nodenorm):
            if row["status"] != WARNING:
                by_key[(row["file"], row["assertion"], row["params"])].append((row["status"], row["message"]))
        return by_key

    first_verdicts, second_verdicts = verdicts(first), verdicts(second)
    disagreements = []
    for key in first_verdicts:
        ours, theirs = first_verdicts[key], second_verdicts.get(key, [])
        if [status for status, _ in ours] != [status for status, _ in theirs]:
            filename, assertion, params = key
            disagreements.append(
                {"file": filename, "assertion": assertion, "params": params, "first": ours, "second": theirs}
            )
    return disagreements


def write_report(rows: list[dict], report_tsv) -> None:
    """Write the result rows as a tab-separated file with a header."""
    util.ensure_parent_dir(report_tsv)
    with open(report_tsv, "w", newline="") as outf:
        writer = csv.DictWriter(outf, fieldnames=REPORT_COLUMNS, delimiter="\t", lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def run_babel_tests(repo_root, parquet_root, report_tsv, expected_compendia=None, duckdb_config=None) -> list[dict]:
    """Run every BabelTest file under ``repo_root`` against a build's Parquet exports and write the report.

    Always writes the report, whatever it says; :func:`assert_babel_tests_pass` is what reads it and
    fails the build, so the report is there to read when it does.

    :param repo_root: The checkout whose ``tests/babel_tests/`` to run: the one the build was made from.
    :param parquet_root: The build's ``duckdb/parquet/`` directory.
    :param report_tsv: Where to write the report (``REPORT_COLUMNS``).
    :param expected_compendia: See :class:`ParquetNodeNorm`.
    :return: The report rows.
    """
    test_files = load_babel_test_files(Path(repo_root))
    nodenorm = ParquetNodeNorm(parquet_root, expected_compendia=expected_compendia, duckdb_config=duckdb_config)
    rows = evaluate(test_files, nodenorm)
    write_report(rows, report_tsv)
    logger.info(
        "Ran %d BabelTest files against %d compendia in %s: %s",
        len(test_files),
        len(nodenorm.compendia),
        parquet_root,
        summarize(rows),
    )
    return rows


def summarize(rows: list[dict]) -> str:
    """One line counting the results by status, and the files they came from."""
    counts = Counter(row["status"] for row in rows)
    by_status = ", ".join(f"{counts[status]} {status}" for status in (PASSED, FAILED, NOT_CHECKABLE, WARNING))
    return f"{len(rows)} results from {len({row['file'] for row in rows})} BabelTest files: {by_status}"


def assert_babel_tests_pass(report_tsv, checked_file) -> None:
    """Fail the build when an assertion in ``tests/babel_tests/`` is false of it.

    Every file there was added by a merged pull request as a statement of what that pull request does
    to the output. A failure means the build does not contain a change that ``main`` says it does.
    Like the duplicate-clique-leader control, this raises late: every other output is complete and the
    report is on disk, and only ``reports/duckdb/done``, and so ``rule all``, is withheld.

    The way out is never to edit an assertion until it passes. Either the build is wrong and gets
    fixed, or the pull request didn't do what it said: reopen its issue and delete its file in a
    commit (``docs/PullRequests.md``, "After the merge"), then re-run this rule.

    :param report_tsv: The report written by :func:`run_babel_tests`.
    :param checked_file: Written (with a one-line summary) only when nothing failed.
    :raises RuntimeError: listing every failed assertion by issue, or if the report is empty.
    """
    with open(report_tsv, newline="") as inf:
        rows = list(csv.DictReader(inf, delimiter="\t"))
    if not rows:
        raise RuntimeError(
            f"{report_tsv} has no results: no BabelTests ran, which is not the same as all of them passing."
        )

    summary = summarize(rows)
    failures = [row for row in rows if row["status"] == FAILED]
    if failures:
        by_issue = defaultdict(list)
        for row in failures:
            by_issue[(row["issue"], row["file"], row["pull_requests"])].append(row)
        lines = [f"{summary}. {len(failures)} assertions from {len(by_issue)} issues are false of this build:"]
        for (issue, filename, pull_requests), issue_rows in by_issue.items():
            source = f"from #{pull_requests.replace(',', ', #')}" if pull_requests else "an issue closed by hand"
            lines.append(f"#{issue} (tests/babel_tests/{filename}, {source}):")
            lines.extend(f"  {row['assertion']} {row['params']}: {row['message']}" for row in issue_rows)
        lines.append(
            "Don't edit an assertion to make it pass. Fix the build, or, if the pull request didn't do what it said, "
            'reopen its issue and delete its file in a commit (docs/PullRequests.md, "After the merge").'
        )
        raise RuntimeError("\n".join(lines))
    logger.info(summary)
    with open(checked_file, "w") as outf:
        outf.write(summary + "\n")
