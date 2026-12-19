"""Tests for src/reports/babel_tests.py: the Parquet stand-in for NodeNorm, the runner and the build control.

The fixture is a six-clique build written to tmp_path as the DuckDB export lays it out
(`filename=<Compendium>/{Edge,Clique}.parquet`, `filename=<Conflation>/Conflation.parquet`). The
assertions are babel-validation's real handlers, so these tests also pin that the stand-in gives
them what they expect of a NodeNorm.
"""

import csv

import duckdb
import pytest

from src.model.babel_test_files import BabelTestFile, load_babel_test_files
from src.reports import babel_tests
from src.reports.babel_tests import ParquetNodeNorm
from tests.conftest import REPO_ROOT

pytestmark = pytest.mark.unit

# (compendium, clique leader, preferred name, Biolink type, members)
CLIQUES = [
    ("Gene", "NCBIGene:1017", "CDK2", "biolink:Gene", ["NCBIGene:1017", "HGNC:1771"]),
    ("Protein", "UniProtKB:P24941", "CDK2_HUMAN", "biolink:Protein", ["UniProtKB:P24941", "PR:P24941"]),
    ("SmallMolecule", "CHEBI:15365", "Aspirin", "biolink:SmallMolecule", ["CHEBI:15365", "MESH:D001241"]),
    ("Drug", "RXCUI:1191", "aspirin (drug)", "biolink:Drug", ["RXCUI:1191"]),
    # A drug/chemical conflation whose leader has no name; its third member is the first with one.
    ("SmallMolecule", "CHEBI:9", None, "biolink:SmallMolecule", ["CHEBI:9"]),
    ("Drug", "RXCUI:91", None, "biolink:Drug", ["RXCUI:91"]),
    ("Drug", "RXCUI:92", "ninety-two", "biolink:Drug", ["RXCUI:92"]),
    ("Drug", "RXCUI:93", "ninety-three", "biolink:Drug", ["RXCUI:93"]),
    # No preferred name, and a member the Drug compendium also claims.
    ("SmallMolecule", "CHEBI:1", None, "biolink:SmallMolecule", ["CHEBI:1", "UMLS:C0000001"]),
    ("Drug", "RXCUI:2", "a drug", "biolink:Drug", ["RXCUI:2", "UMLS:C0000001"]),
]
# (conflation, conflation leader, member clique leaders)
CONFLATIONS = [
    ("GeneProtein", "NCBIGene:1017", ["NCBIGene:1017", "UniProtKB:P24941"]),
    ("DrugChemical", "CHEBI:15365", ["CHEBI:15365", "RXCUI:1191"]),
    ("DrugChemical", "CHEBI:9", ["CHEBI:9", "RXCUI:91", "RXCUI:92", "RXCUI:93"]),
]


def _ancestors(biolink_type):
    """A stand-in for the Biolink Model, which the real default fetches over the network."""
    return [biolink_type, "biolink:NamedThing"]


def _write(con, path, columns, rows):
    path.parent.mkdir(parents=True, exist_ok=True)
    con.execute(f"CREATE OR REPLACE TABLE t({', '.join(f'{c} VARCHAR' for c in columns)})")
    con.executemany(f"INSERT INTO t VALUES ({', '.join('?' * len(columns))})", rows)
    con.execute(f"COPY t TO '{path}' (FORMAT PARQUET)")


@pytest.fixture
def parquet_root(tmp_path):
    """A small build's Parquet exports."""
    root = tmp_path / "parquet"
    con = duckdb.connect()
    for compendium in sorted({clique[0] for clique in CLIQUES}):
        cliques = [clique for clique in CLIQUES if clique[0] == compendium]
        edges = [(leader, curie) for _, leader, _, _, members in cliques for curie in members]
        _write(con, root / f"filename={compendium}" / "Edge.parquet", ["clique_leader", "curie"], edges)
        rows = [(leader, name, biolink_type) for _, leader, name, biolink_type, _ in cliques]
        _write(
            con,
            root / f"filename={compendium}" / "Clique.parquet",
            ["clique_leader", "preferred_name", "biolink_type"],
            rows,
        )
    # One file per conflation type, holding every group of that type with its members in order.
    for conflation in sorted({conflation for conflation, _, _ in CONFLATIONS}):
        rows = [(c, leader, member) for c, leader, members in CONFLATIONS if c == conflation for member in members]
        columns = ["conflation_type", "conflation_leader", "curie"]
        _write(con, root / f"filename={conflation}" / "Conflation.parquet", columns, rows)
    return root


