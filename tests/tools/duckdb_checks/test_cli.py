"""Tests for babel-duckdb-checks (src/tools/duckdb_checks/cli.py): which build it reads, and what it reports.

The checks themselves, and finding and reading a build's Parquet files, are tested in
tests/reports/test_duckdb_checks.py.
"""

import json

import duckdb
import pytest

from src.tools.duckdb_checks import cli

# RESOLVING THE BUILD


@pytest.mark.unit
def test_a_build_name_is_read_from_stars():
    assert cli.resolve_parquet_root("2025dec11") == "https://stars.renci.org/var/babel/2025dec11/duckdb/parquet/"


@pytest.mark.unit
def test_a_url_is_used_as_given():
    url = "https://example.org/x/duckdb/parquet/"
    assert cli.resolve_parquet_root(url) == url


@pytest.mark.unit
@pytest.mark.parametrize("layout", ["duckdb/parquet", "parquet", ""])
def test_a_local_build_directory_finds_its_parquet_directory(tmp_path, layout):
    """A build directory, its duckdb/ directory, or the Parquet directory itself all resolve to the Parquet one."""
    parquet = tmp_path / layout if layout else tmp_path
    parquet.mkdir(parents=True, exist_ok=True)
    assert cli.resolve_parquet_root(str(tmp_path)) == str(parquet)


@pytest.mark.unit
def test_something_else_is_an_error():
    with pytest.raises(ValueError, match="neither a local path"):
        cli.resolve_parquet_root("no such/build")


# RUNNING THE CHECKS


@pytest.fixture
def partial_build(tmp_path):
    """A build directory whose Disease compendium has all three tables and whose Protein compendium has no
    Node.parquet, as in a partial download. One MONDO identifier has a taxon."""
    parquet = tmp_path / "build" / "duckdb" / "parquet"
    db = duckdb.connect()
    for compendium, tables in {"Disease": ("Clique", "Edge", "Node"), "Protein": ("Clique", "Edge")}.items():
        (parquet / f"filename={compendium}").mkdir(parents=True)
        for table in tables:
            sql = {
                "Clique": "SELECT 'MONDO:1' AS clique_leader, ['NCBITaxon:9606'] AS taxa",
                "Edge": "SELECT 'MONDO:1' AS clique_leader, 'MONDO:1' AS curie, 'None' AS conflation",
                "Node": "SELECT 'MONDO:1' AS curie, 'MONDO' AS curie_prefix, ['NCBITaxon:9606'] AS taxa",
            }[table]
            db.execute(f"COPY ({sql}) TO '{parquet}/filename={compendium}/{table}.parquet' (FORMAT parquet)")
    return tmp_path / "build"


@pytest.mark.unit
def test_main_reports_checks_and_missing_tables(partial_build, tmp_path, capsys):
    """A check below its bound fails (exit 1), and a compendium without Node.parquet is named, since a check
    over it counts nothing from that compendium."""
    out = tmp_path / "out"
    assert cli.main([str(partial_build), "--out", str(out), "--check", "mondo_ids_have_taxa"]) == 1
    printed = capsys.readouterr().out
    assert "# no Node.parquet for 1 compendia: Protein" in printed
    assert 'mondo_ids_have_taxa\t1\t{"min_rows": 20000}\tFAILED' in printed
    assert set(json.loads((out / "summary.json").read_text())) == {"mondo_ids_have_taxa"}
    inputs = json.loads((out / "inputs.json").read_text())
    assert inputs["missing"] == {"Node": ["Protein"]}
    assert len(inputs["files"]["Edge"]) == 2


@pytest.mark.unit
def test_main_reports_missing_tables_from_inside_the_parquet_directory(partial_build, tmp_path, monkeypatch, capsys):
    """Run as ``babel-duckdb-checks .`` in the Parquet directory, the tool should still name a partial copy's gaps,
    Clique.parquet included: mixed_taxa_cliques reads only that table, so without the warning its zero looks clean."""
    parquet = partial_build / "duckdb" / "parquet"
    (parquet / "filename=Disease" / "Clique.parquet").unlink()
    monkeypatch.chdir(parquet)
    assert cli.main([".", "--out", str(tmp_path / "out"), "--check", "mixed_taxa_cliques"]) == 0
    printed = capsys.readouterr().out
    assert "# no Clique.parquet for 1 compendia: Disease" in printed
    assert "# no Node.parquet for 1 compendia: Protein" in printed
    assert 'mixed_taxa_cliques\t0\t"report"\tok' in printed