@pytest.fixture
def nodenorm(parquet_root):
    return ParquetNodeNorm(parquet_root, ancestors=_ancestors)


def _test_file(assertions, issue=1, pull_requests=(2,)):
    return BabelTestFile(
        path=REPO_ROOT / "tests" / "babel_tests" / f"{issue}.yaml",
        issue=issue,
        pull_requests=pull_requests,
        purpose="post-build",
        justification="A test file.",
        assertions=assertions,
    )


def _statuses(rows):
    return [row["status"] for row in rows]


# THE PARQUET STAND-IN


def test_member_resolves_to_its_clique_leader_with_label_and_types(nodenorm):
    """Should return the leader, its preferred name, and its type followed by its ancestors."""
    assert nodenorm.normalize_curie("MESH:D001241") == {
        "id": {"identifier": "CHEBI:15365", "label": "Aspirin"},
        "type": ["biolink:SmallMolecule", "biolink:NamedThing"],
    }


def test_results_keep_request_order_and_none_for_unknown(nodenorm):
    """Should return one entry per CURIE in the order asked, None for one in no compendium."""
    results = nodenorm.normalize_curies(["FAKE:1", "HGNC:1771"])
    assert list(results) == ["FAKE:1", "HGNC:1771"]
    assert results["FAKE:1"] is None
    assert results["HGNC:1771"]["id"]["identifier"] == "NCBIGene:1017"


def test_clique_without_preferred_name_has_no_label_key(nodenorm):
    """Should omit `label`, as NodeNorm does, so HasLabel reports it missing instead of comparing with None."""
    assert nodenorm.normalize_curie("CHEBI:1")["id"] == {"identifier": "CHEBI:1"}


def test_gene_protein_conflation_is_on_by_default(nodenorm):
    """Should send a protein to its gene, with the gene's label and type, unless `conflate` is off."""
    assert nodenorm.normalize_curie("PR:P24941") == {
        "id": {"identifier": "NCBIGene:1017", "label": "CDK2"},
        "type": ["biolink:Gene", "biolink:NamedThing"],
    }
    assert nodenorm.normalize_curie("PR:P24941", conflate=False)["id"]["identifier"] == "UniProtKB:P24941"


def test_drug_chemical_conflation_is_off_by_default(nodenorm):
    """Should leave a drug in its own clique unless `drug_chemical_conflate` is on, as NodeNorm's POST does."""
    assert nodenorm.normalize_curie("RXCUI:1191")["id"]["identifier"] == "RXCUI:1191"
    conflated = nodenorm.normalize_curie("RXCUI:1191", drug_chemical_conflate=True)
    assert conflated["id"] == {"identifier": "CHEBI:15365", "label": "Aspirin"}
    assert conflated["type"][0] == "biolink:SmallMolecule"


def test_conflated_clique_with_an_unnamed_leader_takes_its_first_named_members_label(nodenorm):
    """Should label the conflated clique from the first member, in the conflation's order, that has a name.

    NodeNorm does this: in 2026jul22, RXCUI:2723756 conflates to the unnamed DRUGBANK:DB22790 and
    comes back labelled with its own name, as the first named member. Without conflation the
    leader's clique still has no label.
    """
    for member in ("CHEBI:9", "RXCUI:91", "RXCUI:93"):
        conflated = nodenorm.normalize_curie(member, drug_chemical_conflate=True)
        assert conflated["id"] == {"identifier": "CHEBI:9", "label": "ninety-two"}
    assert nodenorm.normalize_curie("CHEBI:9")["id"] == {"identifier": "CHEBI:9"}


def test_unknown_parameter_raises(nodenorm):
    """Should refuse a NodeNorm parameter it doesn't implement, not ignore it."""
    with pytest.raises(ValueError, match="individual_types"):
        nodenorm.normalize_curies(["CHEBI:1"], individual_types=True)
    with pytest.raises(ValueError, match="non-empty list"):
        nodenorm.normalize_curies([])


def test_curie_in_two_compendia_is_recorded_as_ambiguous(nodenorm):
    """Should answer from the first compendium by name and remember every membership."""
    assert nodenorm.normalize_curie("UMLS:C0000001")["id"]["identifier"] == "RXCUI:2"
    assert nodenorm.ambiguous == {"UMLS:C0000001": [("Drug", "RXCUI:2"), ("SmallMolecule", "CHEBI:1")]}


def test_choosing_answers_from_the_named_compendium(nodenorm):
    """Should give the other compendium's answer in the view, and leave the original as it was."""
    nodenorm.preload(["UMLS:C0000001"])
    view = nodenorm.choosing({"UMLS:C0000001": ("SmallMolecule", "CHEBI:1")})
    assert view.normalize_curie("UMLS:C0000001")["type"][0] == "biolink:SmallMolecule"
    assert nodenorm.normalize_curie("UMLS:C0000001")["type"][0] == "biolink:Drug"


def test_curie_matching_nothing_exactly_is_matched_ignoring_case(nodenorm):
    """Should resolve `mesh:d001241` as NodeNorm does, and still return None for a CURIE in no compendium."""
    assert nodenorm.normalize_curie("mesh:d001241")["id"]["identifier"] == "CHEBI:15365"
    assert nodenorm.normalize_curie("Hgnc:1771")["id"]["identifier"] == "NCBIGene:1017"
    assert nodenorm.normalize_curie("fake:1") is None


def test_progress_bar_can_be_turned_off(parquet_root):
    """Should answer the same with DuckDB's progress bar off, which is a session setting and not a connect option."""
    quiet = ParquetNodeNorm(parquet_root, ancestors=_ancestors, progress_bar=False)
    assert quiet.normalize_curie("MESH:D001241")["id"]["identifier"] == "CHEBI:15365"


def test_preload_reads_each_curie_once(nodenorm, monkeypatch):
    """Should answer a preloaded CURIE without opening the build again."""
    nodenorm.preload(["CHEBI:15365", "FAKE:1"])
    monkeypatch.setattr(babel_tests, "connect_duckdb", lambda *args, **kwargs: pytest.fail("read the build again"))
    assert nodenorm.normalize_curie("CHEBI:15365")["id"]["identifier"] == "CHEBI:15365"
    assert nodenorm.normalize_curie("FAKE:1") is None


def test_incomplete_export_raises(parquet_root):
    """Should refuse a root where a compendium lacks its Clique file, or an expected compendium is absent.

    A glob over `filename=*` skips a missing compendium without a word, and every CURIE in it would
    then pass DoesNotResolve.
    """
    with pytest.raises(RuntimeError, match=r"missing Edge.parquet for \['Disease'\]"):
        ParquetNodeNorm(parquet_root, ancestors=_ancestors, expected_compendia=["Gene", "Disease"])
    (parquet_root / "filename=Gene" / "Clique.parquet").unlink()
    with pytest.raises(RuntimeError, match=r"missing Clique.parquet for \['Gene'\]"):
        ParquetNodeNorm(parquet_root, ancestors=_ancestors)


# RUNNING ASSERTIONS


@pytest.mark.parametrize(
    "assertion, params, expected",
    [
        ("Resolves", ["HGNC:1771"], ["passed"]),
        ("Resolves", ["FAKE:1"], ["failed"]),
        ("DoesNotResolve", ["UniProtKB:P0DP24|P0DP23|P0DP25"], ["passed"]),
        ("DoesNotResolve", ["CHEBI:15365"], ["failed"]),
        ("ResolvesWith", ["CHEBI:15365", "MESH:D001241"], ["passed", "passed"]),
        ("ResolvesWith", ["NCBIGene:1017", "PR:P24941"], ["passed", "passed"]),
        ("ResolvesWith", ["CHEBI:15365", "RXCUI:1191"], ["passed", "failed"]),
        ("DoesNotResolveWith", ["CHEBI:15365", "RXCUI:1191"], ["passed"]),
        ("DoesNotResolveWith", ["CHEBI:15365", "MESH:D001241"], ["failed"]),
        ("HasLabel", ["MESH:D001241", "Aspirin"], ["passed"]),
        ("HasLabel", ["MESH:D001241", "aspirin"], ["failed"]),
        ("HasLabel", ["CHEBI:1", "anything"], ["failed"]),
        ("ResolvesWithType", ["biolink:SmallMolecule", "MESH:D001241"], ["passed"]),
        ("ResolvesWithType", ["biolink:NamedThing", "MESH:D001241"], ["passed"]),
        ("ResolvesWithType", ["biolink:Drug", "MESH:D001241"], ["failed"]),
        ("resolveswith", ["CHEBI:15365", "MESH:D001241"], ["passed", "passed"]),
        ("ResolvesWith", ["CHEBI:15365"], ["failed"]),
        ("NotAnAssertion", ["CHEBI:15365"], ["failed"]),
        ("SearchByName", ["aspirin", "CHEBI:15365"], ["not_checkable"]),
    ],
)
def test_each_assertion_against_the_stand_in(nodenorm, assertion, params, expected):
    """Should give babel-validation's own verdict on each assertion, one row per result."""
    rows = babel_tests.evaluate([_test_file({assertion: [params]})], nodenorm)
    assert _statuses(rows) == expected
    assert {row["assertion"] for row in rows} == {assertion}