@pytest.mark.unit
def test_main_reports_an_erroring_check_and_runs_the_rest(partial_build, tmp_path, capsys):
    """Like 2025dec11, this Node table has no curie_prefix column, so mondo_ids_have_taxa errors: that is reported
    as an ERROR line, not raised, and mixed_taxa_cliques (which reads Clique) still runs."""
    node = partial_build / "duckdb" / "parquet" / "filename=Disease" / "Node.parquet"
    duckdb.execute(f"COPY (SELECT 'MONDO:1' AS curie, ['NCBITaxon:9606'] AS taxa) TO '{node}' (FORMAT parquet)")
    assert cli.main([str(partial_build), "--out", str(tmp_path / "out")]) == 1
    printed = capsys.readouterr().out
    assert 'mixed_taxa_cliques\t0\t"report"\tok' in printed
    assert 'mondo_ids_have_taxa\t\t{"min_rows": 20000}\tERROR: ' in printed
    assert "curie_prefix" in printed
    assert "# no Synonyms.parquet at all" in printed


@pytest.mark.unit
def test_an_unknown_check_is_an_error(partial_build, tmp_path):
    with pytest.raises(ValueError, match="No such check"):
        cli.main([str(partial_build), "--out", str(tmp_path / "out"), "--check", "mixed_taxa"])


@pytest.mark.unit
def test_limits_reach_run_checks(partial_build, tmp_path, monkeypatch):
    """--memory-limit, --threads, --max-temp-size and --time-limit override the build's settings; without them the
    build's own time limit applies (run_checks() fills in the rest of CHECKS_DUCKDB_CONFIG)."""
    calls = []
    monkeypatch.setattr(cli.duckdb_checks, "run_checks", lambda *args, **kwargs: calls.append(kwargs) or {})
    cli.main([str(partial_build), "--out", str(tmp_path / "a")])
    cli.main(
        [
            str(partial_build),
            "--out",
            str(tmp_path / "b"),
            "--memory-limit",
            "32GB",
            "--threads",
            "4",
            "--max-temp-size",
            "200GB",
            "--time-limit",
            "90",
        ]
    )
    assert calls[0]["duckdb_config"] == {}
    assert calls[0]["time_limit_seconds"] == cli.duckdb_checks.CHECK_TIME_LIMIT_SECONDS
    assert calls[1]["duckdb_config"] == {"memory_limit": "32GB", "threads": 4, "max_temp_directory_size": "200GB"}
    assert calls[1]["time_limit_seconds"] == 90 * 60


# LISTING THE CHECKS


@pytest.mark.unit
def test_list_describes_every_committed_check(capsys):
    """--list needs neither a build nor --out, and prints each check's expectation, issue and whole description."""
    assert cli.main(["--list"]) == 0
    entries = capsys.readouterr().out.strip().split("\n\n")
    checks = cli.duckdb_checks.load_checks()
    assert [entry.split()[0] for entry in entries] == list(checks)
    for entry, check in zip(entries, checks.values()):
        assert json.dumps(check["expect"]) in entry.splitlines()[0]
        assert check.get("issue", "") in entry
        assert " ".join(check["description"].split()) in " ".join(entry.split())


@pytest.mark.unit
@pytest.mark.parametrize(
    "word", ["report-only", "https://example.org/" + "long-path/" * 10], ids=["hyphenated", "longer-than-a-line"]
)
def test_describe_checks_never_splits_a_word(word):
    """A name or URL that reaches the wrap column moves to the next line whole, so it can be searched for and copied."""
    # 86 characters after the 4-space indent leave room on the line for "report-" but not for "report-only".
    description = "x" * 86 + f" {word} end"
    printed = cli.describe_checks({"a_check": {"expect": "report", "description": description}})
    assert word in printed.split()


@pytest.mark.unit
def test_list_with_check_names_only_those(capsys):
    assert cli.main(["--list", "--check", "mondo_ids_have_taxa"]) == 0
    printed = capsys.readouterr().out
    assert printed.startswith('mondo_ids_have_taxa  {"min_rows": 20000}\n')
    assert "\n\n" not in printed


@pytest.mark.unit
@pytest.mark.parametrize("argv", [[], ["babel_outputs"], ["--out", "out"]], ids=["neither", "no-out", "no-build"])
def test_running_checks_still_needs_a_build_and_out(argv, capsys):
    """Only --list can do without them, so a run missing either is a usage error rather than a traceback."""
    with pytest.raises(SystemExit) as excinfo:
        cli.main(argv)
    assert excinfo.value.code == 2
    assert "unless --list is given" in capsys.readouterr().err