def test_rows_name_the_file_issue_pull_requests_and_params(nodenorm):
    """Should carry enough in each row to find the assertion and the pull request that made it."""
    test_file = _test_file(
        {"HasLabel": [["MESH:D001241", 'a "quoted"\tlabel']]}, issue=1109, pull_requests=(1110, 1300)
    )
    (row,) = babel_tests.evaluate([test_file], nodenorm)
    assert row["file"] == "1109.yaml"
    assert row["issue"] == 1109
    assert row["pull_requests"] == "1110,1300"
    assert row["params"] == '["MESH:D001241", "a \\"quoted\\"\\tlabel"]'
    assert "\t" not in row["message"] and "\n" not in row["message"]


def test_assertion_unaffected_by_an_ambiguous_curie_passes_with_a_warning(nodenorm):
    """Should let `Resolves` pass for a CURIE in two compendia, since it resolves in both, and say where it is."""
    rows = babel_tests.evaluate([_test_file({"Resolves": [["UMLS:C0000001"]]})], nodenorm)
    assert _statuses(rows) == ["passed", "warning"]
    assert "UMLS:C0000001 is RXCUI:2 in Drug; UMLS:C0000001 is CHEBI:1 in SmallMolecule" in rows[1]["message"]


@pytest.mark.parametrize(
    "assertion, params",
    [
        # True if NodeNorm answers from Drug, false if from SmallMolecule.
        ("ResolvesWithType", ["biolink:Drug", "UMLS:C0000001"]),
        ("ResolvesWith", ["UMLS:C0000001", "RXCUI:2"]),
        # The other way round: true only if it answers from SmallMolecule, which is not this class's own pick.
        ("ResolvesWith", ["UMLS:C0000001", "CHEBI:1"]),
        ("DoesNotResolveWith", ["UMLS:C0000001", "RXCUI:2"]),
    ],
)
def test_assertion_that_depends_on_the_compendium_fails(nodenorm, assertion, params):
    """Should fail an assertion that holds under one of a duplicated CURIE's answers and not the other.

    NodeNorm serves whichever compendium loaded last, so such an assertion is true of the build only
    by luck. It must fail whichever answer this class would have picked on its own.
    """
    rows = babel_tests.evaluate([_test_file({assertion: [params]})], nodenorm)
    assert "failed" in _statuses(rows)
    assert _statuses(rows)[-1] == "warning"
    failed = next(row for row in rows if row["status"] == "failed")
    assert failed["message"].startswith("Depends on which compendium NodeNorm answers from")
    assert "passed: " in failed["message"] and "failed: " in failed["message"]


def test_too_many_ambiguous_combinations_fails_without_trying(nodenorm, monkeypatch):
    """Should fail outright when the CURIEs' possible answers multiply past the limit."""
    monkeypatch.setattr(babel_tests, "MAX_AMBIGUOUS_COMBINATIONS", 1)
    rows = babel_tests.evaluate([_test_file({"Resolves": [["UMLS:C0000001"]]})], nodenorm)
    assert _statuses(rows) == ["failed"]
    assert "More than 1 ways to answer" in rows[0]["message"]


# THE BUILD CONTROL


def _report(tmp_path, nodenorm, assertions):
    report = tmp_path / "reports" / "duckdb" / "babel_tests.tsv"
    babel_tests.write_report(
        babel_tests.evaluate([_test_file(assertions, issue=1109, pull_requests=(1110,))], nodenorm), report
    )
    return report


def test_report_round_trips_through_csv(tmp_path, nodenorm):
    """Should write a header and one line per row that csv reads back unchanged."""
    report = _report(tmp_path, nodenorm, {"HasLabel": [["MESH:D001241", "tab\there"]]})
    with open(report, newline="") as inf:
        (row,) = csv.DictReader(inf, delimiter="\t")
    assert list(row) == babel_tests.REPORT_COLUMNS
    assert row["params"] == '["MESH:D001241", "tab\\there"]'


def test_control_passes_and_writes_the_summary(tmp_path, nodenorm):
    """Should write the checked file when nothing failed, counting warnings and uncheckable rows."""
    report = _report(
        tmp_path,
        nodenorm,
        {"Resolves": [["HGNC:1771"], ["UMLS:C0000001"]], "SearchByName": [["aspirin", "CHEBI:15365"]]},
    )
    checked = tmp_path / "babel_tests.checked"
    babel_tests.assert_babel_tests_pass(report, checked)
    assert checked.read_text() == "4 results from 1 BabelTest files: 2 passed, 0 failed, 1 not_checkable, 1 warning\n"


def test_control_raises_naming_the_issue_and_the_way_out(tmp_path, nodenorm):
    """Should raise with the issue, its file and pull request, the failed assertion, and what to do."""
    report = _report(tmp_path, nodenorm, {"Resolves": [["HGNC:1771"]], "DoesNotResolve": [["CHEBI:15365"]]})
    checked = tmp_path / "babel_tests.checked"
    with pytest.raises(RuntimeError) as excinfo:
        babel_tests.assert_babel_tests_pass(report, checked)
    message = str(excinfo.value)
    assert "1 assertions from 1 issues are false of this build" in message
    assert "#1109 (tests/babel_tests/1109.yaml, from #1110):" in message
    assert 'DoesNotResolve ["CHEBI:15365"]' in message
    assert "reopen its issue and delete its file" in message
    assert not checked.exists()


def test_control_names_an_issue_closed_by_hand(tmp_path, nodenorm):
    """Should say a failing file has no pull request, not print an empty `from #`."""
    report = tmp_path / "babel_tests.tsv"
    test_file = _test_file({"DoesNotResolve": [["CHEBI:15365"]]}, issue=490, pull_requests=())
    babel_tests.write_report(babel_tests.evaluate([test_file], nodenorm), report)
    with pytest.raises(RuntimeError, match=r"#490 \(tests/babel_tests/490.yaml, an issue closed by hand\):"):
        babel_tests.assert_babel_tests_pass(report, tmp_path / "checked")


def test_control_raises_on_an_empty_report(tmp_path, nodenorm):
    """Should not read "no BabelTests ran" as "all passed"."""
    report = tmp_path / "babel_tests.tsv"
    babel_tests.write_report([], report)
    with pytest.raises(RuntimeError, match="no BabelTests ran"):
        babel_tests.assert_babel_tests_pass(report, tmp_path / "checked")


def test_run_babel_tests_reads_the_checkout_and_writes_the_report(tmp_path, parquet_root, monkeypatch):
    """Should run every file under the repository root against the build and write one row per result."""
    directory = tmp_path / "repo" / "tests" / "babel_tests"
    directory.mkdir(parents=True)
    (directory / "7.yaml").write_text(
        "issue: 7\npull_request: 8\npurpose: post-build\njustification: A test file.\nbabel_tests:\n  ResolvesWith:\n    - [CHEBI:15365, MESH:D001241]\n"
    )
    monkeypatch.setattr(babel_tests, "_config_biolink_ancestors", _ancestors)
    report = tmp_path / "out" / "babel_tests.tsv"
    rows = babel_tests.run_babel_tests(tmp_path / "repo", parquet_root, report, expected_compendia=["Gene", "Drug"])
    assert _statuses(rows) == ["passed", "passed"]
    assert report.read_text().count("\n") == 3


# CHECKING FILES AGAINST BABEL-VALIDATION


def test_handler_problems_names_unknown_assertions_and_bad_parameters():
    """Should report a misspelt assertion, a wrong parameter count and a malformed CURIE."""
    problems = babel_tests.handler_problems(
        _test_file({"ResolveWith": [["CHEBI:1", "CHEBI:2"]], "HasLabel": [["CHEBI:1"]], "Resolves": [["not a curie"]]})
    )
    assert len(problems) == 3
    assert "`ResolveWith` is not an assertion babel-validation knows" in problems[0]
    assert "HasLabel requires exactly two parameters" in problems[1]
    assert "Malformed CURIE" in problems[2]


def test_committed_babel_test_files_pass_babel_validations_checks():
    """Should find every committed file's assertions known to babel-validation and correctly parameterized.

    tests/model/test_babel_test_files.py checks the same files' structure; this is the half that
    needs babel-validation, so a misspelt assertion fails a pull request and not the end of a build.
    """
    problems = [
        problem for test_file in load_babel_test_files(REPO_ROOT) for problem in babel_tests.handler_problems(test_file)
    ]
    assert problems == []
